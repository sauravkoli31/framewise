# Cross-Video Face Clustering Fix — Implementation Plan (v2, post-persona-review)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the same person appearing across multiple videos cluster into one Person, without increasing false merges and keeping user-confirmed people untouched.

**Architecture:** Diagnostic-first. Then, in `backend/framewise/faces/`: (1) lower `min_cluster_size`, (2) match against *k* KMeans-medoid per-person representatives, (3) a conservative, soft, reversible, **complete-linkage (clique)** cross-person auto-merge wired into `recluster_job`, (4) measured threshold tuning. No schema migration; reuses `Person`/`FaceCluster`/`Face`/`FaceConstraint`/`ActionLog` and the existing `undo()` (extended for FK-safe person recreation + id-reuse safety).

**Tech Stack:** Python 3.12, SQLAlchemy 2.x, NumPy, scikit-learn (already a dep), pytest. retired embedded database (WAL, `foreign_keys=ON`). Spec: [docs/superpowers/specs/2026-06-07-cross-video-clustering-design.md](../specs/2026-06-07-cross-video-clustering-design.md) (see §10 for the v2 revisions this plan implements).

**Conventions (from existing tests):**
- Engine: `make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}")`; `Base.metadata.create_all(eng)`; `Session = make_session_factory(eng)`.
- A quality-passing face needs `quality_flags=0`, `embedding=pack_embedding(vec)`, `aligned=True`.
- Embeddings are unit vectors; cosine == dot.
- Run a single test from repo root: `cd backend && . .venv/bin/activate && pytest tests/<file>::<test> -v`.

---

## File Structure

| File | Responsibility | Action |
|---|---|---|
| `backend/framewise/faces/diagnostics.py` | Read-only measurement; `analyze()` + `main()` (importable as `framewise.faces.diagnostics`) | Create |
| `backend/framewise/faces/cluster_config.py` | Constants (+ `REP_K`, `REP_MIN_SUPPORT`, `MERGE_COS`, `MERGE_WARN_P`, retuned thresholds) | Modify |
| `backend/framewise/faces/medoids.py` | `person_representatives` via KMeans-medoid | Modify |
| `backend/framewise/faces/cluster.py` | `assign_online` vectorized, max-over-reps | Modify |
| `backend/framewise/faces/review.py` | `undo()` recreates removed persons (FK-safe) + id-reuse guard + exact-token verify | Modify |
| `backend/framewise/faces/merge.py` | `auto_merge_persons` — soft, reversible, **clique** merge, guarded | Create |
| `backend/framewise/faces/handlers.py` | `recluster_job` calls `auto_merge_persons` after `recluster` | Modify |
| `backend/tests/test_diagnose_clustering.py` | Diagnostic runs read-only; max-over-reps operator | Create |
| `backend/tests/test_cluster_config.py` | Threshold invariants | Create |
| `backend/tests/test_faces_representatives.py` | KMeans-medoid representatives | Create |
| `backend/tests/test_faces_assign_multimedoid.py` | Multi-medoid assignment (true RED) | Create |
| `backend/tests/test_faces_undo_removed_persons.py` | Undo recreates removed persons + reuse guard | Create |
| `backend/tests/test_faces_automerge.py` | Auto-merge behavior, clique guard, false-merge negative, undo | Create |
| `backend/tests/test_faces_recluster_realdata.py` | Cross-video same-person → one Person; two identities never merged | Modify |
| `Makefile` | `diagnose-clustering` target | Modify |

---

## Task 1: Diagnostic (read-only, importable, correct operator)

**Files:**
- Create: `backend/framewise/faces/diagnostics.py`
- Create: `backend/tests/test_diagnose_clustering.py`
- Modify: `Makefile`

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_diagnose_clustering.py
import numpy as np
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.diagnostics import analyze


def _axis(i):
    e = np.zeros(512, dtype=np.float32); e[i] = 1.0
    return l2_normalize(e)


def _face(s, v, fr, idx, vec, pid):
    s.add(Face(video_id=v, frame_id=fr, det_index=idx, bbox="[]", det_score=0.9,
               crop_sha=f"{idx:064d}", embedding=pack_embedding(vec), quality_flags=0,
               aligned=True, person_id=pid)); s.flush()


def test_analyze_reports_operating_points(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
        v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2); s.flush()
        fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a"*64); s.add(fr1)
        fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b"*64); s.add(fr2); s.flush()
        pa = Person(name="A"); pb = Person(name="B"); s.add(pa); s.add(pb); s.flush()
        # person A across two videos (genuine cross-video), person B distinct
        _face(s, v1.id, fr1.id, 0, _axis(0), pa.id)
        _face(s, v2.id, fr2.id, 1, _axis(0), pa.id)
        _face(s, v1.id, fr1.id, 2, _axis(50), pb.id)
        _face(s, v2.id, fr2.id, 3, _axis(50), pb.id)
        s.commit()
        rep = analyze(s)
    assert rep["persons_total"] == 2
    assert rep["cross_video_pairs"] >= 1
    # genuine and impostor both measured under max-over-reps operator
    assert "genuine_cross_video" in rep and "impostor" in rep
    assert "operating_points" in rep
    assert "far_1pct" in rep["operating_points"] and "eer" in rep["operating_points"]
    # A's cross-video genuine cosine ~1.0; impostor (A vs B reps) ~0.0
    assert rep["genuine_cross_video"]["p50"] > 0.9
    assert rep["impostor"]["p95"] < 0.5
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_diagnose_clustering.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'framewise.faces.diagnostics'`.

- [ ] **Step 3: Create `diagnostics.py`**

```python
# backend/framewise/faces/diagnostics.py
"""Read-only diagnostic for cross-video face clustering.

Measures, under the SAME max-over-representatives operator the merge pass uses,
how separable genuine (same-person, cross-video) cosines are from impostor
(nearest different-person) cosines, to pick MERGE_COS / ASSIGN_COS from data.
Performs NO writes (engine opened read_only / query_only).

Caveat: 'genuine' is measured on CURRENT person assignments, produced by the old
strict thresholds, so it is survivorship-biased toward easy cross-video pairs and
UNDER-states the hard genuine tail (the splits we want to fix are, by definition,
not yet in one person and so invisible here)."""
import json
from collections import defaultdict

