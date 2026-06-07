# Cross-Video Face Clustering Fix — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the same person appearing across multiple videos cluster into one Person, without increasing false merges and keeping user-confirmed people untouched.

**Architecture:** Diagnostic-first. Then four changes in `backend/framewise/faces/`: (1) lower `min_cluster_size`, (2) match against *k* diverse per-person representatives instead of a single mean, (3) a conservative, soft, reversible cross-person auto-merge pass wired into `recluster_job`, (4) measured threshold tuning. No schema migration; reuses `Person`/`FaceCluster`/`Face`/`FaceConstraint`/`ActionLog` and the existing `undo()` plumbing (extended to recreate auto-merged-away persons).

**Tech Stack:** Python 3.12, SQLAlchemy 2.x, NumPy, pytest. SQLite (WAL, `foreign_keys=ON`). Spec: [docs/superpowers/specs/2026-06-07-cross-video-clustering-design.md](../specs/2026-06-07-cross-video-clustering-design.md).

**Conventions (from existing tests):**
- Engine: `make_engine(f"sqlite:///{tmp_path/'db.sqlite'}")`; `Base.metadata.create_all(eng)`; `Session = make_session_factory(eng)`.
- A quality-passing face needs `quality_flags=0`, `embedding=pack_embedding(vec)`, `aligned=True`.
- Embeddings are unit vectors; cosine == dot.
- Run a single test: `cd backend && . .venv/bin/activate && pytest backend/tests/<file>::<test> -v` (from repo root use `cd backend && . .venv/bin/activate && pytest tests/<file>::<test> -v`).

---

## File Structure

| File | Responsibility | Action |
|---|---|---|
| `scripts/diagnose_clustering.py` | Read-only DB measurement of cross-video cosine separation | Create |
| `backend/framewise/faces/cluster_config.py` | Tunable constants (+ `REP_K`, `MERGE_COS`, retuned thresholds) | Modify |
| `backend/framewise/faces/medoids.py` | Add `person_representatives` (farthest-point sampling) | Modify |
| `backend/framewise/faces/cluster.py` | `assign_online` matches max-over-representatives | Modify |
| `backend/framewise/faces/review.py` | `undo()` recreates auto-merged-away persons | Modify |
| `backend/framewise/faces/merge.py` | `auto_merge_persons` — soft, reversible, guarded | Create |
| `backend/framewise/faces/handlers.py` | `recluster_job` calls `auto_merge_persons` after `recluster` | Modify |
| `backend/tests/test_diagnose_clustering.py` | Diagnostic runs read-only on a seeded DB | Create |
| `backend/tests/test_faces_representatives.py` | Representative selection | Create |
| `backend/tests/test_faces_assign_multimedoid.py` | Multi-medoid assignment | Create |
| `backend/tests/test_faces_automerge.py` | Auto-merge behavior + guards + undo | Create |
| `backend/tests/test_faces_recluster_realdata.py` | Cross-video same-person → one Person | Modify |
| `Makefile` | `diagnose-clustering` target | Modify |

---

## Task 1: Diagnostic script (read-only measurement)

**Files:**
- Create: `scripts/diagnose_clustering.py`
- Create: `backend/tests/test_diagnose_clustering.py`
- Modify: `Makefile`

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_diagnose_clustering.py
import numpy as np
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from scripts.diagnose_clustering import analyze


def _axis(i):
    e = np.zeros(512, dtype=np.float32); e[i] = 1.0
    return l2_normalize(e)


def test_analyze_reports_cross_video_and_impostor_stats(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
        v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2); s.flush()
        fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a"*64); s.add(fr1)
        fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b"*64); s.add(fr2); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        # same person across two videos
        s.add(Face(video_id=v1.id, frame_id=fr1.id, det_index=0, bbox="[]", det_score=0.9,
                   crop_sha="0"*64, embedding=pack_embedding(_axis(0)), quality_flags=0,
                   aligned=True, person_id=p.id))
        s.add(Face(video_id=v2.id, frame_id=fr2.id, det_index=0, bbox="[]", det_score=0.9,
                   crop_sha="1"*64, embedding=pack_embedding(_axis(0)), quality_flags=0,
                   aligned=True, person_id=p.id))
        s.commit()
        report = analyze(s)
    assert report["persons_total"] == 1
    assert report["cross_video_pairs"] >= 1
    assert "cross_video_cosine" in report and "p50" in report["cross_video_cosine"]
    assert "suggested_merge_cos" in report
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_diagnose_clustering.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'scripts.diagnose_clustering'` (or `cannot import name 'analyze'`).

- [ ] **Step 3: Write the script**

```python
# scripts/diagnose_clustering.py
"""Read-only diagnostic for cross-video face clustering.

Measures how separable the SAME-person cross-video cosines are from impostor
cosines on the real library, to choose MERGE_COS / ASSIGN_COS from data.
Performs NO writes (engine opened read_only / query_only).
"""
import sys
from collections import defaultdict

