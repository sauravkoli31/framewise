# Core Seam + Benchmarks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extract the pure face-identity algorithms into `backend/framewise/faces/core.py` (arrays-in/arrays-out, zero DB imports) and add a `benchmarks/` harness that runs the exact production functions against labeled synthetic embeddings, reporting pairwise precision/recall/F1, ARI, and noise rate across threshold sweeps.

**Architecture:** No new package. `framewise` is already pip-installable (`backend/pyproject.toml`), so benchmarks share code via the existing backend venv + editable install. The refactor moves/extracts four pure functions out of the DB-coupled modules into `core.py`; the DB modules (`cluster.py`, `medoids.py`, `merge.py`, `diagnostics.py`) become thin orchestration wrappers. Behavior must be identical — the existing backend test suite is the safety net. A guard test enforces that `core.py` never grows a DB import.

**Tech Stack:** Python 3.12, numpy, scikit-learn (KMeans, `adjusted_rand_score`), pytest. Benchmarks reuse `backend/.venv`.

**Branch:** `core-seam-benchmarks` off `master` (the local mainline — this repo has no remote and no `main` branch; the hero work is already merged). Work happens in an isolated git worktree under `.claude/worktrees/` because another session is actively modifying the frontend in the primary checkout.

**Verification commands (run from repo root unless noted):**
- Backend suite: `cd backend && . .venv/bin/activate && pytest -q`
- Single test file: `cd backend && . .venv/bin/activate && pytest tests/test_faces_core.py -v`
- Benchmarks tests (after Task 5): `cd benchmarks && . ../backend/.venv/bin/activate && pytest -q`

---

## File Structure

| File | Responsibility |
|---|---|
| Create `backend/framewise/faces/core.py` | Pure algorithms: `greedy_threshold_labels`, `enforce_cannot_link`, `representatives`, `complete_linkage_groups`. No sqlalchemy/`framewise.db` imports, ever. |
| Create `backend/tests/test_faces_core.py` | Direct tests of the pure functions + purity guard test. |
| Modify `backend/framewise/faces/cluster.py` | Drops `_greedy_threshold_labels` and inline cannot-link loop; calls core. |
| Modify `backend/framewise/faces/medoids.py` | Drops `_representatives`; calls `core.representatives`. |
| Modify `backend/framewise/faces/diagnostics.py` | Import switch: `medoids._representatives` → `core.representatives`. |
| Modify `backend/framewise/faces/merge.py` | Drops pair-scan/`can_merge`/union loop; calls `core.complete_linkage_groups`. |
| Create `benchmarks/README.md` | Setup + run instructions, dataset policy. |
| Create `benchmarks/requirements.txt` | `-e ../backend[ml,dev]` (documentation of the install; venv is shared). |
| Create `benchmarks/conftest.py` | Empty; makes pytest put `benchmarks/` on `sys.path` so tests can `import datasets`/`metrics`. |
| Create `benchmarks/datasets.py` | Deterministic synthetic labeled embeddings + `.npz` loader for real data. |
| Create `benchmarks/metrics.py` | `evaluate()`: pairwise P/R/F1 (vectorized via pair counts), ARI, noise rate. |
| Create `benchmarks/run_clustering.py` | Threshold sweep over scenarios; prints table, writes `results/clustering.json`. |
| Create `benchmarks/tests/test_datasets.py`, `benchmarks/tests/test_metrics.py` | Harness self-tests. |
| Modify `Makefile` | `bench-clustering` and `test-benchmarks` targets. |
| Modify `.gitignore` | Ignore `benchmarks/results/`. |

---

### Task 0: Workspace (worktree + venv)

Handled by the orchestrating session, not a subagent.

- [ ] **Step 1: Create the isolated worktree on branch `core-seam-benchmarks` from `master`** (native worktree tool; lands in `.claude/worktrees/core-seam-benchmarks/`). All subsequent task paths are relative to the WORKTREE root, not the primary checkout.

- [ ] **Step 2: Create a fresh venv inside the worktree** — the primary checkout's `backend/.venv` has `framewise` installed editable against the PRIMARY checkout's path, so reusing it would silently test the wrong code:

```bash
cd <worktree>/backend
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[ml,dev]"
```

- [ ] **Step 3: Verify clean baseline**

```bash
cd <worktree>/backend && . .venv/bin/activate && pytest -q
```

Expected: full suite PASS before any change.

---

### Task 1: `core.greedy_threshold_labels` (move out of cluster.py)

**Files:**
- Create: `backend/framewise/faces/core.py`
- Create: `backend/tests/test_faces_core.py`
- Modify: `backend/framewise/faces/cluster.py` (delete `_greedy_threshold_labels` at lines 48–78; import from core; call site at line 111)

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_faces_core.py`:

```python
# backend/tests/test_faces_core.py
"""Direct tests for the pure clustering core (framewise.faces.core).

These run with NO database — that's the point of the module. The final test
guards the purity invariant so DB coupling can't creep back in."""
import inspect