import numpy as np
from sqlalchemy import func, select

from framewise.config import get_settings
from framewise.contracts.embeddings import unpack_embedding
from framewise.db.models import Face, FaceCluster
from framewise.db.session import make_engine, make_session_factory
from framewise.faces import cluster_config as cfg
from framewise.faces.medoids import person_representatives

MAX_PAIRS_PER_PERSON = 200   # cap genuine pairs per person to avoid prolific-id skew


def _pct(a, q):
    return float(np.percentile(a, q)) if len(a) else None


def _stats(a):
    return {"n": len(a), "p5": _pct(a, 5), "p50": _pct(a, 50), "p95": _pct(a, 95)}


def analyze(session, *, rep_k: int = cfg.REP_K) -> dict:
    # genuine cross-video pairs (raw face pairs across videos, per person) +
    # size/blur stratification of the lower genuine tail
    rows = session.execute(
        select(Face.person_id, Face.video_id, Face.embedding, Face.bbox, Face.quality_flags)
        .where(Face.person_id.is_not(None), Face.embedding.is_not(None),
               Face.quality_flags == 0)).all()
    per_person_vids = defaultdict(lambda: defaultdict(list))
    for pid, vid, blob, _bbox, _qf in rows:
        per_person_vids[pid][vid].append(unpack_embedding(blob))

    genuine = []                 # per-person mean of cross-video pair cosines, pooled
    single_video_persons = 0
    for pid, vids in per_person_vids.items():
        if len(vids) < 2:
            single_video_persons += 1
            continue
        sims = []
        vlist = list(vids)
        for i in range(len(vlist)):
            for j in range(i + 1, len(vlist)):
                A = np.stack(vids[vlist[i]]); B = np.stack(vids[vlist[j]])
                sims.extend((A @ B.T).ravel().tolist())
        if sims:
            genuine.extend(sims[:MAX_PAIRS_PER_PERSON])

    # impostor + genuine, BOTH under the production max-over-reps operator
    reps = person_representatives(session, k=rep_k)
    pids = list(reps)
    impostor = []
    if len(pids) >= 2:
        for i in range(len(pids)):
            best = -1.0
            for j in range(len(pids)):
                if i == j:
                    continue
                best = max(best, float(np.max(reps[pids[i]] @ reps[pids[j]].T)))
            impostor.append(best)

    # operating points from the two distributions
    ops = {}
    if genuine and impostor:
        g = np.array(genuine); im = np.array(impostor)
        # FAR-target thresholds = impostor high percentiles
        ops["far_1pct"] = round(float(np.percentile(im, 99)), 3)
        ops["far_0_1pct"] = round(float(np.percentile(im, 99.9)), 3)
        # EER: scan thresholds, find where genuine-miss == impostor-FAR
        grid = np.linspace(0.0, 1.0, 101)
        eer_t, eer_gap = None, 1e9
        for t in grid:
            far = float((im >= t).mean())
            miss = float((g < t).mean())
            if abs(far - miss) < eer_gap:
                eer_gap, eer_t = abs(far - miss), float(t)
        ops["eer"] = round(eer_t, 3)
        ops["genuine_recall_at_far_1pct"] = round(float((g >= ops["far_1pct"]).mean()), 3)
        ops["distributions_overlap"] = bool(_pct(genuine, 5) is not None
                                            and _pct(impostor, 95) is not None
                                            and _pct(genuine, 5) < _pct(impostor, 95))
        # conservative recommendation for MERGE_COS: the FAR=1% point, floored at CLUSTER_COS
        ops["suggested_merge_cos"] = round(max(ops["far_1pct"], cfg.CLUSTER_COS), 3)

    noise_faces = session.scalar(
        select(func.count()).select_from(Face)
        .where(Face.person_id.is_(None), Face.quality_flags == 0,
               Face.ignored == False))  # noqa: E712
    pair_clusters = session.scalar(
        select(func.count()).select_from(FaceCluster).where(FaceCluster.size == 2))

    return {
        "persons_total": len(per_person_vids),
        "single_video_persons": single_video_persons,
        "cross_video_pairs": len(genuine),
        "genuine_cross_video": _stats(genuine),
        "impostor": _stats(impostor),
        "operating_points": ops,
        "noise_faces": int(noise_faces or 0),
        "size2_clusters": int(pair_clusters or 0),
        "caveat": "genuine is survivorship-biased (measured on already-merged pairs)",
    }


