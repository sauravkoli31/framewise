# Framewise — Plan 2b: Face Clustering Engine

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Group the unclustered `faces` rows (from Plan 2a) into **people** — incrementally assign new faces to known people, and batch-cluster the rest with HDBSCAN into provisional persons — populating the `face_clusters` review queue. After this, a video reaches `ready` only once its faces are clustered, and you can query "which people appear in this video."

**Architecture:** A new clustering layer in `framewise.faces`: a similarity/matrix loader (faces → numpy `(N,512)`), **person medoids** (per-`person_id` representative embeddings), **online assignment** (new quality-passing faces → nearest person medoid if cosine ≥ 0.50), and **batch reclustering** (HDBSCAN over still-unassigned quality-passing faces → new provisional `Person` + `FaceCluster` rows; HDBSCAN noise → left unassigned/`needs_review`). `person_id` on a face is authoritative and is **never reassigned** by a later batch — reclustering only proposes for currently-unassigned faces, which makes it churn-free. A `RECLUSTER` job runs the batch; `DETECT_FACES` is changed to enqueue it (status `detecting → clustering → ready`).

**Out of scope (Plan 2c):** the review *operations* (name/merge/split/eject/not-a-person/bulk-assign), the `face_constraints` (must-link/cannot-link) they create and the **constraint-aware** reconciliation (super-points + cannot-link splits + locked-label inheritance), the review/filter **API**, and the api-side centroid cache. Plan 2b's `recluster` is structured so Plan 2c extends it (it already skips assigned/locked faces).

**Tech Stack:** Python 3.12; `scikit-learn` `HDBSCAN` (installed); `numpy`. Reuses Plan 0 (`unpack_embedding`/`l2_normalize`, `QualityFlag`, models `Face`/`FaceCluster`/`Person`, enums) + Plan 2a (the stored embeddings). No new deps.

**Prerequisites:** Plans 0/1/2a merged + green. ML deps installed. PD face fixtures present. `cd backend && . .venv/bin/activate`.