import numpy as np

from framewise.contracts.embeddings import l2_normalize
from framewise.faces.core import greedy_threshold_labels


def test_greedy_groups_by_cosine_threshold():
    e0, e1, e2 = np.eye(3, 8, dtype=np.float32)
    mat = np.stack([
        l2_normalize(e0 + 0.05 * e2),
        l2_normalize(e0 - 0.05 * e2),
        l2_normalize(e1 + 0.05 * e2),
        l2_normalize(e1 - 0.05 * e2),
        e2,  # lone face: seeds a group of 1 -> below min_cluster_size -> noise
    ])
    labels = greedy_threshold_labels(mat, threshold=0.6, min_cluster_size=2)
    assert labels[0] == labels[1]
    assert labels[2] == labels[3]
    assert labels[0] != labels[2]
    assert labels[4] == -1
    # kept groups are renumbered contiguously from 0 in seed order
    assert set(labels[:4]) == {0, 1}


def test_greedy_empty_input():
    assert greedy_threshold_labels(np.zeros((0, 8), dtype=np.float32),
                                   threshold=0.5, min_cluster_size=2) == []


def test_core_module_stays_pure():
    import framewise.faces.core as core
    src = inspect.getsource(core)
    assert "sqlalchemy" not in src
    assert "framewise.db" not in src
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_core.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'framewise.faces.core'`

- [ ] **Step 3: Create core.py with the function moved verbatim**

Create `backend/framewise/faces/core.py`:

```python
"""Pure face-identity algorithms: arrays in, labels/arrays out.

THE SEAM: this module must stay runnable with no database — no SQLAlchemy and
no DB-model imports (guarded by test_core_module_stays_pure, which greps this
source — keep those module names out of comments here too). The backend
wraps these functions with DB orchestration (cluster.py, medoids.py, merge.py);
benchmarks/ feeds them labeled embedding matrices directly. All embedding rows
are L2-normalized float32, so cosine == dot."""
import numpy as np


def greedy_threshold_labels(mat: np.ndarray, threshold: float, min_cluster_size: int) -> list[int]:
    """Greedy single-pass grouping: each row joins the existing group whose
    running centroid it is most similar to, if that cosine >= threshold; else it
    seeds a new group. Membership is against the aggregate centroid (NOT any
    single member), so it does not chain distinct identities the way single-
    linkage does. Groups smaller than min_cluster_size become noise (-1).
    Returns a label per row (contiguous 0..K-1 for kept groups, -1 for noise)."""
    members: list[list[int]] = []
    sums: list[np.ndarray] = []
    assign: list[int] = [-1] * len(mat)
    for i in range(len(mat)):
        vec = mat[i]
        best, best_sim = -1, threshold
        for g in range(len(sums)):
            centroid = sums[g]
            sim = float(vec @ centroid) / (float(np.linalg.norm(centroid)) or 1.0)
            if sim >= best_sim:
                best, best_sim = g, sim
        if best == -1:
            sums.append(vec.copy()); members.append([i]); assign[i] = len(sums) - 1
        else:
            sums[best] = sums[best] + vec; members[best].append(i); assign[i] = best
    # keep only groups >= min_cluster_size, renumber contiguously, rest -> -1
    labels = [-1] * len(mat)
    nxt = 0
    for g, mem in enumerate(members):
        if len(mem) >= min_cluster_size:
            for idx in mem:
                labels[idx] = nxt
            nxt += 1
    return labels
```

(Body is `_greedy_threshold_labels` from `cluster.py` lines 48–78, unchanged.)

- [ ] **Step 4: Rewire cluster.py**

In `backend/framewise/faces/cluster.py`:
- Delete the whole `_greedy_threshold_labels` function (lines 48–78).
- Add to imports (after the `from framewise.faces import cluster_config as cfg` line):

```python
from framewise.faces.core import greedy_threshold_labels
```

- Change the call site (line 111) from:

```python
    labels = _greedy_threshold_labels(mat, threshold=threshold, min_cluster_size=min_cluster_size)
```

to:

```python
    labels = greedy_threshold_labels(mat, threshold=threshold, min_cluster_size=min_cluster_size)