import numpy as np
from sqlalchemy import select

from framewise.config import get_settings
from framewise.contracts.embeddings import l2_normalize, unpack_embedding
from framewise.db.models import Face, FaceCluster, Person
from framewise.db.session import make_engine, make_session_factory


def _pct(a, q):
    return float(np.percentile(a, q)) if len(a) else None


def analyze(session) -> dict:
    rows = session.execute(
        select(Face.person_id, Face.video_id, Face.embedding)
        .where(Face.person_id.is_not(None), Face.embedding.is_not(None),
               Face.quality_flags == 0)
    ).all()
    by_person = defaultdict(list)          # pid -> [(video_id, vec)]
    for pid, vid, blob in rows:
        by_person[pid].append((vid, unpack_embedding(blob)))

    cross = []                              # genuine same-person, different-video cosines
    means = {}                             # pid -> unit mean (for impostor calc)
    single_video_persons = 0
    for pid, items in by_person.items():
        vids = {v for v, _ in items}
        if len(vids) < 2:
            single_video_persons += 1
        # sample cross-video pairs (cap to keep it cheap)
        per_vid = defaultdict(list)
        for v, vec in items:
            per_vid[v].append(vec)
        vlist = list(per_vid)
        for i in range(len(vlist)):
            for j in range(i + 1, len(vlist)):
                A = np.stack(per_vid[vlist[i]]); B = np.stack(per_vid[vlist[j]])
                cross.extend((A @ B.T).ravel().tolist())
        means[pid] = l2_normalize(np.mean(np.stack([vec for _, vec in items]), axis=0))

    impostor = []                          # nearest different-person mean cosine
    pids = list(means)
    if len(pids) >= 2:
        M = np.stack([means[p] for p in pids])
        sims = M @ M.T
        np.fill_diagonal(sims, -1.0)
        impostor = sims.max(axis=1).tolist()

    # noise / singletons
    noise_faces = session.scalar(
        select(_count()).where(Face.person_id.is_(None), Face.quality_flags == 0,
                               Face.ignored == False))  # noqa: E712
    singleton_clusters = session.scalar(
        select(_count()).select_from(FaceCluster).where(FaceCluster.size < 2))

    genuine_p5 = _pct(cross, 5)
    impostor_p95 = _pct(impostor, 95)
    suggested = None
    if genuine_p5 is not None and impostor_p95 is not None:
        suggested = round(max(genuine_p5, impostor_p95 + 0.02), 3)

    return {
        "persons_total": len(by_person),
        "single_video_persons": single_video_persons,
        "cross_video_pairs": len(cross),
        "cross_video_cosine": {"p5": genuine_p5, "p50": _pct(cross, 50), "p95": _pct(cross, 95)},
        "impostor_cosine": {"p50": _pct(impostor, 50), "p95": impostor_p95, "max": _pct(impostor, 100)},
        "noise_faces": int(noise_faces or 0),
        "singleton_clusters": int(singleton_clusters or 0),
        "suggested_merge_cos": suggested,
    }


def _count():
    from sqlalchemy import func
    return func.count()


def main() -> int:
    s = get_settings()
    url = f"sqlite:///{s.data_dir}/framewise.db"
    eng = make_engine(url, read_only=True)
    Session = make_session_factory(eng)
    with Session() as session:
        report = analyze(session)
    import json
    print(json.dumps(report, indent=2))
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
	cd backend && . .venv/bin/activate && python -m scripts.diagnose_clustering
```

- [ ] **Step 6: Commit**

```bash
git add scripts/diagnose_clustering.py backend/tests/test_diagnose_clustering.py Makefile
git commit -m "feat(diag): read-only cross-video clustering diagnostic"
```

> **After this task:** run `make diagnose-clustering` against the real library if available and record the JSON in the PR; use `suggested_merge_cos` to confirm/adjust the constants in Task 2. If no real DB, proceed with the documented defaults.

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
    # never merge below the grouping bar (would invite chained false merges)
    assert cfg.MERGE_COS >= cfg.CLUSTER_COS
    assert 1 <= cfg.REP_K <= 10
    assert cfg.HDBSCAN_MIN_CLUSTER_SIZE >= 2
    assert 0.0 < cfg.ASSIGN_COS <= 1.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_cluster_config.py -v`
Expected: FAIL with `AttributeError: module ... has no attribute 'MERGE_COS'`.

- [ ] **Step 3: Edit the config**