**Shippable defaults (spec §7):** online-assign cosine ≥ **0.50**; HDBSCAN `min_cluster_size=3`, `min_samples=1`, **euclidean metric on L2-normalized vectors** (monotonic with cosine; avoids sklearn's slow cosine path). Only **quality-passing** faces (`quality_flags == 0`) may seed a cluster or be a medoid; low-quality faces may be assigned later but never seed. Thresholds live in `faces/cluster_config.py`, overridable per call (tests override `min_cluster_size`).

---

## File Structure

```
backend/framewise/faces/
  cluster_config.py   # thresholds (ASSIGN_COS, HDBSCAN params)
  similarity.py       # load_face_matrix(session, where) -> (ids, NxD float32); cosine_matrix
  medoids.py          # person_medoids(session) -> {person_id: vec}; rebuild_cluster_stats
  cluster.py          # online_assign(...), recluster(...)  [the engine]
  handlers.py         # MODIFY: DETECT_FACES enqueues RECLUSTER; add RECLUSTER handler
backend/tests/
  test_faces_similarity.py  test_faces_medoids.py
  test_faces_cluster_online.py  test_faces_recluster.py
  test_faces_recluster_realdata.py  test_faces_recluster_handler.py
```

---

## Task 1: Clustering config

**Files:** Create `backend/framewise/faces/cluster_config.py`, `backend/tests/test_faces_similarity.py` is Task 2 — here just the config + a trivial import test inline in Task 2. (No separate test for constants.)

- [ ] **Step 1: Create** `backend/framewise/faces/cluster_config.py`:

```python
# Shippable clustering defaults (spec §7). Overridable per call; per-library
# self-tuning from user merge/split pairs is a later refinement.
ASSIGN_COS = 0.50           # online: assign a new face to a person if cosine >= this
HDBSCAN_MIN_CLUSTER_SIZE = 3
HDBSCAN_MIN_SAMPLES = 1
```

- [ ] **Step 2: Commit**

```bash
git add backend/framewise/faces/cluster_config.py
git commit -m "feat(faces): clustering config defaults (assign/HDBSCAN)"
```

---

## Task 2: Face embedding matrix loader (`faces/similarity.py`)

**Files:** Create `backend/framewise/faces/similarity.py`, `backend/tests/test_faces_similarity.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_similarity.py`

```python
import numpy as np
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Video, Source, DetectionFrame, Face
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.similarity import load_face_matrix


def _seed(session, n, dim=512):
    src = Source(label="s", root_path="/x"); session.add(src); session.flush()
    v = Video(source_id=src.id, abs_path="/x/a.mp4", content_hash="h", filename="a.mp4"); session.add(v); session.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1.0, image_sha="a"*64); session.add(fr); session.flush()
    rng = np.random.RandomState(0)
    for i in range(n):
        emb = l2_normalize(rng.randn(dim).astype(np.float32))
        session.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]",
                         det_score=0.9, crop_sha=f"{i:064d}", embedding=pack_embedding(emb),
                         quality_flags=0, aligned=True))
    session.flush()
    return v.id


def test_load_face_matrix_returns_ids_and_unit_rows(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        _seed(s, 5); s.commit()
        ids, mat = load_face_matrix(s, Face.person_id.is_(None))
        assert len(ids) == 5 and mat.shape == (5, 512) and mat.dtype == np.float32
        norms = np.linalg.norm(mat, axis=1)
        assert np.allclose(norms, 1.0, atol=1e-3)


def test_load_face_matrix_empty(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        ids, mat = load_face_matrix(s, Face.person_id.is_(None))
        assert ids == [] and mat.shape == (0, 512)
```

- [ ] **Step 2: Run to verify it fails** — `pytest tests/test_faces_similarity.py -v` → FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/faces/similarity.py`:

```python
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import DIM, unpack_embedding
from framewise.db.models import Face


def load_face_matrix(session: Session, *where) -> tuple[list[int], np.ndarray]:
    """Load (face_id, embedding) for faces matching the WHERE clauses (and having
    an embedding). Returns (ids, matrix) where matrix is (N, DIM) float32; rows
    are already L2-normalized (stored that way)."""
    stmt = select(Face.id, Face.embedding).where(Face.embedding.is_not(None), *where).order_by(Face.id)
    rows = session.execute(stmt).all()
    if not rows:
        return [], np.zeros((0, DIM), dtype=np.float32)
    ids = [r[0] for r in rows]
    mat = np.stack([unpack_embedding(r[1]) for r in rows]).astype(np.float32)
    return ids, mat


def cosine_to_refs(vec: np.ndarray, refs: np.ndarray) -> np.ndarray:
    """Cosine of a unit `vec` against each unit row of `refs` (M,DIM) -> (M,).
    Unit vectors => cosine == dot."""
    if refs.shape[0] == 0:
        return np.zeros((0,), dtype=np.float32)
    return refs @ vec
```

- [ ] **Step 4: Run to verify pass** — `pytest tests/test_faces_similarity.py -v` → PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/similarity.py backend/tests/test_faces_similarity.py
git commit -m "feat(faces): face embedding matrix loader + cosine helper"
```

---

## Task 3: Person medoids + cluster stats (`faces/medoids.py`)

**Files:** Create `backend/framewise/faces/medoids.py`, `backend/tests/test_faces_medoids.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_medoids.py`

```python
import numpy as np
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.medoids import person_medoids


def _face(s, v, fr, idx, emb, person_id=None, flags=0):
    s.add(Face(video_id=v, frame_id=fr, det_index=idx, bbox="[]", det_score=0.9,
               crop_sha=f"{idx:064d}", embedding=pack_embedding(emb), quality_flags=flags,
               aligned=True, person_id=person_id)); s.flush()


def test_person_medoid_is_unit_and_near_its_members(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        base = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
        for i in range(3):
            jitter = base + 0.01 * np.random.RandomState(i).randn(512).astype(np.float32)
            _face(s, v.id, fr.id, i, l2_normalize(jitter), person_id=p.id)
        s.commit()
        med = person_medoids(s)
        assert p.id in med
        m = med[p.id]
        assert abs(np.linalg.norm(m) - 1.0) < 1e-3
        assert float(np.dot(m, base)) > 0.9   # medoid near the cluster center
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/faces/medoids.py`:

```python
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import l2_normalize, unpack_embedding
from framewise.db.models import Face


def person_medoids(session: Session) -> dict[int, np.ndarray]:
    """Per-person representative embedding = L2-normalized mean of that person's
    QUALITY-PASSING faces (low-quality faces never represent a person). Returns
    {person_id: unit vec(DIM)}."""
    rows = session.execute(
        select(Face.person_id, Face.embedding)
        .where(Face.person_id.is_not(None), Face.embedding.is_not(None),
               Face.quality_flags == 0)
    ).all()
    acc: dict[int, list[np.ndarray]] = {}
    for pid, blob in rows:
        acc.setdefault(pid, []).append(unpack_embedding(blob))
    return {pid: l2_normalize(np.mean(np.stack(vs), axis=0)) for pid, vs in acc.items()}
```

- [ ] **Step 4: Run to verify pass** — PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/medoids.py backend/tests/test_faces_medoids.py
git commit -m "feat(faces): per-person medoids (L2-norm mean of quality faces)"
```

---

## Task 4: Online assignment (`faces/cluster.py` — `assign_online`)

**Files:** Create `backend/framewise/faces/cluster.py`, `backend/tests/test_faces_cluster_online.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_cluster_online.py`

```python
import numpy as np
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.cluster import assign_online


def _setup(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    return eng, make_session_factory(eng)


def _add_face(s, v, fr, idx, emb, person_id=None, flags=0):
    f = Face(video_id=v, frame_id=fr, det_index=idx, bbox="[]", det_score=0.9,
             crop_sha=f"{idx:064d}", embedding=pack_embedding(emb), quality_flags=flags,
             aligned=True, person_id=person_id)
    s.add(f); s.flush(); return f


def test_assign_online_matches_existing_person(tmp_path):
    eng, Session = _setup(tmp_path)
    base = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
    far = l2_normalize(np.array([0.0, 1.0]+[0.0]*510, dtype=np.float32))
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        _add_face(s, v.id, fr.id, 0, base, person_id=p.id)        # existing member
        new_close = _add_face(s, v.id, fr.id, 1, l2_normalize(base + 0.02*np.random.RandomState(1).randn(512).astype(np.float32)))
        new_far = _add_face(s, v.id, fr.id, 2, far)               # unrelated
        s.commit()
        n = assign_online(s, v.id)
        s.commit()
        assert s.get(Face, new_close.id).person_id == p.id        # matched
        assert s.get(Face, new_far.id).person_id is None          # below threshold -> unassigned
        assert n == 1
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/faces/cluster.py` (the online portion; `recluster` added in Task 5):

```python
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.db.models import Face
from framewise.faces import cluster_config as cfg
from framewise.faces.medoids import person_medoids
from framewise.faces.similarity import cosine_to_refs


def assign_online(session: Session, video_id: int,
                  threshold: float = cfg.ASSIGN_COS) -> int:
    """Assign each unassigned, quality-passing face of `video_id` to the nearest
    existing person medoid if cosine >= threshold. Returns the number assigned.
    Faces with no match stay unassigned for the next batch recluster."""
    medoids = person_medoids(session)
    if not medoids:
        return 0
    pids = list(medoids.keys())
    refs = np.stack([medoids[p] for p in pids])           # (P, DIM)
    faces = session.scalars(
        select(Face).where(Face.video_id == video_id, Face.person_id.is_(None),
                           Face.embedding.is_not(None), Face.quality_flags == 0)
    ).all()
    from framewise.contracts.embeddings import unpack_embedding
    assigned = 0
    for f in faces:
        vec = unpack_embedding(f.embedding)
        sims = cosine_to_refs(vec, refs)
        j = int(np.argmax(sims))
        if float(sims[j]) >= threshold:
            f.person_id = pids[j]
            assigned += 1
    session.flush()
    return assigned
```

- [ ] **Step 4: Run to verify pass** — PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/cluster.py backend/tests/test_faces_cluster_online.py
git commit -m "feat(faces): online assignment of new faces to person medoids"
```

---

## Task 5: Batch recluster (`faces/cluster.py` — `recluster`)

**Files:** Modify `backend/framewise/faces/cluster.py`; Create `backend/tests/test_faces_recluster.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_recluster.py` (deterministic synthetic embeddings: two tight groups + one outlier)

```python
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.cluster import recluster


def _seed_groups(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
    centers = [np.array([1.0]+[0.0]*511), np.array([0.0,1.0]+[0.0]*510)]
    idx = 0
    for c in centers:
        for k in range(4):                       # 4 faces per group
            jit = c + 0.02*np.random.RandomState(idx).randn(512)
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox="[]", det_score=0.9,
                       crop_sha=f"{idx:064d}", embedding=pack_embedding(l2_normalize(jit.astype(np.float32))),
                       quality_flags=0, aligned=True)); idx += 1
    # one far outlier -> HDBSCAN noise
    out = l2_normalize(np.array([0.0,0.0,1.0]+[0.0]*509, dtype=np.float32))
    s.add(Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox="[]", det_score=0.9,
               crop_sha=f"{idx:064d}", embedding=pack_embedding(out), quality_flags=0, aligned=True))
    s.flush()


def test_recluster_forms_two_persons_and_leaves_noise(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        _seed_groups(s); s.commit()
        recluster(s, min_cluster_size=3); s.commit()
        # two provisional people, each with 4 faces
        people = list(s.scalars(select(Person)))
        assert len(people) == 2
        sizes = sorted(s.scalar(select(func.count()).select_from(Face).where(Face.person_id == p.id)) for p in people)
        assert sizes == [4, 4]
        # the outlier stays unassigned (noise)
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id.is_(None))) == 1
        # one FaceCluster per person, status unreviewed, has a medoid
        clusters = list(s.scalars(select(FaceCluster)))
        assert len(clusters) == 2
        assert all(c.status == "unreviewed" and c.size == 4 and c.medoid_face_ids for c in clusters)
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — append `recluster` to `backend/framewise/faces/cluster.py`:

```python
import json

from sklearn.cluster import HDBSCAN

from framewise.contracts.embeddings import l2_normalize, unpack_embedding
from framewise.db.models import FaceCluster, Person
from framewise.faces.similarity import load_face_matrix


def recluster(session: Session, *,
              min_cluster_size: int = cfg.HDBSCAN_MIN_CLUSTER_SIZE,
              min_samples: int = cfg.HDBSCAN_MIN_SAMPLES) -> dict:
    """Batch-cluster the currently-UNASSIGNED, quality-passing faces with HDBSCAN
    into new provisional Person + FaceCluster rows. Already-assigned faces (a
    person_id is authoritative) are untouched, so this is incremental and
    churn-free. HDBSCAN noise (-1) is left unassigned (needs_review).

    NOTE (Plan 2c): this does NOT yet honor face_constraints (must/cannot-link)
    or locked-label inheritance — those land with the review operations that
    create them. It already skips assigned faces, so 2c only adds constraints."""
    ids, mat = load_face_matrix(session, Face.person_id.is_(None),
                                Face.quality_flags == 0)
    if len(ids) < min_cluster_size:
        return {"clustered": 0, "noise": len(ids)}
    # euclidean on unit vectors is monotonic with cosine; HDBSCAN's cosine path is slow/flaky
    labels = HDBSCAN(min_cluster_size=min_cluster_size, min_samples=min_samples,
                     metric="euclidean").fit_predict(mat)
    clustered = 0
    for label in sorted(set(int(x) for x in labels) - {-1}):
        members = [i for i, lb in zip(ids, labels) if int(lb) == label]
        rows = mat[[k for k, lb in enumerate(labels) if int(lb) == label]]
        centroid = l2_normalize(np.mean(rows, axis=0))
        # medoid face = member whose embedding is closest to the centroid
        sims = rows @ centroid
        medoid_face = members[int(np.argmax(sims))]
        person = Person(name=f"Person {label + 1}")
        session.add(person); session.flush()
        cluster = FaceCluster(person_id=person.id, size=len(members), status="unreviewed",
                              centroid=pack_embedding(centroid),
                              medoid_face_ids=json.dumps([medoid_face]), version=1)
        session.add(cluster); session.flush()
        person.cover_face_id = medoid_face
        session.execute(
            Face.__table__.update().where(Face.id.in_(members))
            .values(person_id=person.id, cluster_id=cluster.id))
        clustered += len(members)
    session.flush()
    noise = len(ids) - clustered
    return {"clustered": clustered, "noise": noise}
```
(Add `from framewise.contracts.embeddings import pack_embedding` to the imports at the top of cluster.py.)

- [ ] **Step 4: Run to verify pass** — `pytest tests/test_faces_recluster.py -v` → PASS. (If sklearn HDBSCAN emits convergence warnings, they are not DeprecationWarnings so won't fail; if any do, filter narrowly in the test.)

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/cluster.py backend/tests/test_faces_recluster.py
git commit -m "feat(faces): batch HDBSCAN recluster -> provisional persons + clusters"
```

---

## Task 6: Real-data clustering purity

**Files:** Create `backend/tests/test_faces_recluster_realdata.py`

- [ ] **Step 1: Write the test** (embed the 4 PD fixture faces through the real pipeline, insert as Face rows, recluster with `min_cluster_size=2`, assert 2 pure clusters):

```python
import json
import cv2
import numpy as np
from pathlib import Path
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.contracts.embeddings import pack_embedding
from framewise.faces.pipeline import process_frame
from framewise.faces.cluster import recluster

FACES = Path(__file__).resolve().parents[2] / "fixtures" / "faces"
LABELS = [("personA_1.jpg", "A"), ("personA_2.jpg", "A"),
          ("personB_1.jpg", "B"), ("personB_2.jpg", "B")]


def test_real_faces_cluster_into_two_pure_people(tmp_path):
    if not (FACES / "personA_1.jpg").exists():
        import pytest; pytest.skip("face fixtures missing")
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        truth = {}
        for idx, (fname, ident) in enumerate(LABELS):
            r = process_frame(cv2.imread(str(FACES / fname)))[0]
            f = Face(video_id=v.id, frame_id=fr.id, det_index=idx, bbox="[]", det_score=float(r.det_score),
                     crop_sha=f"{idx:064d}", embedding=pack_embedding(r.embedding), quality_flags=0, aligned=True)
            s.add(f); s.flush(); truth[f.id] = ident
        recluster(s, min_cluster_size=2); s.commit()
        # exactly 2 people, each pure (all members share one ground-truth identity)
        people = list(s.scalars(select(Person)))
        assert len(people) == 2
        for p in people:
            members = list(s.scalars(select(Face).where(Face.person_id == p.id)))
            idents = {truth[f.id] for f in members}
            assert len(idents) == 1 and len(members) == 2
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id.is_(None))) == 0
```

- [ ] **Step 2: Run to verify pass** — `pytest tests/test_faces_recluster_realdata.py -v` → PASS (real ArcFace embeddings of the 2 PD identities separate cleanly: same ≈ 0.76, different ≈ 0.03, so HDBSCAN forms 2 pure clusters).

- [ ] **Step 3: Commit**

```bash
git add backend/tests/test_faces_recluster_realdata.py
git commit -m "test(faces): real-data clustering purity (2 PD identities -> 2 pure people)"
```

---

## Task 7: RECLUSTER handler + wire DETECT_FACES → RECLUSTER

**Files:** Modify `backend/framewise/faces/handlers.py`; Create `backend/tests/test_faces_recluster_handler.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_recluster_handler.py` (a face-clip → DETECT_FACES → RECLUSTER → faces assigned to a person; video READY)

```python
import shutil, subprocess
from pathlib import Path
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, Face, Person, Job
from framewise.contracts.enums import JobType, VideoStatus
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
import framewise.media.handlers  # noqa: F401
import framewise.faces.handlers as FH  # noqa: F401

FACES = Path(__file__).resolve().parents[2] / "fixtures" / "faces"


def _face_clip(dst, seconds=4):
    img = FACES / "personA_1.jpg"
    if not img.exists():
        import pytest; pytest.skip("face fixture missing")
    ff = shutil.which("ffmpeg")
    subprocess.run([ff, "-y", "-loop", "1", "-i", str(img), "-t", str(seconds),
                    "-r", "10", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-vf", "scale=640:640", str(dst)], check=True, capture_output=True)


def _drain(eng):
    with eng.connect() as conn:
        for _ in range(800):
            if not run_once(conn, "w1"):
                break


def test_detect_then_recluster_groups_faces(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setattr("framewise.media.handlers.DATA_DIR", data)
    monkeypatch.setattr(FH, "DATA_DIR", data)
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    srcdir = tmp_path / "media"; srcdir.mkdir()
    _face_clip(srcdir / "face.mp4", seconds=6)   # longer -> >=3 detection frames -> >=3 faces
    with Session() as s:
        src = Source(label="m", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()
    _drain(eng)
    with Session() as s:
        v = s.scalar(select(Video))
        assert v.status == VideoStatus.READY.value          # ready only after clustering
        nfaces = s.scalar(select(func.count()).select_from(Face))
        assert nfaces >= 3
        # the same face across frames clusters into one person
        assert s.scalar(select(func.count()).select_from(Person)) == 1
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id.is_not(None))) == nfaces
        assert s.scalar(select(func.count()).select_from(Job).where(Job.status == "failed")) == 0
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Modify `faces/handlers.py`** — change the DETECT_FACES terminal to enqueue RECLUSTER (set status CLUSTERING), and add a RECLUSTER handler. Replace the terminal block of `detect_faces`:

```python
        # Faces stored. Try a quick online assignment to known people, then hand
        # off to a batch recluster; the video is READY only after clustering.
        from framewise.faces.cluster import assign_online
        assign_online(s, v.id)
        v.status = VideoStatus.CLUSTERING.value
        from framewise.jobs import queue as q
        q.enqueue(s, JobType.RECLUSTER, {"reason": f"video:{v.id}"}, priority=50)
```
(remove the old `v.status = VideoStatus.READY.value` from detect_faces) and add the new handler at the end of the file:

```python
@register(JobType.RECLUSTER)
def recluster_job(payload: dict, ctx: dict) -> None:
    from sqlalchemy.orm import Session
    from framewise.contracts.enums import VideoStatus as VS
    from framewise.db.models import Video
    from framewise.faces.cluster import recluster
    from sqlalchemy import select, update
    with Session(bind=ctx["conn"]) as s:
        recluster(s)
        # any video still in CLUSTERING with all-or-no faces is now done
        s.execute(update(Video).where(Video.status == VS.CLUSTERING.value)
                  .values(status=VS.READY.value))
        s.commit()
```
Imports needed at the top of `handlers.py`: ensure `from framewise.contracts.enums import JobType, VideoStatus` already present (it is); `register` already imported.

- [ ] **Step 4: Run to verify pass + full suite**

Run: `pytest tests/test_faces_recluster_handler.py -v` then `pytest -q`
Expected: face-clip → ≥3 faces in 1 person, video READY, 0 failed. Full suite green — confirm the Plan-1/2a faceless-clip tests still reach READY (no faces → recluster does nothing → the CLUSTERING→READY update still fires; verify those clips end READY). **If a faceless video gets stuck in CLUSTERING** (because RECLUSTER's blanket `CLUSTERING→READY` update needs a RECLUSTER job to have run), confirm DETECT_FACES always enqueues RECLUSTER even when 0 faces — it does (the terminal enqueues unconditionally).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/handlers.py backend/tests/test_faces_recluster_handler.py
git commit -m "feat(faces): RECLUSTER handler; DETECT_FACES enqueues it (ready after clustering)"
```

---

## Task 8: Update handoff doc

**Files:** Modify `docs/superpowers/plans/phase-0-handoff.md`

- [ ] **Step 1:** Under "Agent B — faces", record Plan 2b delivered (online assignment, person medoids, batch HDBSCAN recluster → provisional persons + face_clusters review rows, real-data purity, RECLUSTER job; status now `detecting → clustering → ready`). Note Plan 2c remaining: the review operations (name/merge/split/eject/not-a-person/bulk-assign) + the `face_constraints` they create + **constraint-aware reconciliation** (must-link super-points, cannot-link splits, locked-label inheritance — `recluster` is structured to extend), the review/filter **API**, the api-side centroid cache, and server-backed undo. Also: blanket `CLUSTERING→READY` in the RECLUSTER handler is a Plan-2b simplification — Plan 2c should make it per-video-precise; and the `DBWriter` bulk path for large face batches.

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/plans/phase-0-handoff.md
git commit -m "docs: mark Plan 2b (clustering engine) delivered in handoff"
```

---

## Self-Review

**Spec coverage (Plan 2b = spec §7 clustering engine, minus constraint-aware review):**
- Online k-NN assignment to person medoids (cosine ≥ 0.50) → Task 4 ✓
- Person medoids (L2-norm mean of quality faces) → Task 3 ✓
- Batch HDBSCAN (min_cluster_size=3, min_samples=1, euclidean on L2-norm) → provisional persons + `face_clusters` review rows → Task 5 ✓
- `person_id` authoritative / churn-free (recluster only touches unassigned) → Task 5 ✓
- HDBSCAN noise → unassigned/needs_review → Task 5 ✓
- Quality gate: only `quality_flags==0` faces seed/represent → Tasks 3,4,5 ✓
- Real-data purity (2 identities → 2 pure people) → Task 6 ✓
- RECLUSTER job; `DETECT_FACES` enqueues it; ready after clustering → Task 7 ✓
- Shippable thresholds in config → Task 1 ✓

**Deferred to Plan 2c (documented):** review operations + `face_constraints` (must/cannot-link) + constraint-aware reconciliation (super-points, cannot-link splits, locked-label inheritance), review/filter API, centroid cache, undo, per-video-precise CLUSTERING→READY. Self-tuning calibration from user pairs. DBWriter bulk path.

**Placeholder scan:** code is concrete; HDBSCAN params + thresholds explicit; the recluster's deferred-constraint behavior is documented, not a placeholder.

**Type consistency:** `load_face_matrix(session,*where)->(ids,mat)`, `cosine_to_refs(vec,refs)`, `person_medoids(session)->{pid:vec}`, `assign_online(session,video_id,threshold)->int`, `recluster(session,*,min_cluster_size,min_samples)->dict`, and `FaceCluster`(person_id,centroid,medoid_face_ids,size,status,version) / `Person`(name,cover_face_id) / `Face`(person_id,cluster_id,quality_flags,embedding) columns are consistent across tasks and match the Plan-0 frozen schema. Reuses `unpack_embedding`/`l2_normalize`/`pack_embedding`/`DIM`.