```

- [ ] **Step 5: Run new tests and the full backend suite**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_core.py -v && pytest -q`
Expected: new tests PASS; full suite PASS (identical behavior — pure move).

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/faces/core.py backend/framewise/faces/cluster.py backend/tests/test_faces_core.py
git commit -m "refactor(faces): extract pure greedy_threshold_labels into faces/core"
```

---

### Task 2: `core.enforce_cannot_link` (extract from recluster)

**Files:**
- Modify: `backend/framewise/faces/core.py` (append function)
- Modify: `backend/framewise/faces/cluster.py` (replace inline cannot-link loop, lines 112–125)
- Modify: `backend/tests/test_faces_core.py` (append tests)

- [ ] **Step 1: Write the failing tests**

Append to `backend/tests/test_faces_core.py` (and add `enforce_cannot_link` to the existing `from framewise.faces.core import ...` line):

```python
def test_cannot_link_splits_second_face_to_fresh_label():
    labels = [0, 0, 1, -1]
    out = enforce_cannot_link(labels, [(0, 1)])
    assert out == [0, 2, 1, -1]          # b moved to a brand-new label
    assert labels == [0, 0, 1, -1]       # input not mutated


def test_cannot_link_ignores_noise_and_cross_group_pairs():
    labels = [0, 1, -1, -1]
    assert enforce_cannot_link(labels, [(0, 1), (2, 3)]) == labels


def test_cannot_link_all_noise_input():
    assert enforce_cannot_link([-1, -1], [(0, 1)]) == [-1, -1]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_core.py -v`
Expected: FAIL — `ImportError: cannot import name 'enforce_cannot_link'`

- [ ] **Step 3: Implement in core.py**

Append to `backend/framewise/faces/core.py`:

```python
def enforce_cannot_link(labels: list[int], cannot_pairs: list[tuple[int, int]]) -> list[int]:
    """If two rows in the same non-noise group are CANNOT-linked, move the
    second to a fresh label so they land in different groups. Pairs are ROW
    INDICES into the matrix that produced `labels` (callers map their own ids
    to row indices). Returns a new list; the input is not mutated."""
    out = list(labels)
    next_label = max(out) + 1 if out else 0
    for ia, ib in cannot_pairs:
        if out[ia] != -1 and out[ia] == out[ib]:
            out[ib] = next_label   # split b out into its own cluster
            next_label += 1
    return out
```

- [ ] **Step 4: Rewire recluster in cluster.py**

In `backend/framewise/faces/cluster.py`, the import becomes:

```python
from framewise.faces.core import enforce_cannot_link, greedy_threshold_labels
```

Replace the inline block (currently lines 112–125):

```python
    # --- enforce cannot-link: if two faces in the same cluster are cannot-linked,
    # move the second to a fresh label so they land in different persons ---
    cl_pairs = session.execute(
        select(FaceConstraint.face_a, FaceConstraint.face_b)
        .where(FaceConstraint.type == "CANNOT")).all()
    id_to_idx = {fid: k for k, fid in enumerate(ids)}
    next_label = max(labels) + 1 if labels else 0
    for a, b in cl_pairs:
        ia, ib = id_to_idx.get(a), id_to_idx.get(b)
        if ia is None or ib is None:
            continue
        if labels[ia] != -1 and labels[ia] == labels[ib]:
            labels[ib] = next_label   # split b out into its own cluster
            next_label += 1
```

with:

```python
    # enforce CANNOT-link constraints (face ids -> row indices, then pure core)
    cl_pairs = session.execute(
        select(FaceConstraint.face_a, FaceConstraint.face_b)
        .where(FaceConstraint.type == "CANNOT")).all()
    id_to_idx = {fid: k for k, fid in enumerate(ids)}
    labels = enforce_cannot_link(
        labels, [(id_to_idx[a], id_to_idx[b]) for a, b in cl_pairs
                 if a in id_to_idx and b in id_to_idx])
```

- [ ] **Step 5: Run new tests and the full backend suite**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_core.py -v && pytest -q`
Expected: PASS (eject/cannot-link behavior covered by existing `test_faces_review_eject.py` / recluster tests).

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/faces/core.py backend/framewise/faces/cluster.py backend/tests/test_faces_core.py
git commit -m "refactor(faces): extract pure enforce_cannot_link into faces/core"
```

---

### Task 3: `core.representatives` (move out of medoids.py)

**Files:**
- Modify: `backend/framewise/faces/core.py` (append function + KMeans import)
- Modify: `backend/framewise/faces/medoids.py` (delete `_representatives`, lines 29–52; import from core)
- Modify: `backend/framewise/faces/diagnostics.py` (import switch, line 24 + call site line 56)
- Modify: `backend/tests/test_faces_core.py` (append tests)

- [ ] **Step 1: Write the failing tests**

Append to `backend/tests/test_faces_core.py` (add `representatives` to the core import line):

```python
def test_representatives_passthrough_when_n_leq_k():
    mat = np.eye(2, 8, dtype=np.float32)
    assert representatives(mat, k=3, min_support=2).shape == (2, 8)