Replace the constants in `backend/framewise/faces/cluster_config.py` with (keep the existing explanatory comments above `HDBSCAN_MIN_SAMPLES`):

```python
# Shippable clustering defaults. Values below are DEFAULTS pending the Task-1
# diagnostic on the real library; retune ASSIGN_COS/CLUSTER_COS/MERGE_COS from
# `make diagnose-clustering` output (suggested_merge_cos) before merge.
ASSIGN_COS = 0.45           # online: assign a face to a person if max-over-reps cosine >= this
CLUSTER_COS = 0.45          # batch grouping: a face joins a group iff cosine to centroid >= this
MERGE_COS = 0.55            # auto-merge two persons iff max rep-to-rep cosine >= this (>= CLUSTER_COS)
REP_K = 3                   # diverse representatives kept per person for matching/merging
HDBSCAN_MIN_CLUSTER_SIZE = 2
HDBSCAN_MIN_SAMPLES = None
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_cluster_config.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/cluster_config.py backend/tests/test_cluster_config.py
git commit -m "feat(cfg): add REP_K/MERGE_COS, lower thresholds + min_cluster_size"
```

---

## Task 3: Per-person representatives (farthest-point sampling)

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


def _seed_person_with_axes(s, v, fr, axes):
    p = Person(name="P"); s.add(p); s.flush()
    for k, ax in enumerate(axes):
        s.add(Face(video_id=v, frame_id=fr, det_index=k, bbox="[]", det_score=0.9,
                   crop_sha=f"{k:064d}", embedding=pack_embedding(_axis(ax)), quality_flags=0,
                   aligned=True, person_id=p.id))
    s.flush(); return p