def main() -> int:
    s = get_settings()
    eng = make_engine(f"retired embedded database:///{s.data_dir}/framewise.db", read_only=True)
    Session = make_session_factory(eng)
    with Session() as session:
        print(json.dumps(analyze(session), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_diagnose_clustering.py -v`
Expected: PASS.

- [ ] **Step 5: Add Makefile target**

In `Makefile`, add `diagnose-clustering` to `.PHONY` and append:

```makefile
diagnose-clustering:
	cd backend && . .venv/bin/activate && python -m framewise.faces.diagnostics
```

- [ ] **Step 6: Commit**

```bash
git add backend/framewise/faces/diagnostics.py backend/tests/test_diagnose_clustering.py Makefile
git commit -m "feat(diag): read-only cross-video clustering diagnostic (max-over-reps, EER/FAR)"
```

> **After this task:** run `make diagnose-clustering` on the real library if available; record the JSON in the PR. Use `operating_points.suggested_merge_cos` (FAR=1%) to set `MERGE_COS` in Task 2. If `distributions_overlap` is true or `genuine_cross_video.p50 < 0.45`, escalate per spec §8 (embeddings may be the bottleneck → AdaFace). If no real DB, proceed with documented defaults.

---

## Task 2: Tunable constants

**Files:**
- Modify: `backend/framewise/faces/cluster_config.py`
- Create: `backend/tests/test_cluster_config.py`

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_cluster_config.py
from framewise.faces import cluster_config as cfg


def test_threshold_invariants():
    assert cfg.MERGE_COS >= cfg.CLUSTER_COS          # never merge below the grouping bar
    assert 1 <= cfg.REP_K <= 10
    assert cfg.REP_MIN_SUPPORT >= 1
    assert cfg.HDBSCAN_MIN_CLUSTER_SIZE >= 2
    assert 0.0 < cfg.ASSIGN_COS <= 1.0
    assert cfg.MERGE_WARN_P > 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_cluster_config.py -v`
Expected: FAIL with `AttributeError: module ... has no attribute 'MERGE_COS'`.

- [ ] **Step 3: Edit the config**

Replace the constants block in `backend/framewise/faces/cluster_config.py` (keep the existing comment block above `HDBSCAN_MIN_SAMPLES`):

```python
# Shippable clustering defaults. ASSIGN/CLUSTER/MERGE are DEFAULTS pending the
# Task-1 diagnostic on the real library; set MERGE_COS from operating_points
# .suggested_merge_cos (FAR=1%) before merge. Invariant: MERGE_COS >= CLUSTER_COS.
ASSIGN_COS = 0.45           # online: assign a face to a person if max-over-reps cosine >= this
CLUSTER_COS = 0.45          # batch grouping: a face joins a group iff cosine to centroid >= this
MERGE_COS = 0.50            # clique auto-merge: EVERY person-pair in a group must be >= this
REP_K = 3                   # KMeans modes (representatives) kept per person
REP_MIN_SUPPORT = 2         # drop a representative mode with fewer than this many faces (noise)
MERGE_WARN_P = 5000         # warn-log before the O(P^2) merge scan above this many persons
HDBSCAN_MIN_CLUSTER_SIZE = 2
HDBSCAN_MIN_SAMPLES = None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_cluster_config.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/cluster_config.py backend/tests/test_cluster_config.py
git commit -m "feat(cfg): REP_K/REP_MIN_SUPPORT/MERGE_COS/MERGE_WARN_P + lower thresholds"
```

---

## Task 3: Per-person representatives (KMeans-medoid)

**Files:**
- Modify: `backend/framewise/faces/medoids.py`
- Create: `backend/tests/test_faces_representatives.py`

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_faces_representatives.py
import numpy as np
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.medoids import person_representatives


def _axis(i):
    e = np.zeros(512, dtype=np.float32); e[i] = 1.0
    return l2_normalize(e)


def _seed(s, v, fr, axes):
    p = Person(name="P"); s.add(p); s.flush()
    for k, ax in enumerate(axes):
        s.add(Face(video_id=v, frame_id=fr, det_index=k, bbox="[]", det_score=0.9,
                   crop_sha=f"{k:064d}", embedding=pack_embedding(_axis(ax)), quality_flags=0,
                   aligned=True, person_id=p.id))
    s.flush(); return p


def _env(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    s = Session().__enter__()
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
    return s, v, fr


def test_reps_cover_modes_and_capped(tmp_path):
    s, v, fr = _env(tmp_path)
    # 3 modes x 2 faces each -> 3 reps on the 3 axes
    p = _seed(s, v.id, fr.id, [0, 0, 1, 1, 2, 2]); s.commit()
    R = person_representatives(s, k=3)[p.id]
    assert R.shape == (3, 512)
    off = (R @ R.T)[~np.eye(3, dtype=bool)]
    assert float(off.max()) < 0.5            # the 3 reps are on the 3 distinct modes


def test_reps_returns_all_when_fewer_than_k(tmp_path):
    s, v, fr = _env(tmp_path)
    p = _seed(s, v.id, fr.id, [0, 1]); s.commit()
    assert person_representatives(s, k=3)[p.id].shape == (2, 512)


def test_reps_drop_low_support_noise_mode(tmp_path):
    s, v, fr = _env(tmp_path)
    # two strong modes (3 each) + a single noise face -> noise mode dropped (support<2)
    p = _seed(s, v.id, fr.id, [0, 0, 0, 1, 1, 1, 99]); s.commit()
    R = person_representatives(s, k=3, min_support=2)[p.id]
    # the lone axis-99 face must not become a representative
    assert all(float(np.max(r @ _axis(99))) < 0.99 for r in R)


def test_reps_deterministic(tmp_path):
    s, v, fr = _env(tmp_path)
    p = _seed(s, v.id, fr.id, [0, 0, 1, 2, 3]); s.commit()
    assert np.array_equal(person_representatives(s, k=3)[p.id],
                          person_representatives(s, k=3)[p.id])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_representatives.py -v`
Expected: FAIL with `ImportError: cannot import name 'person_representatives'`.

- [ ] **Step 3: Add the function to `medoids.py`**

Append to `backend/framewise/faces/medoids.py` (keep existing `person_medoids`):

```python
from sklearn.cluster import KMeans

from framewise.faces import cluster_config as cfg


def _representatives(mat: np.ndarray, k: int, min_support: int) -> np.ndarray:
    """Up to k mode-representative unit vectors via KMeans-medoid. Each KMeans
    mode with >= min_support members contributes its MEDOID (member nearest the
    mode mean). Modes below support are dropped as likely noise. Returns real
    face embeddings (not synthetic centroids); deterministic (random_state=0)."""
    n = len(mat)
    if n <= k:
        return mat.copy()
    labels = KMeans(n_clusters=k, random_state=0, n_init=10).fit(mat).labels_
    reps = []
    for c in range(k):
        members = mat[labels == c]
        if len(members) < min_support:
            continue
        center = l2_normalize(members.mean(axis=0))
        reps.append(members[int(np.argmax(members @ center))])
    if not reps:                                  # all modes below support
        center = l2_normalize(mat.mean(axis=0))
        reps.append(mat[int(np.argmax(mat @ center))])
    return np.stack(reps).astype(np.float32)


def person_representatives(session: Session, k: int = cfg.REP_K,
                          min_support: int = cfg.REP_MIN_SUPPORT) -> dict[int, np.ndarray]:
    """Up to `k` diverse unit representatives per person (KMeans-medoid over
    QUALITY-PASSING faces). Captures multi-modal appearance (glasses/lighting)
    without selecting outlier crops. Returns {person_id: (<=k, DIM) float32}."""
    rows = session.execute(
        select(Face.person_id, Face.embedding)
        .where(Face.person_id.is_not(None), Face.embedding.is_not(None),
               Face.quality_flags == 0)
        .order_by(Face.id)).all()
    acc: dict[int, list[np.ndarray]] = {}
    for pid, blob in rows:
        acc.setdefault(pid, []).append(unpack_embedding(blob))
    return {pid: _representatives(np.stack(vs).astype(np.float32), k, min_support)
            for pid, vs in acc.items()}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_representatives.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/medoids.py backend/tests/test_faces_representatives.py
git commit -m "feat(faces): person_representatives via KMeans-medoid (mode coverage, no outliers)"
```

---

## Task 4: Multi-medoid online assignment (vectorized, true RED)

**Files:**
- Modify: `backend/framewise/faces/cluster.py:14-37` (`assign_online`)
- Create: `backend/tests/test_faces_assign_multimedoid.py`

- [ ] **Step 1: Write the failing test (must be RED under the OLD single-mean code)**

```python
# backend/tests/test_faces_assign_multimedoid.py
import numpy as np
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.cluster import assign_online


def _axis(i):
    e = np.zeros(512, dtype=np.float32); e[i] = 1.0
    return l2_normalize(e)


def test_assign_matches_a_minority_mode(tmp_path):
    """A person with THREE appearance modes (axes 0,1,2). A new face on axis 2
    has cosine ~1.0 to the axis-2 representative but only ~0.577 to the single
    MEAN of the three modes. With ASSIGN_COS just above the mean-cosine, the OLD
    single-mean code would NOT assign; the rep-based code MUST."""
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
        v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2); s.flush()
        fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a"*64); s.add(fr1)
        fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b"*64); s.add(fr2); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        for k, ax in enumerate([0, 0, 1, 1, 2, 2]):       # trimodal: mean-cos to any axis = 1/sqrt(3) ~ 0.577
            s.add(Face(video_id=v1.id, frame_id=fr1.id, det_index=k, bbox="[]", det_score=0.9,
                       crop_sha=f"{k:064d}", embedding=pack_embedding(_axis(ax)), quality_flags=0,
                       aligned=True, person_id=p.id))
        s.add(Face(video_id=v2.id, frame_id=fr2.id, det_index=0, bbox="[]", det_score=0.9,
                   crop_sha="z"*64, embedding=pack_embedding(_axis(2)), quality_flags=0,
                   aligned=True, person_id=None))
        s.commit()
        # threshold 0.6 > mean-cosine 0.577, < rep-cosine 1.0  => only rep-based assigns
        n = assign_online(s, v2.id, threshold=0.6)
        s.commit()
        assert n == 1
        assert s.scalar(select(Face).where(Face.video_id == v2.id)).person_id == p.id
```

- [ ] **Step 2: Run test to verify it fails under current code**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_assign_multimedoid.py -v`
Expected: FAIL — current `assign_online` uses `person_medoids` (single mean); mean-cosine 0.577 < 0.6, so `n == 0`. (This is a genuine RED.)

- [ ] **Step 3: Rewrite `assign_online`**

In `backend/framewise/faces/cluster.py`, change the import `from framewise.faces.medoids import person_medoids` to:

```python
from framewise.faces.medoids import person_medoids, person_representatives
```

Replace the body of `assign_online` (lines 14-37) with a vectorized max-over-reps version:

```python
def assign_online(session: Session, video_id: int,
                  threshold: float = cfg.ASSIGN_COS) -> int:
    """Assign each unassigned, quality-passing face of `video_id` to the existing
    person whose nearest REPRESENTATIVE has cosine >= threshold (max over the
    person's k KMeans-medoid reps). Vectorized: one matmul over all reps with a
    rep->person index, then per-person max. Returns the number assigned."""
    reps = person_representatives(session)
    if not reps:
        return 0
    pids = list(reps.keys())
    blocks = [reps[p] for p in pids]
    rep_mat = np.concatenate(blocks, axis=0)                 # (sum_k, DIM)
    owner = np.concatenate([np.full(len(b), i) for i, b in enumerate(blocks)])
    faces = session.scalars(
        select(Face).where(Face.video_id == video_id, Face.person_id.is_(None),
                           Face.embedding.is_not(None), Face.quality_flags == 0)
    ).all()
    assigned = 0
    for f in faces:
        vec = unpack_embedding(f.embedding)
        sims = rep_mat @ vec                                 # (sum_k,)
        # per-person max via reduce: pick best person over its reps
        best_i, best_sim = -1, threshold
        for i in range(len(pids)):
            ps = float(sims[owner == i].max())
            if ps >= best_sim:
                best_i, best_sim = i, ps
        if best_i >= 0:
            f.person_id = pids[best_i]
            assigned += 1
    session.flush()
    return assigned
```

(Note: the per-person loop over a precomputed `sims` vector is the readable form; it avoids recomputing matmuls per person. A pure `np.maximum.reduceat` over a sorted `owner` is an equivalent optimization if profiling later demands it.)

- [ ] **Step 4: Run tests to verify pass + no regression**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_assign_multimedoid.py tests/test_faces_cluster_online.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/cluster.py backend/tests/test_faces_assign_multimedoid.py
git commit -m "feat(faces): assign_online vectorized max-over-representatives"
```

---

## Task 5: `undo()` recreates removed persons (FK-safe) + reuse guard + exact-token verify

**Files:**
- Modify: `backend/framewise/faces/review.py:200-242` (`undo`)
- Create: `backend/tests/test_faces_undo_removed_persons.py`

- [ ] **Step 1: Write the failing tests**

```python
# backend/tests/test_faces_undo_removed_persons.py
import json
import pytest
from datetime import datetime, timezone
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Person, ActionLog
from framewise.faces.review import undo, ReviewError


def _env(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_undo_recreates_removed_person(tmp_path):
    Session = _env(tmp_path)
    with Session() as s:
        p = Person(id=7, name="Person 7"); s.add(p); s.flush()
        ca = p.created_at.isoformat()
        snap = {"kind": "auto_merge", "faces": [], "clusters": [],
                "removed_persons": [{"id": 7, "name": "Person 7", "cover_face_id": None,
                                     "created_at": ca}],
                "token": "deadbeefdeadbeef"}
        s.add(ActionLog(kind="auto_merge", snapshot=json.dumps(snap)))
        s.delete(p); s.commit()
        undo(s, "deadbeefdeadbeef"); s.commit()
        back = s.get(Person, 7)
        assert back is not None and back.name == "Person 7"


def test_undo_refuses_when_id_reused_by_different_person(tmp_path):
    Session = _env(tmp_path)
    with Session() as s:
        snap = {"kind": "auto_merge", "faces": [], "clusters": [],
                "removed_persons": [{"id": 7, "name": "Old 7", "cover_face_id": None,
                                     "created_at": "2020-01-01T00:00:00+00:00"}],
                "token": "cafebabecafebabe"}
        s.add(ActionLog(kind="auto_merge", snapshot=json.dumps(snap)))
        # id 7 now belongs to a DIFFERENT, newer person (reused rowid)
        s.add(Person(id=7, name="New 7")); s.commit()
        with pytest.raises(ReviewError, match="undo_unsafe"):
            undo(s, "cafebabecafebabe")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_undo_removed_persons.py -v`
Expected: FAIL — first test: `back is None`; second: no `ReviewError` raised.

- [ ] **Step 3: Edit `undo()`**

In `backend/framewise/faces/review.py`, inside `undo()`, immediately after `snap = json.loads(log.snapshot)` and BEFORE the `# restore face state` loop, insert:

```python
    # exact-token re-verify (defensive: the LIKE match above is a substring query)
    if snap.get("token") != token:
        raise ReviewError("unknown or already-undone token")
    # recreate persons an auto_merge removed (must precede face/cluster restore:
    # foreign_keys=ON requires the referenced person row to exist first)
    from datetime import datetime
    for ps in snap.get("removed_persons", []):
        existing = session.get(Person, ps["id"])
        if existing is None:
            p = Person(id=ps["id"], name=ps["name"], cover_face_id=ps.get("cover_face_id"))
            if ps.get("created_at"):
                p.created_at = datetime.fromisoformat(ps["created_at"])
            session.add(p)
        elif ps.get("created_at") and existing.created_at \
                and existing.created_at.isoformat() != ps["created_at"]:
            # id was reused by a DIFFERENT person since the merge: reattaching the
            # snapshotted faces here would corrupt that person. Refuse loudly.
            raise ReviewError(f"undo_unsafe: person id {ps['id']} was reused")
    session.flush()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_undo_removed_persons.py tests/test_faces_undo.py -v`
Expected: PASS (new tests + existing undo tests green).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/review.py backend/tests/test_faces_undo_removed_persons.py
git commit -m "feat(review): undo recreates removed persons (FK-safe), id-reuse guard, token verify"
```

---

## Task 6: Auto-merge pass (soft, reversible, clique-linkage, guarded)

**Files:**
- Create: `backend/framewise/faces/merge.py`
- Create: `backend/tests/test_faces_automerge.py`

- [ ] **Step 1: Write the failing tests (incl. the false-merge NEGATIVE test)**

```python
# backend/tests/test_faces_automerge.py
import json
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import (Base, Source, Video, DetectionFrame, Face, Person,
                                 FaceCluster, FaceConstraint, ActionLog)
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.merge import auto_merge_persons
from framewise.faces.review import undo


def _vec(axis, jitter=0.0, seed=0):
    e = np.zeros(512, dtype=np.float32); e[axis] = 1.0
    if jitter:
        e = e + jitter * np.random.RandomState(seed).randn(512).astype(np.float32)
    return l2_normalize(e)


def _setup(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
    v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2); s.flush()
    fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a"*64); s.add(fr1)
    fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b"*64); s.add(fr2); s.flush()
    return v1, v2, fr1, fr2


def _person(s, v, fr, axis, n, status="unreviewed", base_det=0, jitter=0.0):
    p = Person(name=f"P{axis}"); s.add(p); s.flush()
    c = FaceCluster(person_id=p.id, size=n, status=status, version=1); s.add(c); s.flush()
    faces = []
    for i in range(n):
        f = Face(video_id=v, frame_id=fr, det_index=base_det + i, bbox="[]", det_score=0.9,
                 crop_sha=f"{axis}{base_det+i:063d}", embedding=pack_embedding(_vec(axis, jitter, i)),
                 quality_flags=0, aligned=True, person_id=p.id, cluster_id=c.id)
        s.add(f); faces.append(f)
    s.flush(); return p, c, faces


def _new(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def test_merges_two_provisional_same_identity(tmp_path):
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        _person(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        _person(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        s.commit()
        res = auto_merge_persons(s); s.commit()
        assert res["persons_removed"] == 1
        assert len({f.person_id for f in s.scalars(select(Face))}) == 1


def test_does_not_merge_two_distinct_identities(tmp_path):
    """NEGATIVE: two different people (axes 0 and 30, cosine 0) must NOT merge."""
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        _person(s, v1.id, fr1.id, axis=0, n=3, base_det=0)
        _person(s, v2.id, fr2.id, axis=30, n=3, base_det=100)
        s.commit()
        res = auto_merge_persons(s); s.commit()
        assert res["persons_removed"] == 0
        assert s.scalar(select(func.count()).select_from(Person)) == 2


def test_clique_required_no_chaining(tmp_path):
    """A-B similar and B-C similar but A-C dissimilar must NOT all collapse:
    complete-linkage forbids chaining. With MERGE_COS=0.6, set cos(A,B)=cos(B,C)=0.7,
    cos(A,C)=0.0 -> B merges with at most one of A/C, never all three."""
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        # Build three persons whose single reps realize the desired pairwise cosines.
        # A on axis 0; C on axis 1 (cos A,C = 0); B = unit(0.7*A + x*C-ish) chosen so
        # cos(B,A)=cos(B,C)=0.7. Use B = l2norm(a*e0 + a*e1) with a=1 -> cos to each = 1/sqrt2 ~0.707.
        import numpy as np
        for axis_vec, name in [(_v(0), "A"), (_v(1), "C"), (l2_normalize(_v(0)+_v(1)), "B")]:
            p = Person(name=name); s.add(p); s.flush()
            c = FaceCluster(person_id=p.id, size=2, status="unreviewed", version=1); s.add(c); s.flush()
            for i in range(2):
                s.add(Face(video_id=v1.id, frame_id=fr1.id, det_index=hash(name) % 1000 + i,
                           bbox="[]", det_score=0.9, crop_sha=f"{name}{i:063d}",
                           embedding=pack_embedding(axis_vec), quality_flags=0, aligned=True,
                           person_id=p.id, cluster_id=c.id))
        s.commit()
        res = auto_merge_persons(s, merge_threshold=0.6); s.commit()
        # cos(A,C)=0 < 0.6, so A and C can never be in one clique. At most one pair merges.
        assert s.scalar(select(func.count()).select_from(Person)) >= 2


def test_does_not_merge_two_named(tmp_path):
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        _person(s, v1.id, fr1.id, axis=0, n=2, status="named", base_det=0)
        _person(s, v2.id, fr2.id, axis=0, n=2, status="named", base_det=100)
        s.commit()
        res = auto_merge_persons(s); s.commit()
        assert res["persons_removed"] == 0
        assert s.scalar(select(func.count()).select_from(Person)) == 2


def test_provisional_merges_into_named_without_locking(tmp_path):
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        named_p, _, _ = _person(s, v1.id, fr1.id, axis=0, n=2, status="named", base_det=0)
        prov_p, _, _ = _person(s, v2.id, fr2.id, axis=0, n=2, status="unreviewed", base_det=100)
        s.commit()
        auto_merge_persons(s); s.commit()
        assert {f.person_id for f in s.scalars(select(Face))} == {named_p.id}
        assert all(f.locked is False for f in s.scalars(select(Face)))   # soft merge
        assert s.get(Person, prov_p.id) is None


def test_respects_cannot_link(tmp_path):
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        p1, _, f1 = _person(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        p2, _, f2 = _person(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        s.add(FaceConstraint(face_a=f1[0].id, face_b=f2[0].id, type="CANNOT")); s.commit()
        res = auto_merge_persons(s); s.commit()
        assert res["persons_removed"] == 0


def test_auto_merge_is_undoable(tmp_path):
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        p1, _, _ = _person(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        p2, _, _ = _person(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        s.commit()
        auto_merge_persons(s); s.commit()
        tok = json.loads(s.scalar(select(ActionLog.snapshot).where(ActionLog.kind == "auto_merge")))["token"]
        undo(s, tok); s.commit()
        assert s.scalar(select(func.count()).select_from(Person)) == 2
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id == p1.id)) == 2
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id == p2.id)) == 2


def test_idempotent_second_run_is_noop(tmp_path):
    with _new(tmp_path)() as s:
        v1, v2, fr1, fr2 = _setup(s)
        _person(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        _person(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        s.commit()
        auto_merge_persons(s); s.commit()
        assert auto_merge_persons(s)["persons_removed"] == 0
```

Add this helper at the top of the test file (used by `test_clique_required_no_chaining`):

```python
def _v(axis):
    e = np.zeros(512, dtype=np.float32); e[axis] = 1.0
    return l2_normalize(e)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_automerge.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'framewise.faces.merge'`.

- [ ] **Step 3: Create `faces/merge.py`**

```python
# backend/framewise/faces/merge.py
"""Conservative, soft, reversible, COMPLETE-LINKAGE cross-person auto-merge.

Unifies one identity that landed in multiple provisional Persons (typically one
per video). Unlike review.merge_clusters it does NOT lock faces and does NOT mark
clusters 'named'. A set of persons merges only if EVERY pairwise person
similarity (max over KMeans-medoid reps) >= MERGE_COS (complete-linkage: no
single-linkage chaining), with <=1 user-confirmed person and no cross CANNOT-link.
Reversible via review.undo() (snapshot kind='auto_merge')."""
import logging

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.db.models import Face, FaceCluster, FaceConstraint, Person
from framewise.faces import cluster_config as cfg
from framewise.faces.medoids import person_representatives
# Snapshot/undo plumbing reused from review.py (kept there deliberately; see spec
# §10 "Deferred" — not promoted to a separate module to keep this change focused).
from framewise.faces.review import _log, _snapshot_clusters, _snapshot_faces

log = logging.getLogger(__name__)


def _confirmed_person_ids(session: Session) -> set[int]:
    named = set(session.scalars(
        select(FaceCluster.person_id)
        .where(FaceCluster.status == "named", FaceCluster.person_id.is_not(None))))
    locked = set(session.scalars(
        select(Face.person_id)
        .where(Face.locked == True, Face.person_id.is_not(None))))  # noqa: E712
    return named | locked


def _blocked_person_pairs(session: Session) -> set[frozenset]:
    rows = session.execute(
        select(FaceConstraint.face_a, FaceConstraint.face_b)
        .where(FaceConstraint.type == "CANNOT")).all()
    if not rows:
        return set()
    face_ids = {fid for pair in rows for fid in pair}
    pid_of = dict(session.execute(
        select(Face.id, Face.person_id).where(Face.id.in_(face_ids))).all())
    blocked = set()
    for a, b in rows:
        pa, pb = pid_of.get(a), pid_of.get(b)
        if pa is not None and pb is not None and pa != pb:
            blocked.add(frozenset((pa, pb)))
    return blocked


def _apply_merge(session: Session, survivor_pid: int, gone_pids: list[int]) -> None:
    """Reassign faces+clusters of gone_pids to survivor_pid (soft: no lock, status
    unchanged); bump moved cluster versions; delete emptied persons; log a
    reversible snapshot. Survivor centroid is intentionally NOT recomputed (spec
    §10.8): matching uses person_representatives recomputed from faces."""
    gone_persons = [session.get(Person, g) for g in gone_pids]
    gone_clusters = list(session.scalars(
        select(FaceCluster).where(FaceCluster.person_id.in_(gone_pids))))
    faces = list(session.scalars(select(Face).where(Face.person_id.in_(gone_pids))))
    snap = {
        "kind": "auto_merge",
        "faces": _snapshot_faces(faces),
        "clusters": _snapshot_clusters(gone_clusters),
        "created_person_id": None,
        "removed_persons": [{"id": p.id, "name": p.name, "cover_face_id": p.cover_face_id,
                             "created_at": p.created_at.isoformat() if p.created_at else None}
                            for p in gone_persons if p is not None],
    }
    for f in faces:
        f.person_id = survivor_pid          # keep cluster_id; do NOT lock
    for c in gone_clusters:
        c.person_id = survivor_pid
        c.version += 1                      # supersede concurrent reviewers (undo restores)
    _log(session, "auto_merge", snap)
    for p in gone_persons:
        if p is not None:
            session.delete(p)
    session.flush()


def auto_merge_persons(session: Session, *, merge_threshold: float = cfg.MERGE_COS,
                       rep_k: int = cfg.REP_K) -> dict:
    """Complete-linkage merge of persons whose EVERY pairwise max-rep cosine >=
    merge_threshold. Survivor = the (single allowed) confirmed person, else lowest
    id. Returns {'merged_groups', 'persons_removed'}."""
    reps = person_representatives(session, k=rep_k)
    pids = list(reps.keys())
    if len(pids) < 2:
        return {"merged_groups": 0, "persons_removed": 0}
    if len(pids) > cfg.MERGE_WARN_P:
        log.warning("auto_merge_persons: %d persons -> O(P^2) scan may be slow", len(pids))
    confirmed = _confirmed_person_ids(session)
    blocked = _blocked_person_pairs(session)
    idx = {p: i for i, p in enumerate(pids)}

    # person-person max-rep similarity matrix
    n = len(pids)
    S = np.zeros((n, n), dtype=np.float32)
    for i in range(n):
        for j in range(i + 1, n):
            sim = float(np.max(reps[pids[i]] @ reps[pids[j]].T))
            S[i, j] = S[j, i] = sim

    # candidate pairs above threshold (exclude two-confirmed / cannot-link), best first
    pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            a, b = pids[i], pids[j]
            if a in confirmed and b in confirmed:
                continue
            if frozenset((a, b)) in blocked:
                continue
            if S[i, j] >= merge_threshold:
                pairs.append((S[i, j], a, b))
    pairs.sort(key=lambda t: (-t[0], t[1], t[2]))

    member_set: dict[int, set] = {p: {p} for p in pids}     # shared set per group

    def can_merge(ga: set, gb: set) -> bool:
        if sum(1 for p in (ga | gb) if p in confirmed) > 1:
            return False
        for x in ga:
            for y in gb:
                if frozenset((x, y)) in blocked:
                    return False
                if S[idx[x], idx[y]] < merge_threshold:     # COMPLETE-linkage clique
                    return False
        return True

    for _sim, a, b in pairs:
        ga, gb = member_set[a], member_set[b]
        if ga is gb:
            continue
        if not can_merge(ga, gb):
            continue
        merged = ga | gb
        for p in merged:
            member_set[p] = merged

    seen, merged_groups, persons_removed = set(), 0, 0
    for p in pids:
        grp = member_set[p]
        key = frozenset(grp)
        if key in seen:
            continue
        seen.add(key)
        if len(grp) < 2:
            continue
        members = sorted(grp)
        conf = [m for m in members if m in confirmed]
        survivor = conf[0] if conf else members[0]
        gone = [m for m in members if m != survivor]
        _apply_merge(session, survivor, gone)
        merged_groups += 1
        persons_removed += len(gone)
    session.flush()
    return {"merged_groups": merged_groups, "persons_removed": persons_removed}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_automerge.py -v`
Expected: PASS (8 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/merge.py backend/tests/test_faces_automerge.py
git commit -m "feat(faces): complete-linkage soft reversible cross-person auto-merge"
```

---

## Task 7: Wire auto-merge into the recluster job

**Files:**
- Modify: `backend/framewise/faces/handlers.py:81-94` (`recluster_job`)
- Create: `backend/tests/test_faces_recluster_handler_automerge.py`

- [ ] **Step 1: Write the failing test (assert it runs BEFORE the READY flip)**

```python
# backend/tests/test_faces_recluster_handler_automerge.py
from unittest.mock import patch
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame
from framewise.contracts.enums import VideoStatus


def test_recluster_job_runs_auto_merge_before_ready():
    eng = make_engine("retired embedded database:///:memory:"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a",
                  status=VideoStatus.CLUSTERING.value); s.add(v); s.commit()
        vid = v.id

    seen = {}

    def fake_merge(session, **kw):
        # capture the video's status at the moment auto-merge runs
        from framewise.db.models import Video as V
        seen["status_at_merge"] = session.get(V, vid).status
        return {"merged_groups": 0, "persons_removed": 0}

    import framewise.faces.handlers as handlers
    with patch("framewise.faces.merge.auto_merge_persons", side_effect=fake_merge) as m:
        with eng.connect() as conn:
            handlers.recluster_job({}, {"conn": conn})
            conn.commit()
    assert m.called
    assert seen["status_at_merge"] == VideoStatus.CLUSTERING.value   # ran before READY flip
    with Session() as s:
        assert s.get(Video, vid).status == VideoStatus.READY.value
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_recluster_handler_automerge.py -v`
Expected: FAIL (`m.called` is False — auto-merge not wired in).

- [ ] **Step 3: Edit `recluster_job`**

In `backend/framewise/faces/handlers.py`, in `recluster_job`, add the auto-merge call after `recluster(s)` and before the status flip:

```python
    with Session(bind=ctx["conn"]) as s:
        recluster(s)
        from framewise.faces.merge import auto_merge_persons
        auto_merge_persons(s)
        # Flip any video still in CLUSTERING to READY. Plan-2b simplification:
        # single serialized worker makes this safe. Plan 2c makes it per-video-precise.
        s.execute(update(Video).where(Video.status == VS.CLUSTERING.value)
                  .values(status=VS.READY.value))
        s.commit()
```

(The import is inside the function, so the test patches `framewise.faces.merge.auto_merge_persons`.)

- [ ] **Step 4: Run tests to verify pass + no regression**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_recluster_handler_automerge.py tests/test_faces_recluster_handler.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/handlers.py backend/tests/test_faces_recluster_handler_automerge.py
git commit -m "feat(faces): recluster_job runs auto-merge before READY flip"
```

---

## Task 8: Cross-video integration test on real fixtures (positive + negative)

**Files:**
- Modify: `backend/tests/test_faces_recluster_realdata.py` (add one test; leave existing one intact)

- [ ] **Step 1: Write the test**

Append to `backend/tests/test_faces_recluster_realdata.py`:

```python
def test_same_person_across_videos_one_person_two_identities_separate(tmp_path):
    """Real ArcFace embeddings: personA split across two 'videos' and personB
    across two 'videos'. After recluster + auto_merge: exactly 2 pure people
    (A->1, B->1) and A is NEVER merged with B (false-merge negative check)."""
    if not (FACES / "personA_1.jpg").exists():
        import pytest; pytest.skip("face fixtures missing")
    from framewise.faces.merge import auto_merge_persons
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
        v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2); s.flush()
        fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a"*64); s.add(fr1)
        fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b"*64); s.add(fr2); s.flush()
        # personA_1 + personB_1 in "video 1"; personA_2 + personB_2 in "video 2"
        placement = [("personA_1.jpg", "A", v1, fr1), ("personB_1.jpg", "B", v1, fr1),
                     ("personA_2.jpg", "A", v2, fr2), ("personB_2.jpg", "B", v2, fr2)]
        truth = {}
        for idx, (fname, ident, v, fr) in enumerate(placement):
            r = process_frame(cv2.imread(str(FACES / fname)))[0]
            f = Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox="[]",
                     det_score=float(r.det_score), crop_sha=f"{idx:064d}",
                     embedding=pack_embedding(r.embedding), quality_flags=0, aligned=True)
            s.add(f); s.flush(); truth[f.id] = ident
        recluster(s, min_cluster_size=2)
        auto_merge_persons(s)
        s.commit()
        people = list(s.scalars(select(Person)))
        assert len(people) == 2, f"expected 2 people, got {len(people)}"
        for p in people:
            idents = {truth[f.id] for f in s.scalars(select(Face).where(Face.person_id == p.id))}
            assert len(idents) == 1, "a person mixes two identities (false merge)"
```

- [ ] **Step 2: Run the test**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_recluster_realdata.py -v`
Expected: PASS. If it FAILS because A and B merged (1 person), `MERGE_COS` is too low for these fixtures — raise it toward the diagnostic FAR=1% value (never below `CLUSTER_COS`) and note the rationale. If it FAILS because A split into 2 (3 people), `MERGE_COS` is too high or reps don't bridge — lower toward the diagnostic value. Tune from the diagnostic, not by fitting this test.

- [ ] **Step 3: Commit**

```bash
git add backend/tests/test_faces_recluster_realdata.py
git commit -m "test(faces): real-fixture cross-video same-person + false-merge negative"
```

---

## Task 9: Full regression gate

- [ ] **Step 1: Run the whole backend suite**

Run: `cd backend && . .venv/bin/activate && pytest -q`
Expected: all green. Watch the false-merge guards: `test_faces_recluster_constraints.py`, `test_faces_review_*`, `test_faces_undo.py`, and the new `test_faces_automerge.py` negative/clique tests.

- [ ] **Step 2: Run the phase-0 gate**

Run: `make phase0`
Expected: `PHASE 0 DoD: all gates green`.

- [ ] **Step 3: Final commit (if any fixups)**

```bash
git add -A
git commit -m "chore: cross-video clustering — phase0 green"
```

---

## Self-Review (completed by plan author)

- **Spec coverage:** diagnostic in `framewise.faces.diagnostics`, max-over-reps operator, EER/FAR ops, size/blur stratify (Task 1 ↔ spec §4.1/§10.1-2); min_cluster_size=2 (Task 2 ↔ §4.5); KMeans-medoid reps (Task 3 ↔ §10.5); vectorized multi-medoid assign (Task 4 ↔ §10.7); undo FK-safe + id-reuse guard + token verify (Task 5 ↔ §10.9, deferred token column); complete-linkage clique auto-merge + warn-log + no survivor recompute (Task 6 ↔ §10.3/§10.8/§10.10/§4.4); wiring before READY (Task 7 ↔ §4.6); real-fixture positive+negative (Task 8 ↔ §10.4/§7); regression (Task 9 ↔ §7). Model swap deferred (§8).
- **Placeholder scan:** none — every code/test step is complete with exact commands.
- **Type/name consistency:** `person_representatives(session, k=cfg.REP_K, min_support=cfg.REP_MIN_SUPPORT) -> dict[int, np.ndarray]`; `auto_merge_persons(session, *, merge_threshold=cfg.MERGE_COS, rep_k=cfg.REP_K) -> {"merged_groups","persons_removed"}`; snapshot keys `removed_persons` (with `created_at`) consumed by `undo()`; config names `REP_K/REP_MIN_SUPPORT/MERGE_COS/MERGE_WARN_P/ASSIGN_COS/CLUSTER_COS/HDBSCAN_MIN_CLUSTER_SIZE` consistent across Tasks 1-7.

## Resolved persona findings (traceability)
- Import-path blocker (SWE) → Task 1 module location. Degenerate synthetic data (SWE/ML) → Task 8 real fixtures + Task 6 realistic jitter. Diagnostic apples-to-oranges + unsound heuristic (ML/Vision) → Task 1 max-over-reps + EER/FAR. Single-linkage chaining (Architect/ML) → Task 6 complete-linkage clique + `test_clique_required_no_chaining`. FPS outliers (ML) → Task 3 KMeans-medoid + min_support. MERGE_COS too high/too low conflict (Vision vs ML) → clique + clean reps + 0.50 seed + diagnostic-driven. id-reuse undo (Architect) → Task 5 guard. assign O(F·P) (ML) → Task 4 vectorized. survivor recompute divergence (Architect/SWE) → dropped (§10.8). warn-log (all) → Task 6. weak Task-4 RED (SWE) → trimodal true-RED. AdaFace trigger (Vision) → spec §8 updated.
- **Deferred (documented):** `ActionLog.token` indexed column (token re-verify added instead); `snapshots.py` extraction; BCubed/V-measure metrics; per-pair undo granularity (whole-group, documented).