def test_representatives_are_real_rows_of_input():
    rng = np.random.default_rng(0)
    base = np.zeros(8, dtype=np.float32)
    base[0] = 1.0
    mat = np.stack([l2_normalize(base + 0.1 * rng.normal(size=8).astype(np.float32))
                    for _ in range(10)])
    R = representatives(mat, k=3, min_support=2)
    assert 1 <= len(R) <= 3
    for r in R:
        assert any(np.allclose(r, row) for row in mat)  # medoids, not synthetic centroids


def test_representatives_deterministic():
    rng = np.random.default_rng(1)
    mat = rng.normal(size=(12, 8)).astype(np.float32)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True)
    assert np.array_equal(representatives(mat, k=3, min_support=2),
                          representatives(mat, k=3, min_support=2))
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_core.py -v`
Expected: FAIL — `ImportError: cannot import name 'representatives'`

- [ ] **Step 3: Move the function into core.py**

Append to `backend/framewise/faces/core.py` (add `from sklearn.cluster import KMeans` and `from framewise.contracts.embeddings import l2_normalize` to the module imports — both are DB-free):

```python
def representatives(mat: np.ndarray, k: int, min_support: int) -> np.ndarray:
    """Up to k mode-representative unit vectors via KMeans-medoid. Each KMeans
    mode with >= min_support members contributes its MEDOID (member nearest the
    mode mean). Modes below support are dropped as likely noise. Returns real
    face embeddings (not synthetic centroids); deterministic (random_state=0)."""
    n = len(mat)
    if n <= k:
        return mat.copy()
    k_eff = min(k, int(np.unique(mat, axis=0).shape[0]))
    if k_eff < 2:
        center = l2_normalize(mat.mean(axis=0))
        return mat[int(np.argmax(mat @ center))].reshape(1, -1).copy()
    labels = KMeans(n_clusters=k_eff, random_state=0, n_init=10).fit(mat).labels_
    reps = []
    for c in range(k_eff):
        members = mat[labels == c]
        if len(members) < min_support:
            continue
        center = l2_normalize(members.mean(axis=0))
        reps.append(members[int(np.argmax(members @ center))])
    if not reps:                                  # all modes below support
        center = l2_normalize(mat.mean(axis=0))
        reps.append(mat[int(np.argmax(mat @ center))])
    return np.stack(reps).astype(np.float32)
```

(Body is `_representatives` from `medoids.py` lines 29–52, unchanged.)

- [ ] **Step 4: Rewire medoids.py and diagnostics.py**

`backend/framewise/faces/medoids.py`:
- Delete `_representatives` (lines 29–52) and the now-orphaned `from sklearn.cluster import KMeans` import (line 24).
- Add `from framewise.faces.core import representatives` to the top imports.
- In `person_representatives` (line 68), change `_representatives(...)` → `representatives(...)`.

`backend/framewise/faces/diagnostics.py`:
- Line 24: `from framewise.faces.medoids import _representatives, person_representatives` → split into `from framewise.faces.core import representatives` and `from framewise.faces.medoids import person_representatives`.
- Line 56 call site: `_representatives(...)` → `representatives(...)`.

- [ ] **Step 5: Run new tests and the full backend suite**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_core.py -v && pytest -q`
Expected: PASS (`test_faces_representatives.py` and `test_diagnose_clustering.py` confirm identical behavior).

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/faces/core.py backend/framewise/faces/medoids.py backend/framewise/faces/diagnostics.py backend/tests/test_faces_core.py
git commit -m "refactor(faces): move KMeans-medoid representatives into faces/core"
```

---

### Task 4: `core.complete_linkage_groups` (extract from merge.py)

**Files:**
- Modify: `backend/framewise/faces/core.py` (append function)
- Modify: `backend/framewise/faces/merge.py` (replace pair-scan/`can_merge`/union-loop, lines 106–157)
- Modify: `backend/tests/test_faces_core.py` (append tests)

- [ ] **Step 1: Write the failing tests**

Append to `backend/tests/test_faces_core.py` (add `complete_linkage_groups` to the core import line):

```python
def _sim_matrix(n, pairs):
    S = np.zeros((n, n), dtype=np.float32)
    for i, j, v in pairs:
        S[i, j] = S[j, i] = v
    return S


def test_complete_linkage_requires_full_clique():
    # 0-1 and 1-2 similar but 0-2 not: single-linkage would chain all three;
    # complete-linkage must merge only the best pair.
    S = _sim_matrix(3, [(0, 1, 0.9), (1, 2, 0.9), (0, 2, 0.1)])
    assert complete_linkage_groups(S, threshold=0.5) == [[0, 1]]