def test_reps_capped_and_diverse(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        # 6 faces spread across 3 orthogonal axes (multi-modal appearance)
        p = _seed_person_with_axes(s, v.id, fr.id, [0, 0, 1, 1, 2, 2])
        s.commit()
        reps = person_representatives(s, k=3)
        assert p.id in reps
        R = reps[p.id]
        assert R.shape == (3, 512)
        # the 3 reps should cover the 3 distinct axes -> pairwise cosines near 0
        off_diag = (R @ R.T)[~np.eye(3, dtype=bool)]
        assert float(off_diag.max()) < 0.5


def test_reps_returns_all_when_fewer_than_k(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        p = _seed_person_with_axes(s, v.id, fr.id, [0, 1])
        s.commit()
        reps = person_representatives(s, k=3)
        assert reps[p.id].shape == (2, 512)


def test_reps_deterministic(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        p = _seed_person_with_axes(s, v.id, fr.id, [0, 0, 1, 2, 3])
        s.commit()
        r1 = person_representatives(s, k=3)[p.id]
        r2 = person_representatives(s, k=3)[p.id]
        assert np.array_equal(r1, r2)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_representatives.py -v`
Expected: FAIL with `ImportError: cannot import name 'person_representatives'`.

- [ ] **Step 3: Add the function to `medoids.py`**

Append to `backend/framewise/faces/medoids.py` (keep existing `person_medoids`; add the import of `cluster_config`):

```python
from framewise.faces import cluster_config as cfg


def _farthest_point_reps(mat: np.ndarray, k: int) -> np.ndarray:
    """Deterministic farthest-point sampling of <=k unit rows from `mat` (n,DIM).
    Seeds from the medoid (row nearest the mean) for stability, then repeatedly
    adds the row with the LOWEST similarity to the already-chosen set (the most
    different representative). Returns (min(n,k), DIM)."""
    n = len(mat)
    if n <= k:
        return mat.copy()
    mean = l2_normalize(mat.mean(axis=0))
    chosen = [int(np.argmax(mat @ mean))]
    while len(chosen) < k:
        nearest = (mat @ mat[chosen].T).max(axis=1)   # sim to nearest chosen
        nearest[chosen] = np.inf                      # never re-pick
        chosen.append(int(np.argmin(nearest)))
    return mat[chosen].copy()


def person_representatives(session: Session, k: int = cfg.REP_K) -> dict[int, np.ndarray]:
    """Up to `k` diverse unit representatives per person (farthest-point sampling
    over QUALITY-PASSING faces). Captures multi-modal appearance (glasses/lighting)
    that a single mean medoid cannot. Returns {person_id: (<=k, DIM) float32}."""
    rows = session.execute(
        select(Face.person_id, Face.embedding)
        .where(Face.person_id.is_not(None), Face.embedding.is_not(None),
               Face.quality_flags == 0)
        .order_by(Face.id)
    ).all()
    acc: dict[int, list[np.ndarray]] = {}
    for pid, blob in rows:
        acc.setdefault(pid, []).append(unpack_embedding(blob))
    return {pid: _farthest_point_reps(np.stack(vs).astype(np.float32), k)
            for pid, vs in acc.items()}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_representatives.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/medoids.py backend/tests/test_faces_representatives.py
git commit -m "feat(faces): person_representatives via farthest-point sampling"
```

---

## Task 4: Multi-medoid online assignment

**Files:**
- Modify: `backend/framewise/faces/cluster.py:14-37` (`assign_online`)
- Create: `backend/tests/test_faces_assign_multimedoid.py`

- [ ] **Step 1: Write the failing test**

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


def test_assign_matches_non_mean_representative(tmp_path):
    """A person spans two appearance modes (axes 0 and 5). A new face on axis 5
    must attach to that person via the *representative*, even though the mean
    (between 0 and 5) is far from it."""
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
        v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2); s.flush()
        fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a"*64); s.add(fr1)
        fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b"*64); s.add(fr2); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        for k, ax in enumerate([0, 0, 5, 5]):           # bimodal person
            s.add(Face(video_id=v1.id, frame_id=fr1.id, det_index=k, bbox="[]", det_score=0.9,
                       crop_sha=f"{k:064d}", embedding=pack_embedding(_axis(ax)), quality_flags=0,
                       aligned=True, person_id=p.id))
        # new unassigned face from video 2 on axis 5
        s.add(Face(video_id=v2.id, frame_id=fr2.id, det_index=0, bbox="[]", det_score=0.9,
                   crop_sha="z"*64, embedding=pack_embedding(_axis(5)), quality_flags=0,
                   aligned=True, person_id=None))
        s.commit()
        n = assign_online(s, v2.id)
        s.commit()
        assert n == 1
        newf = s.scalar(select(Face).where(Face.video_id == v2.id))
        assert newf.person_id == p.id
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_assign_multimedoid.py -v`
Expected: FAIL — under single-mean matching the axis-5 face's cosine to the mean (~0.707) may pass, so to make the failure meaningful the test uses a person whose mean is pulled away; if it passes pre-change, that is acceptable (the change must keep it passing). The decisive assertion is `newf.person_id == p.id` after the rewrite.

- [ ] **Step 3: Rewrite `assign_online`**

In `backend/framewise/faces/cluster.py`, change the import line `from framewise.faces.medoids import person_medoids` to:

```python
from framewise.faces.medoids import person_medoids, person_representatives
```

Replace the body of `assign_online` (lines 14-37) with:

```python
def assign_online(session: Session, video_id: int,
                  threshold: float = cfg.ASSIGN_COS) -> int:
    """Assign each unassigned, quality-passing face of `video_id` to the existing
    person whose nearest REPRESENTATIVE has cosine >= threshold (max over the
    person's k diverse reps, not a single mean). Returns the number assigned.
    Faces with no match stay unassigned for the next batch recluster."""
    reps = person_representatives(session)
    if not reps:
        return 0
    pids = list(reps.keys())
    faces = session.scalars(
        select(Face).where(Face.video_id == video_id, Face.person_id.is_(None),
                           Face.embedding.is_not(None), Face.quality_flags == 0)
    ).all()
    assigned = 0
    for f in faces:
        vec = unpack_embedding(f.embedding)
        best_pid, best_sim = None, threshold
        for pid in pids:
            sim = float(np.max(reps[pid] @ vec))
            if sim >= best_sim:
                best_pid, best_sim = pid, sim
        if best_pid is not None:
            f.person_id = best_pid
            assigned += 1
    session.flush()
    return assigned
```

- [ ] **Step 4: Run tests to verify pass + no regression**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_assign_multimedoid.py tests/test_faces_cluster_online.py -v`
Expected: PASS (new test + existing online tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/cluster.py backend/tests/test_faces_assign_multimedoid.py
git commit -m "feat(faces): assign_online matches max-over-representatives"
```

---

## Task 5: Make `undo()` recreate auto-merged-away persons

**Why first:** the auto-merge in Task 6 deletes emptied persons; with `foreign_keys=ON`, undo must recreate those persons BEFORE restoring faces/clusters that reference them.

**Files:**
- Modify: `backend/framewise/faces/review.py:200-242` (`undo`)
- Create: `backend/tests/test_faces_undo_removed_persons.py`

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_faces_undo_removed_persons.py
import json
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Person, ActionLog
from framewise.faces.review import undo


def test_undo_recreates_removed_persons(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        p = Person(id=7, name="Person 7", cover_face_id=None); s.add(p); s.flush()
        # simulate an auto_merge that removed person 7
        snap = {"kind": "auto_merge", "faces": [], "clusters": [],
                "removed_persons": [{"id": 7, "name": "Person 7", "cover_face_id": None}],
                "token": "deadbeefdeadbeef"}
        s.add(ActionLog(kind="auto_merge", snapshot=json.dumps(snap)))
        s.delete(p)                       # person gone, as after a merge
        s.commit()
        undo(s, "deadbeefdeadbeef")
        s.commit()
        back = s.get(Person, 7)
        assert back is not None and back.name == "Person 7"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_undo_removed_persons.py -v`
Expected: FAIL — `back is None` (undo doesn't recreate removed persons yet).

- [ ] **Step 3: Edit `undo()`**

In `backend/framewise/faces/review.py`, inside `undo()`, immediately after `snap = json.loads(log.snapshot)` and BEFORE the `# restore face state` loop, insert:

```python
    # recreate persons an auto_merge removed (must precede face/cluster restore
    # because foreign_keys=ON requires the referenced person row to exist first)
    for ps in snap.get("removed_persons", []):
        if session.get(Person, ps["id"]) is None:
            session.add(Person(id=ps["id"], name=ps["name"],
                               cover_face_id=ps.get("cover_face_id")))
    session.flush()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_undo_removed_persons.py tests/test_faces_undo.py -v`
Expected: PASS (new test + existing undo tests still green).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/review.py backend/tests/test_faces_undo_removed_persons.py
git commit -m "feat(review): undo recreates auto-merge-removed persons (FK-safe order)"
```

---

## Task 6: Auto-merge pass (soft, reversible, guarded)

**Files:**
- Create: `backend/framewise/faces/merge.py`
- Create: `backend/tests/test_faces_automerge.py`

- [ ] **Step 1: Write the failing tests**

```python
# backend/tests/test_faces_automerge.py
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import (Base, Source, Video, DetectionFrame, Face, Person,
                                 FaceCluster, FaceConstraint, ActionLog)
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.merge import auto_merge_persons
from framewise.faces.review import undo


def _axis(i):
    e = np.zeros(512, dtype=np.float32); e[i] = 1.0
    return l2_normalize(e)


def _setup(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
    v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2); s.flush()
    fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a"*64); s.add(fr1)
    fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b"*64); s.add(fr2); s.flush()
    return v1, v2, fr1, fr2


def _person_cluster(s, v, fr, axis, n, status="unreviewed", base_det=0):
    p = Person(name=f"P{axis}"); s.add(p); s.flush()
    c = FaceCluster(person_id=p.id, size=n, status=status, version=1); s.add(c); s.flush()
    faces = []
    for i in range(n):
        f = Face(video_id=v, frame_id=fr, det_index=base_det + i, bbox="[]", det_score=0.9,
                 crop_sha=f"{axis}{base_det+i:063d}", embedding=pack_embedding(_axis(axis)),
                 quality_flags=0, aligned=True, person_id=p.id, cluster_id=c.id)
        s.add(f); faces.append(f)
    s.flush(); return p, c, faces


def test_merges_two_provisional_same_identity(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        v1, v2, fr1, fr2 = _setup(s)
        p1, _, _ = _person_cluster(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        p2, _, _ = _person_cluster(s, v2.id, fr2.id, axis=0, n=2, base_det=100)  # same axis
        s.commit()
        res = auto_merge_persons(s)
        s.commit()
        assert res["persons_removed"] == 1
        # all 4 faces under one surviving person
        survivors = {f.person_id for f in s.scalars(select(Face))}
        assert len(survivors) == 1


def test_does_not_merge_two_named(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        v1, v2, fr1, fr2 = _setup(s)
        _person_cluster(s, v1.id, fr1.id, axis=0, n=2, status="named", base_det=0)
        _person_cluster(s, v2.id, fr2.id, axis=0, n=2, status="named", base_det=100)
        s.commit()
        res = auto_merge_persons(s)
        s.commit()
        assert res["persons_removed"] == 0
        assert s.scalar(select(func.count()).select_from(Person)) == 2


def test_provisional_merges_into_named(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        v1, v2, fr1, fr2 = _setup(s)
        named_p, _, _ = _person_cluster(s, v1.id, fr1.id, axis=0, n=2, status="named", base_det=0)
        prov_p, _, _ = _person_cluster(s, v2.id, fr2.id, axis=0, n=2, status="unreviewed", base_det=100)
        s.commit()
        auto_merge_persons(s); s.commit()
        # everything ends under the NAMED person; faces are NOT locked by auto-merge
        assert {f.person_id for f in s.scalars(select(Face))} == {named_p.id}
        assert all(f.locked is False for f in s.scalars(select(Face)))
        assert s.get(Person, prov_p.id) is None


def test_respects_cannot_link(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        v1, v2, fr1, fr2 = _setup(s)
        p1, _, f1 = _person_cluster(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        p2, _, f2 = _person_cluster(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        s.add(FaceConstraint(face_a=f1[0].id, face_b=f2[0].id, type="CANNOT"))
        s.commit()
        res = auto_merge_persons(s); s.commit()
        assert res["persons_removed"] == 0
        assert s.scalar(select(func.count()).select_from(Person)) == 2


def test_auto_merge_is_undoable(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        v1, v2, fr1, fr2 = _setup(s)
        p1, _, _ = _person_cluster(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        p2, _, _ = _person_cluster(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        s.commit()
        auto_merge_persons(s); s.commit()
        token = s.scalar(select(ActionLog.snapshot)
                         .where(ActionLog.kind == "auto_merge"))
        import json
        tok = json.loads(token)["token"]
        undo(s, tok); s.commit()
        # both persons restored, each owning its 2 faces again
        assert s.scalar(select(func.count()).select_from(Person)) == 2
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id == p1.id)) == 2
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id == p2.id)) == 2


def test_idempotent_second_run_is_noop(tmp_path):
    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        v1, v2, fr1, fr2 = _setup(s)
        _person_cluster(s, v1.id, fr1.id, axis=0, n=2, base_det=0)
        _person_cluster(s, v2.id, fr2.id, axis=0, n=2, base_det=100)
        s.commit()
        auto_merge_persons(s); s.commit()
        res2 = auto_merge_persons(s); s.commit()
        assert res2["persons_removed"] == 0
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_automerge.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'framewise.faces.merge'`.

- [ ] **Step 3: Create `faces/merge.py`**

```python
# backend/framewise/faces/merge.py
"""Conservative, soft, reversible cross-person auto-merge.

Unifies the SAME identity that landed in multiple provisional Persons (typically
one per video) without the user-intent semantics of review.merge_clusters: it
does NOT lock faces and does NOT mark clusters 'named'. It never merges two
user-confirmed persons, never crosses a CANNOT-link, and is reversible through
the existing review.undo() (snapshot kind='auto_merge')."""
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.db.models import Face, FaceCluster, FaceConstraint, Person
from framewise.faces import cluster_config as cfg
from framewise.faces.medoids import person_representatives
from framewise.faces.review import _log, _snapshot_clusters, _snapshot_faces


def _confirmed_person_ids(session: Session) -> set[int]:
    """Persons the user has confirmed: any 'named' cluster or any locked face."""
    named = set(session.scalars(
        select(FaceCluster.person_id)
        .where(FaceCluster.status == "named", FaceCluster.person_id.is_not(None))))
    locked = set(session.scalars(
        select(Face.person_id)
        .where(Face.locked == True, Face.person_id.is_not(None))))  # noqa: E712
    return named | locked


def _blocked_person_pairs(session: Session) -> set[frozenset]:
    """{frozenset({pid_a, pid_b})} that must never merge: a CANNOT-link exists
    between a face of one person and a face of the other."""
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
    """Reassign all faces+clusters of gone_pids to survivor_pid (soft: no lock,
    status unchanged); bump moved cluster versions; delete emptied persons; log
    a reversible snapshot."""
    gone_persons = [session.get(Person, g) for g in gone_pids]
    gone_clusters = list(session.scalars(
        select(FaceCluster).where(FaceCluster.person_id.in_(gone_pids))))
    survivor_clusters = list(session.scalars(
        select(FaceCluster).where(FaceCluster.person_id == survivor_pid)))
    faces = list(session.scalars(select(Face).where(Face.person_id.in_(gone_pids))))
    snap = {
        "kind": "auto_merge",
        "faces": _snapshot_faces(faces),
        "clusters": _snapshot_clusters(gone_clusters + survivor_clusters),
        "created_person_id": None,
        "removed_persons": [{"id": p.id, "name": p.name, "cover_face_id": p.cover_face_id}
                            for p in gone_persons if p is not None],
    }
    for f in faces:
        f.person_id = survivor_pid          # keep cluster_id; do NOT lock
    for c in gone_clusters:
        c.person_id = survivor_pid
        c.version += 1                      # supersede concurrent reviewers
    _log(session, "auto_merge", snap)
    for p in gone_persons:
        if p is not None:
            session.delete(p)
    session.flush()


def auto_merge_persons(session: Session, *, merge_threshold: float = cfg.MERGE_COS,
                       rep_k: int = cfg.REP_K) -> dict:
    """Merge persons whose max representative-to-representative cosine >=
    merge_threshold, most-similar pair first. Guards: never two confirmed
    persons; never across a CANNOT-link (checked across whole groups, transitively).
    Survivor = the confirmed person if present, else lowest person id."""
    reps = person_representatives(session, k=rep_k)
    pids = list(reps.keys())
    if len(pids) < 2:
        return {"merged_pairs": 0, "persons_removed": 0}
    confirmed = _confirmed_person_ids(session)
    blocked = _blocked_person_pairs(session)

    pairs = []
    for i in range(len(pids)):
        for j in range(i + 1, len(pids)):
            a, b = pids[i], pids[j]
            if a in confirmed and b in confirmed:
                continue
            if frozenset((a, b)) in blocked:
                continue
            sim = float(np.max(reps[a] @ reps[b].T))
            if sim >= merge_threshold:
                pairs.append((sim, min(a, b), max(a, b)))
    pairs.sort(key=lambda t: (-t[0], t[1], t[2]))   # most similar first, deterministic

    parent = {p: p for p in pids}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def members(root: int) -> list[int]:
        return [p for p in pids if find(p) == root]

    merged_pairs = 0
    for _sim, a, b in pairs:
        ra, rb = find(a), find(b)
        if ra == rb:
            continue
        if ra in confirmed and rb in confirmed:
            continue
        ga, gb = members(ra), members(rb)
        if any(frozenset((x, y)) in blocked for x in ga for y in gb):
            continue
        if ra in confirmed:
            survivor, gone = ra, rb
        elif rb in confirmed:
            survivor, gone = rb, ra
        else:
            survivor, gone = (ra, rb) if ra < rb else (rb, ra)
        parent[gone] = survivor
        merged_pairs += 1

    groups: dict[int, list[int]] = {}
    for p in pids:
        groups.setdefault(find(p), []).append(p)

    persons_removed = 0
    for survivor, group in groups.items():
        gone = sorted(m for m in group if m != survivor)
        if not gone:
            continue
        _apply_merge(session, survivor, gone)
        persons_removed += len(gone)
    session.flush()
    return {"merged_pairs": merged_pairs, "persons_removed": persons_removed}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_automerge.py -v`
Expected: PASS (6 tests).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/merge.py backend/tests/test_faces_automerge.py
git commit -m "feat(faces): conservative reversible cross-person auto-merge"
```

---

## Task 7: Wire auto-merge into the recluster job

**Files:**
- Modify: `backend/framewise/faces/handlers.py:81-94` (`recluster_job`)
- Create: `backend/tests/test_faces_recluster_handler_automerge.py`

- [ ] **Step 1: Write the failing test**

```python
# backend/tests/test_faces_recluster_handler_automerge.py
import numpy as np
from unittest.mock import patch
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person


def test_recluster_job_runs_auto_merge():
    # auto_merge_persons must be invoked by the recluster job after recluster()
    with patch("framewise.faces.merge.auto_merge_persons",
               return_value={"merged_pairs": 0, "persons_removed": 0}) as m:
        import importlib
        handlers = importlib.import_module("framewise.faces.handlers")
        eng = make_engine("sqlite:///:memory:"); Base.metadata.create_all(eng)
        with eng.connect() as conn:
            handlers.recluster_job({}, {"conn": conn})
        assert m.called
```

> Note: if `recluster_job` imports `auto_merge_persons` by name at call time, patch `framewise.faces.handlers.auto_merge_persons` instead. Choose the patch target to match the import style used in Step 3 (import inside the function, as the file already does for `recluster`).

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_recluster_handler_automerge.py -v`
Expected: FAIL (`auto_merge_persons` not called).

- [ ] **Step 3: Edit `recluster_job`**

In `backend/framewise/faces/handlers.py`, in `recluster_job`, add the auto-merge call after `recluster(s)` and before the video status flip:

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

(Match the test's patch target: since the import is inside the function, patch `framewise.faces.merge.auto_merge_persons`.)

- [ ] **Step 4: Run tests to verify pass + no regression**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_recluster_handler_automerge.py tests/test_faces_recluster_handler.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/handlers.py backend/tests/test_faces_recluster_handler_automerge.py
git commit -m "feat(faces): recluster_job runs auto-merge after recluster"
```

---

## Task 8: Cross-video integration test (end-to-end clustering)

**Files:**
- Modify: `backend/tests/test_faces_recluster_realdata.py` (add one test; do not change existing ones)

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_faces_recluster_realdata.py`:

```python
def test_same_person_two_videos_ends_in_one_person(tmp_path):
    """Two 'videos' of one identity with appearance variation must converge to a
    single Person after recluster + auto_merge."""
    import numpy as np
    from sqlalchemy import select, func
    from framewise.db.session import make_engine, make_session_factory
    from framewise.db.models import (Base, Source, Video, DetectionFrame, Face, Person)
    from framewise.contracts.embeddings import pack_embedding, l2_normalize
    from framewise.faces.cluster import recluster
    from framewise.faces.merge import auto_merge_persons

    rng = np.random.RandomState(0)
    base = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))

    def vary(scale):
        return l2_normalize(base + scale * rng.randn(512).astype(np.float32))

    eng = make_engine(f"sqlite:///{tmp_path/'db.sqlite'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v1 = Video(source_id=src.id, abs_path="/a", content_hash="h1", filename="a"); s.add(v1)
        v2 = Video(source_id=src.id, abs_path="/b", content_hash="h2", filename="b"); s.add(v2); s.flush()
        fr1 = DetectionFrame(video_id=v1.id, ts_seconds=1, image_sha="a"*64); s.add(fr1)
        fr2 = DetectionFrame(video_id=v2.id, ts_seconds=1, image_sha="b"*64); s.add(fr2); s.flush()
        det = 0
        for (v, fr, scale) in [(v1, fr1, 0.15), (v2, fr2, 0.35)]:   # v2 more varied
            for _ in range(4):
                s.add(Face(video_id=v.id, frame_id=fr.id, det_index=det, bbox="[]",
                           det_score=0.9, crop_sha=f"{det:064d}",
                           embedding=pack_embedding(vary(scale)), quality_flags=0,
                           aligned=True))
                det += 1
        s.commit()
        recluster(s)
        auto_merge_persons(s)
        s.commit()
        # exactly one person owns all clustered faces of this identity
        people = s.scalars(select(Person)).all()
        assert len(people) == 1, f"expected 1 person, got {len(people)}"
        assert s.scalar(select(func.count()).select_from(Face)
                        .where(Face.person_id == people[0].id)) >= 6
```

- [ ] **Step 2: Run test to verify it fails (pre-merge baseline)**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_recluster_realdata.py::test_same_person_two_videos_ends_in_one_person -v`
Expected: PASS once Tasks 2/3/6 are in. If it FAILS with >1 person, the diagnostic-tuned `MERGE_COS` is too high for the synthetic variance — lower `MERGE_COS` toward the Task-1 `suggested_merge_cos` and document the chosen value. Do not lower below `CLUSTER_COS`.

- [ ] **Step 3: (If needed) adjust `MERGE_COS`**

If Step 2 failed, set `MERGE_COS` in `cluster_config.py` to the diagnostic-suggested value (or a value that separates genuine from impostor in Task 1), re-run, and note the rationale in the commit.

- [ ] **Step 4: Commit**

```bash
git add backend/tests/test_faces_recluster_realdata.py backend/framewise/faces/cluster_config.py
git commit -m "test(faces): cross-video same-person converges to one Person"
```

---

## Task 9: Full regression gate

- [ ] **Step 1: Run the whole backend suite**

Run: `cd backend && . .venv/bin/activate && pytest -q`
Expected: all green. Pay special attention to false-merge guards: `test_faces_recluster_constraints.py`, `test_faces_review_*`, `test_faces_undo.py`.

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

- **Spec coverage:** Diagnostic (Task 1 ↔ spec §4.1); min_cluster_size (Task 2 ↔ §4.5/Fix A); representatives (Task 3 ↔ §4.2/Fix B); multi-medoid assign (Task 4 ↔ §4.3); thresholds (Task 2 ↔ §4.5/Fix D); auto-merge + guards + soft + reversible (Tasks 5–6 ↔ §4.4/Fix C, §6); wiring (Task 7 ↔ §4.6); cross-video test (Task 8 ↔ §7); regression incl. false-merge guards (Task 9 ↔ §7). Model swap correctly absent (deferred, §8).
- **Placeholder scan:** none — every code/test step has full code and exact commands.
- **Type/name consistency:** `person_representatives(session, k=cfg.REP_K) -> dict[int, np.ndarray]` ((≤k,DIM)); `auto_merge_persons(session, *, merge_threshold=cfg.MERGE_COS, rep_k=cfg.REP_K) -> {"merged_pairs","persons_removed"}`; snapshot key `removed_persons` consumed by `undo()`; `cfg.REP_K/MERGE_COS/ASSIGN_COS/CLUSTER_COS/HDBSCAN_MIN_CLUSTER_SIZE` consistent across Tasks 2/3/4/6.

## Open items for persona review
- `MERGE_COS` default (0.55) is a guess until the Task-1 diagnostic runs on real data — confirm against `suggested_merge_cos`.
- `min_cluster_size=2` impact on singleton volume — quantify via diagnostic before merge.
- Transitive CANNOT-link guard across whole groups (implemented) vs. pair-only — confirm correctness/cost.
- `removed_persons` snapshot omits `created_at` (resets on undo) — acceptable?
- O(P²·k²) merge cost — add a warn-log threshold for large P?