def test_complete_linkage_merges_full_clique():
    S = _sim_matrix(3, [(0, 1, 0.9), (1, 2, 0.8), (0, 2, 0.7)])
    assert complete_linkage_groups(S, threshold=0.5) == [[0, 1, 2]]


def test_two_confirmed_never_merge():
    S = _sim_matrix(2, [(0, 1, 0.9)])
    assert complete_linkage_groups(S, threshold=0.5,
                                   confirmed=frozenset({0, 1})) == []


def test_blocked_pair_never_merges():
    S = _sim_matrix(2, [(0, 1, 0.9)])
    assert complete_linkage_groups(S, threshold=0.5,
                                   blocked={frozenset((0, 1))}) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_core.py -v`
Expected: FAIL — `ImportError: cannot import name 'complete_linkage_groups'`

- [ ] **Step 3: Implement in core.py**

Append to `backend/framewise/faces/core.py`:

```python
def complete_linkage_groups(sims: np.ndarray, threshold: float,
                            confirmed: frozenset[int] = frozenset(),
                            blocked: set[frozenset] = frozenset()) -> list[list[int]]:
    """Greedy best-pair-first COMPLETE-LINKAGE grouping over an (n, n) symmetric
    similarity matrix of indices 0..n-1. Two groups merge only if EVERY cross
    pair is >= threshold (no single-linkage chaining), the union contains <= 1
    `confirmed` index, and no cross pair is in `blocked` (set of 2-index
    frozensets). Returns groups of size >= 2 as sorted index lists, in index
    order of their smallest member."""
    n = len(sims)
    pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            if i in confirmed and j in confirmed:
                continue
            if frozenset((i, j)) in blocked:
                continue
            if sims[i, j] >= threshold:
                pairs.append((float(sims[i, j]), i, j))
    pairs.sort(key=lambda t: (-t[0], t[1], t[2]))

    member_set: dict[int, set] = {i: {i} for i in range(n)}     # shared set per group

    def can_merge(ga: set, gb: set) -> bool:
        if sum(1 for p in (ga | gb) if p in confirmed) > 1:
            return False
        for x in ga:
            for y in gb:
                if frozenset((x, y)) in blocked:
                    return False
                if sims[x, y] < threshold:     # COMPLETE-linkage clique
                    return False
        return True

    for _sim, a, b in pairs:
        ga, gb = member_set[a], member_set[b]
        if ga is gb or not can_merge(ga, gb):
            continue
        merged = ga | gb
        for p in merged:
            member_set[p] = merged

    seen, groups = set(), []
    for i in range(n):
        key = frozenset(member_set[i])
        if key in seen or len(key) < 2:
            continue
        seen.add(key)
        groups.append(sorted(key))
    return groups
```

- [ ] **Step 4: Rewire merge.py**

In `backend/framewise/faces/merge.py`:
- Add `from framewise.faces.core import complete_linkage_groups` to the imports.
- In `auto_merge_persons`, KEEP everything through the S-matrix construction (lines 88–104), then REPLACE everything from the `# candidate pairs above threshold...` comment (line 106) through the final group loop (line 157) with:

```python
    groups = complete_linkage_groups(
        S, threshold=merge_threshold,
        confirmed=frozenset(idx[p] for p in confirmed if p in idx),
        blocked={frozenset(idx[p] for p in pair) for pair in blocked
                 if all(p in idx for p in pair)})

    merged_groups, persons_removed = 0, 0
    for grp in groups:
        members = sorted(pids[i] for i in grp)
        conf = [m for m in members if m in confirmed]
        survivor = conf[0] if conf else members[0]
        gone = [m for m in members if m != survivor]
        _apply_merge(session, survivor, gone)
        merged_groups += 1
        persons_removed += len(gone)
    session.flush()
    return {"merged_groups": merged_groups, "persons_removed": persons_removed}
```

Behavior note: the original tie-break on equal similarities sorted candidate pairs by person-id; core sorts by row index. `pids` is in first-seen Face.id order, which tracks person creation order, so real-data behavior is identical; only exact-tie synthetic cases could group differently. `test_faces_automerge.py` is the arbiter — if a test fails on tie order, fix the wrapper (not core) by passing a pid-sorted index mapping.

- [ ] **Step 5: Run new tests, automerge tests, then the full backend suite**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_core.py tests/test_faces_automerge.py -v && pytest -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/faces/core.py backend/framewise/faces/merge.py backend/tests/test_faces_core.py
git commit -m "refactor(faces): extract pure complete_linkage_groups into faces/core"
```

---

### Task 5: Benchmarks scaffolding

**Files:**
- Create: `benchmarks/README.md`
- Create: `benchmarks/requirements.txt`
- Create: `benchmarks/conftest.py`
- Modify: `.gitignore` (append `benchmarks/results/`)

- [ ] **Step 1: Create the scaffold files**

`benchmarks/README.md`:

```markdown
# Benchmarks

Offline evaluation harness for the face-identity algorithms in
`backend/framewise/faces/core.py`. Runs the SAME pure functions the backend
uses in production — no database, no API, no fixtures.

## Setup (reuses the backend venv)

    cd backend && . .venv/bin/activate && pip install -e ".[ml,dev]" && cd ..

## Run

    make bench-clustering        # CLUSTER_COS sweep over synthetic datasets
    make test-benchmarks         # harness self-tests

Results land in `benchmarks/results/` (gitignored).

## Datasets

`datasets.py` generates synthetic labeled embeddings: one mean direction per
identity on the unit sphere plus intra-class Gaussian noise — deterministic
(explicit seed) and license-clean by construction (no face data involved).

To benchmark real embeddings, prepare an `.npz` with `embeddings`
(N, 512) float32 L2-normalized rows and `labels` (N,) int, and load it with
`datasets.load_npz`. Keep real datasets OUT of git; only license-clean /
public-domain sources, same policy as `fixtures/`.
```

`benchmarks/requirements.txt`:

```
# Benchmarks reuse the backend venv; this file documents the install:
#   pip install -r benchmarks/requirements.txt   (from repo root, venv active)
-e ./backend[ml,dev]
```

`benchmarks/conftest.py`:

```python
# Empty on purpose: a conftest at the benchmarks root makes pytest insert this
# directory into sys.path, so tests/ can `import datasets` and `import metrics`.
```

- [ ] **Step 2: Gitignore results**

Append to `.gitignore`:

```
benchmarks/results/
```

- [ ] **Step 3: Verify the editable install works from the shared venv**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && python -c "from framewise.faces.core import greedy_threshold_labels; print('core import ok')"`
Expected: `core import ok`

- [ ] **Step 4: Commit**

```bash
git add benchmarks/README.md benchmarks/requirements.txt benchmarks/conftest.py .gitignore
git commit -m "feat(benchmarks): scaffold benchmarks/ sharing framewise core via backend venv"
```

---

### Task 6: Synthetic datasets

**Files:**
- Create: `benchmarks/datasets.py`
- Test: `benchmarks/tests/test_datasets.py`

- [ ] **Step 1: Write the failing tests**

Create `benchmarks/tests/test_datasets.py`:

```python
import numpy as np

from datasets import load_npz, synthetic_identities


def test_shapes_and_unit_norm():
    X, y = synthetic_identities(n_identities=5, faces_per_identity=4,
                                intra_noise=0.5, seed=0)
    assert X.shape == (20, 512) and X.dtype == np.float32
    assert y.shape == (20,)
    assert np.allclose(np.linalg.norm(X, axis=1), 1.0, atol=1e-5)


def test_deterministic_for_same_seed():
    a, _ = synthetic_identities(3, 3, 0.5, seed=1)
    b, _ = synthetic_identities(3, 3, 0.5, seed=1)
    assert np.array_equal(a, b)


def test_within_identity_tighter_than_cross():
    X, y = synthetic_identities(4, 6, intra_noise=0.4, seed=0)
    sims = X @ X.T
    same = sims[np.equal.outer(y, y) & ~np.eye(len(y), dtype=bool)]
    diff = sims[~np.equal.outer(y, y)]
    assert same.min() > diff.max()


def test_load_npz_roundtrip(tmp_path):
    X, y = synthetic_identities(2, 3, 0.5, seed=0)
    p = tmp_path / "d.npz"
    np.savez(p, embeddings=X, labels=y)
    X2, y2 = load_npz(p)
    assert np.array_equal(X, X2) and np.array_equal(y, y2)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_datasets.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'datasets'`

- [ ] **Step 3: Implement datasets.py**

Create `benchmarks/datasets.py`:

```python
"""Synthetic labeled face-embedding datasets.

One mean direction per identity on the unit sphere + intra-class Gaussian
noise, mimicking how real face embeddings cluster (within-identity cosine
~1/(1+noise^2), cross-identity ~0 in 512-dim). Deterministic via explicit
seed; license-clean by construction — no face data involved."""
from pathlib import Path

import numpy as np

DIM = 512


def synthetic_identities(n_identities: int, faces_per_identity: int,
                         intra_noise: float, seed: int,
                         dim: int = DIM) -> tuple[np.ndarray, np.ndarray]:
    """Returns (embeddings (N, dim) float32 L2-normalized, labels (N,) int64).
    intra_noise ~0.4 gives tight identities (within-cos ~0.85), ~1.0 gives
    heavily overlapping ones (within-cos ~0.5, near CLUSTER_COS territory)."""
    rng = np.random.default_rng(seed)
    means = rng.normal(size=(n_identities, dim))
    means /= np.linalg.norm(means, axis=1, keepdims=True)
    vecs, labels = [], []
    for i in range(n_identities):
        noise = rng.normal(scale=intra_noise / np.sqrt(dim),
                           size=(faces_per_identity, dim))
        v = means[i] + noise
        v /= np.linalg.norm(v, axis=1, keepdims=True)
        vecs.append(v)
        labels.extend([i] * faces_per_identity)
    return (np.concatenate(vecs).astype(np.float32),
            np.asarray(labels, dtype=np.int64))


def load_npz(path: str | Path) -> tuple[np.ndarray, np.ndarray]:
    """Load a real labeled dataset prepared offline: arrays `embeddings`
    (N, DIM) float32 L2-normalized and `labels` (N,) int. Never commit real
    datasets — license-clean sources only, same policy as fixtures/."""
    data = np.load(Path(path))
    return data["embeddings"], data["labels"]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_datasets.py -v`
Expected: PASS (if `test_within_identity_tighter_than_cross` is marginal, lower `intra_noise` in the test to 0.3 — it's a fixed-seed determinism check, not a statistics claim).

- [ ] **Step 5: Commit**

```bash
git add benchmarks/datasets.py benchmarks/tests/test_datasets.py
git commit -m "feat(benchmarks): deterministic synthetic labeled embeddings + npz loader"
```

---

### Task 7: Metrics

**Files:**
- Create: `benchmarks/metrics.py`
- Test: `benchmarks/tests/test_metrics.py`

- [ ] **Step 1: Write the failing tests**

Create `benchmarks/tests/test_metrics.py`:

```python
from metrics import evaluate


def test_perfect_clustering():
    m = evaluate([0, 0, 1, 1], [5, 5, 7, 7])
    assert m["precision"] == m["recall"] == m["f1"] == 1.0
    assert m["ari"] == 1.0
    assert m["noise_rate"] == 0.0
    assert m["n_clusters"] == 2


def test_false_merge_costs_precision():
    m = evaluate([0, 0, 1, 1], [0, 0, 0, 0])
    # 6 predicted same-cluster pairs, only 2 truly same -> precision 1/3
    assert abs(m["precision"] - 2 / 6) < 1e-9
    assert m["recall"] == 1.0


def test_noise_costs_recall_not_precision():
    m = evaluate([0, 0, 0], [0, 0, -1])
    assert m["precision"] == 1.0
    assert abs(m["recall"] - 1 / 3) < 1e-9
    assert abs(m["noise_rate"] - 1 / 3) < 1e-9
    assert m["n_clusters"] == 1


def test_all_noise():
    m = evaluate([0, 0], [-1, -1])
    assert m["recall"] == 0.0 and m["precision"] == 1.0
    assert m["noise_rate"] == 1.0 and m["n_clusters"] == 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_metrics.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'metrics'`

- [ ] **Step 3: Implement metrics.py**

Create `benchmarks/metrics.py`:

```python
"""Clustering quality metrics for labeled embedding benchmarks."""
import numpy as np
from sklearn.metrics import adjusted_rand_score


def _pair_count(counts) -> int:
    counts = np.asarray(counts, dtype=np.int64)
    return int((counts * (counts - 1) // 2).sum())


def evaluate(true_labels, pred_labels) -> dict:
    """Pairwise precision/recall/F1 + ARI + noise stats, vectorized via pair
    counts (no O(N^2) loop). Noise predictions (-1) are scored as singletons:
    a noise face pairs with nothing, so excess noise costs RECALL, never
    precision — matching the product bias (favor splitting; a false merge is
    silent and bad, per cluster_config.py)."""
    true = np.asarray(true_labels)
    pred = np.asarray(pred_labels).copy()
    noise = pred == -1
    noise_rate = float(noise.mean()) if len(pred) else 0.0
    n_clusters = int(len(np.unique(pred[~noise])))
    if noise.any():                       # uniquify noise into singleton labels
        pred[noise] = int(pred.max()) + 1 + np.arange(int(noise.sum()))
    _, ti = np.unique(true, return_inverse=True)
    _, pi = np.unique(pred, return_inverse=True)
    cont: dict[tuple[int, int], int] = {}
    for t, p in zip(ti.tolist(), pi.tolist()):
        cont[(t, p)] = cont.get((t, p), 0) + 1
    tp = _pair_count(list(cont.values()))
    fp = _pair_count(np.bincount(pi)) - tp
    fn = _pair_count(np.bincount(ti)) - tp
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1,
            "ari": float(adjusted_rand_score(ti, pi)),
            "noise_rate": noise_rate, "n_clusters": n_clusters}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd benchmarks && . ../backend/.venv/bin/activate && pytest tests/test_metrics.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add benchmarks/metrics.py benchmarks/tests/test_metrics.py
git commit -m "feat(benchmarks): pairwise P/R/F1 + ARI metrics with noise-as-singletons"
```

---

### Task 8: Clustering benchmark runner + Make targets

**Files:**
- Create: `benchmarks/run_clustering.py`
- Modify: `Makefile` (add `bench-clustering`, `test-benchmarks`; extend `.PHONY`)

- [ ] **Step 1: Implement the runner**

Create `benchmarks/run_clustering.py`:

```python
"""CLUSTER_COS threshold sweep for greedy centroid-threshold clustering.

Runs framewise.faces.core.greedy_threshold_labels — the exact production
function — over synthetic labeled scenarios and reports pairwise
precision/recall/F1, ARI, noise rate, and cluster counts per threshold.

Usage (from benchmarks/):
    python run_clustering.py [--thresholds 0.30,0.45,0.60] [--out results/clustering.json]
"""
import argparse
import json
from pathlib import Path

import numpy as np

from framewise.faces.core import greedy_threshold_labels

from datasets import synthetic_identities
from metrics import evaluate

# name: (n_identities, faces_per_identity, intra_noise, seed)
SCENARIOS = {
    "easy-tight":       (10, 20, 0.4, 0),
    "moderate":         (20, 10, 0.7, 1),
    "hard-overlapping": (30,  8, 1.0, 2),
    "small-families":   ( 5, 40, 0.6, 3),
}


def run(thresholds, min_cluster_size=2):
    results = []
    for name, (n_id, fpi, noise, seed) in SCENARIOS.items():
        X, y = synthetic_identities(n_id, fpi, noise, seed)
        # add lone-face identities: must fall out as noise, not pollute clusters
        lone_x, lone_y = synthetic_identities(5, 1, noise, seed + 100)
        X = np.concatenate([X, lone_x])
        y = np.concatenate([y, lone_y + n_id])
        for t in thresholds:
            labels = greedy_threshold_labels(X, threshold=t,
                                             min_cluster_size=min_cluster_size)
            results.append({"scenario": name, "threshold": t,
                            "true_identities": n_id + 5, **evaluate(y, labels)})
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--thresholds", default="0.30,0.35,0.40,0.45,0.50,0.55,0.60")
    ap.add_argument("--out", default="results/clustering.json")
    args = ap.parse_args()
    results = run([float(t) for t in args.thresholds.split(",")])
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2))
    hdr = (f"{'scenario':<18} {'thr':>5} {'prec':>6} {'rec':>6} {'f1':>6} "
           f"{'ari':>6} {'noise':>6} {'k':>5} {'true':>5}")
    print(hdr)
    print("-" * len(hdr))
    for r in results:
        print(f"{r['scenario']:<18} {r['threshold']:>5.2f} {r['precision']:>6.3f} "
              f"{r['recall']:>6.3f} {r['f1']:>6.3f} {r['ari']:>6.3f} "
              f"{r['noise_rate']:>6.3f} {r['n_clusters']:>5} {r['true_identities']:>5}")
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Add Make targets**

In `Makefile`, extend the `.PHONY` line with ` test-benchmarks bench-clustering` and append:

```make
test-benchmarks:
	cd benchmarks && . ../backend/.venv/bin/activate && pytest -q

bench-clustering:
	cd benchmarks && . ../backend/.venv/bin/activate && python run_clustering.py
```

- [ ] **Step 3: Run the benchmark for real**

Run: `make bench-clustering`
Expected: a 28-row table (4 scenarios × 7 thresholds) where precision rises and recall falls as the threshold increases; `easy-tight` near-perfect at 0.45; `hard-overlapping` visibly degraded — plus `wrote results/clustering.json`. Confirm `git status` does NOT show `benchmarks/results/`.

- [ ] **Step 4: Run everything**

Run: `make test-backend && make test-benchmarks`
Expected: both suites PASS.

- [ ] **Step 5: Commit**

```bash
git add benchmarks/run_clustering.py Makefile
git commit -m "feat(benchmarks): CLUSTER_COS sweep runner + make targets"
```

---

## Out of Scope (deliberately)

- **Standalone `core` package / new pyproject** — revisit only if benchmarks need heavy deps the backend shouldn't carry, or a second consumer appears.
- **`assign_online` seam** — extract when a benchmark scenario needs the incremental-assign path; YAGNI now.
- **Real-embedding datasets** — `load_npz` is the hook; preparing real data is a separate (license-sensitive) effort.
- **The "Person N" auto-naming root bug** (`cluster.py:134`) — tracked in the refine backlog; this plan intentionally does not change recluster behavior.
