# Framewise — Plan 2c: Face Review & People Filter

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a user turn the provisional face clusters from Plan 2b into named, corrected people — name / merge / eject / not-a-person / bulk-assign, all reversible — and then filter videos by "these people together (AND) / any of these (OR)". This is the backend that makes the product's promise (search videos by person) real; the Face Review UI (Plan 5) drives it.

**Architecture:** A `faces/review.py` service with the mutating operations, each of which (a) mutates `faces` (`person_id`, `locked`) and/or `face_constraints`, and (b) records a reversible snapshot in a new `action_log` table for server-backed undo. Naming/merging **locks** faces (`person_id` set + `locked=True`) — `recluster` already skips assigned faces, so locked faces are stable across future batches. The only constraint `recluster` must actively honor is **cannot-link** (from ejects: don't re-merge faces the user pulled apart). "Not a person" sets a new `Face.ignored` flag (excluded from clustering, review, and the filter). A review/filter API (`/api/clusters`, `/api/people`, `/api/videos?people=&match=`) exposes it all, with `{undo_token, resulting_state}` responses and `409` on stale cluster versions.

**Tech Stack:** Python 3.12; SQLAlchemy + Alembic (new `action_log` table + `Face.ignored` column); FastAPI (typed envelopes, same pattern as Plans 1/2a). Reuses Plan 2b (`recluster`, medoids, `FaceCluster`/`Person`/`Face`/`FaceConstraint`), Plan 0 envelope/pagination. No new pip deps.

**Out of scope (later):** api-side centroid cache + "find similar faces/videos" (Plan 3 discovery); per-library threshold self-tuning; the spec's must-link super-point path (unneeded — merge locks instead).

**Prerequisites:** Plans 0/1/2a/2b merged + green. `cd backend && . .venv/bin/activate`.

---

## File Structure

```
backend/framewise/
  db/models.py                      # MODIFY: ActionLog model; Face.ignored column
  framewise/alembic/versions/...    # new migration (action_log + faces.ignored)
  faces/review.py                   # name/merge/eject/not_a_person/bulk_assign + undo
  faces/cluster.py                  # MODIFY: recluster honors cannot-link; skips ignored
  faces/handlers.py                 # MODIFY: recluster skip ignored already via cluster.py
  contracts/enums.py                # MODIFY: add ActionKind enum (optional) / reuse strings
  api/routers/faces.py              # /api/clusters review + actions + /actions/undo
  api/routers/people.py             # /api/people, /api/people/{id}
  api/routers/videos.py             # GET /api/videos?people=&match= (people filter)
  api/app.py                        # include the three routers
backend/tests/
  test_migration_2c.py  test_faces_review_name.py  test_faces_review_merge.py
  test_faces_review_eject.py  test_faces_review_notperson_bulk.py
  test_faces_recluster_constraints.py  test_faces_undo.py
  test_api_clusters.py  test_api_people_filter.py
```

---

## Task 1: Migration — `action_log` table + `Face.ignored`

**Files:** Modify `backend/framewise/db/models.py`; new Alembic migration; Create `backend/tests/test_migration_2c.py`

- [ ] **Step 1: Add to `backend/framewise/db/models.py`** — a `Face.ignored` column (after `locked`) and an `ActionLog` model:

```python
# in class Face, after `locked`:
    ignored: Mapped[bool] = mapped_column(Boolean, default=False)

# new model at end of file:
class ActionLog(Base):
    __tablename__ = "action_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String)            # name|merge|eject|not_a_person|bulk_assign
    snapshot: Mapped[str] = mapped_column(Text)          # JSON: prior face/person/constraint state
    undone: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
```
Add an index on `Face.ignored` to `Face.__table_args__`: `Index("ix_faces_ignored", "ignored")`.

- [ ] **Step 2: Generate the migration**

```bash
cd backend && . .venv/bin/activate && alembic revision --autogenerate -m "action_log + faces.ignored"
```
Open the generated file; confirm it creates `action_log`, adds `faces.ignored` (with a server_default or batch-friendly default — for retired embedded database batch mode, add the column with `server_default=sa.text("0")` then it's fine), and the `ix_faces_ignored` index. (If autogenerate omits a default for the new non-null bool on existing rows, add `server_default=sa.false()` in the migration so existing rows get `ignored=False`.)

- [ ] **Step 3: Write the test** — `backend/tests/test_migration_2c.py`

```python
import subprocess, sys
from pathlib import Path
from sqlalchemy import create_engine, inspect

BACKEND = Path(__file__).resolve().parents[1]
ALEMBIC = [sys.executable, "-m", "alembic"]


def test_action_log_and_ignored_present(tmp_path):
    db = tmp_path / "m.db"
    subprocess.run([*ALEMBIC, "-x", f"url=retired embedded database:///{db}", "upgrade", "head"], cwd=BACKEND, check=True)
    insp = inspect(create_engine(f"retired embedded database:///{db}"))
    assert "action_log" in insp.get_table_names()
    cols = {c["name"] for c in insp.get_columns("faces")}
    assert "ignored" in cols
```

- [ ] **Step 4: Run** — `pytest tests/test_migration_2c.py tests/test_models.py -q` → PASS (models + migration consistent). Run `pytest -q` full suite.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/db/models.py backend/framewise/alembic/versions backend/tests/test_migration_2c.py
git commit -m "feat(db): action_log table + faces.ignored (review/undo support)"
```

---

## Task 2: Review op — `name_cluster` (`faces/review.py`)

**Files:** Create `backend/framewise/faces/review.py`; Create `backend/tests/test_faces_review_name.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_review_name.py`

```python
import numpy as np
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster, ActionLog
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.review import name_cluster, ReviewError


def _cluster_of(s, n=3):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
    p = Person(name="Person 1"); s.add(p); s.flush()
    c = FaceCluster(person_id=p.id, size=n, status="unreviewed", version=1); s.add(c); s.flush()
    base = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
    for i in range(n):
        s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9,
                   crop_sha=f"{i:064d}", embedding=pack_embedding(base), quality_flags=0,
                   aligned=True, person_id=p.id, cluster_id=c.id))
    s.flush(); return c, p


def test_name_new_person_locks_faces_and_logs(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        c, _prov = _cluster_of(s, 3); s.commit()
        res = name_cluster(s, c.id, c.version, name="Mom")
        s.commit()
        person = s.scalar(select(Person).where(Person.name == "Mom"))
        assert person is not None
        faces = list(s.scalars(select(Face).where(Face.cluster_id == c.id)))
        assert all(f.person_id == person.id and f.locked for f in faces)
        assert s.get(FaceCluster, c.id).status == "named"
        assert s.scalar(select(ActionLog)) is not None       # undo snapshot recorded
        assert "undo_token" in res


def test_name_stale_version_conflicts(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        c, _ = _cluster_of(s, 3); s.commit()
        import pytest
        with pytest.raises(ReviewError):
            name_cluster(s, c.id, c.version + 99, name="X")    # stale version
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/faces/review.py`:

```python
import json
import secrets
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.db.models import ActionLog, Face, FaceCluster, Person


class ReviewError(Exception):
    pass


def _check_version(cluster: FaceCluster, expected: int) -> None:
    if cluster.version != expected:
        raise ReviewError(f"cluster_superseded: have v{cluster.version}, got v{expected}")


def _snapshot_faces(faces: list[Face]) -> list[dict]:
    return [{"id": f.id, "person_id": f.person_id, "cluster_id": f.cluster_id,
             "locked": f.locked, "ignored": f.ignored} for f in faces]


def _log(session: Session, kind: str, snapshot: dict) -> str:
    token = secrets.token_hex(8)
    snapshot["token"] = token
    session.add(ActionLog(kind=kind, snapshot=json.dumps(snapshot)))
    session.flush()
    return token


def name_cluster(session: Session, cluster_id: int, version: int,
                 name: str | None = None, person_id: int | None = None) -> dict:
    """Assign every face in the cluster to a person (existing `person_id` or a new
    one named `name`), LOCK them (person_id authoritative + locked=True), mark the
    cluster 'named', bump its version, and record an undo snapshot."""
    c = session.get(FaceCluster, cluster_id)
    if c is None:
        raise ReviewError("cluster not found")
    _check_version(c, version)
    if person_id is not None:
        person = session.get(Person, person_id)
        if person is None:
            raise ReviewError("person not found")
    elif name:
        person = Person(name=name); session.add(person); session.flush()
    else:
        raise ReviewError("name or person_id required")
    faces = list(session.scalars(select(Face).where(Face.cluster_id == cluster_id)))
    snap = {"kind": "name", "cluster_id": cluster_id, "faces": _snapshot_faces(faces),
            "created_person_id": (person.id if name and person_id is None else None)}
    for f in faces:
        f.person_id = person.id
        f.locked = True
    c.status = "named"
    c.version += 1
    token = _log(session, "name", snap)
    session.flush()
    return {"undo_token": token, "person_id": person.id, "cluster_version": c.version}
```

- [ ] **Step 4: Run to verify pass** — PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/review.py backend/tests/test_faces_review_name.py
git commit -m "feat(faces): name_cluster review op (lock faces, version, undo log)"
```

---

## Task 3: Review op — `merge_clusters`

**Files:** Modify `backend/framewise/faces/review.py`; Create `backend/tests/test_faces_review_merge.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_review_merge.py`

```python
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.review import merge_clusters


def _mk_cluster(s, v, fr, name, n, base_axis):
    p = Person(name=name); s.add(p); s.flush()
    c = FaceCluster(person_id=p.id, size=n, status="unreviewed", version=1); s.add(c); s.flush()
    e = np.zeros(512, dtype=np.float32); e[base_axis] = 1.0; e = l2_normalize(e)
    for i in range(n):
        s.add(Face(video_id=v, frame_id=fr, det_index=(base_axis*100+i), bbox="[]", det_score=0.9,
                   crop_sha=f"{base_axis*100+i:064d}", embedding=pack_embedding(e), quality_flags=0,
                   aligned=True, person_id=p.id, cluster_id=c.id))
    s.flush(); return c, p


def test_merge_unions_faces_into_one_person(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        c1, p1 = _mk_cluster(s, v.id, fr.id, "P1", 3, 0)
        c2, p2 = _mk_cluster(s, v.id, fr.id, "P2", 2, 1)
        s.commit()
        res = merge_clusters(s, [c1.id, c2.id], [c1.version, c2.version], target_name="Rahul")
        s.commit()
        rahul = s.scalar(select(Person).where(Person.name == "Rahul"))
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id == rahul.id)) == 5
        assert all(f.locked for f in s.scalars(select(Face).where(Face.person_id == rahul.id)))
        assert "undo_token" in res
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — append to `backend/framewise/faces/review.py`:

```python
def merge_clusters(session: Session, cluster_ids: list[int], versions: list[int],
                   target_name: str | None = None, target_person_id: int | None = None) -> dict:
    """Union all faces of the given clusters under one person (existing or new)
    and LOCK them; mark all source clusters 'named' + bump versions. Undo-logged."""
    if len(cluster_ids) != len(versions) or len(cluster_ids) < 2:
        raise ReviewError("need >=2 clusters with matching versions")
    clusters = []
    for cid, ver in zip(cluster_ids, versions):
        c = session.get(FaceCluster, cid)
        if c is None:
            raise ReviewError(f"cluster {cid} not found")
        _check_version(c, ver)
        clusters.append(c)
    if target_person_id is not None:
        person = session.get(Person, target_person_id)
        if person is None:
            raise ReviewError("person not found")
    else:
        person = Person(name=target_name or "Merged"); session.add(person); session.flush()
    faces = list(session.scalars(select(Face).where(Face.cluster_id.in_(cluster_ids))))
    snap = {"kind": "merge", "cluster_ids": cluster_ids, "faces": _snapshot_faces(faces),
            "created_person_id": (person.id if target_person_id is None else None)}
    for f in faces:
        f.person_id = person.id
        f.locked = True
    for c in clusters:
        c.status = "named"
        c.version += 1
    token = _log(session, "merge", snap)
    session.flush()
    return {"undo_token": token, "person_id": person.id}
```

- [ ] **Step 4: Run to verify pass** — PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/review.py backend/tests/test_faces_review_merge.py
git commit -m "feat(faces): merge_clusters review op (union under one person, lock, undo)"
```

---

## Task 4: Review ops — `eject_faces` (split + cannot-link), `mark_not_a_person`, `bulk_assign`

**Files:** Modify `backend/framewise/faces/review.py`; Create `backend/tests/test_faces_review_eject.py`, `backend/tests/test_faces_review_notperson_bulk.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_faces_review_eject.py`:
```python
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster, FaceConstraint
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.review import eject_faces


def test_eject_unassigns_and_adds_cannot_link(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        p = Person(name="P"); s.add(p); s.flush()
        c = FaceCluster(person_id=p.id, size=4, status="unreviewed", version=1); s.add(c); s.flush()
        ids = []
        for i in range(4):
            e = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
            f = Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9,
                     crop_sha=f"{i:064d}", embedding=pack_embedding(e), quality_flags=0,
                     aligned=True, person_id=p.id, cluster_id=c.id); s.add(f); s.flush(); ids.append(f.id)
        s.commit()
        res = eject_faces(s, c.id, c.version, [ids[0], ids[1]])
        s.commit()
        # ejected faces back to unassigned; kept faces stay
        assert s.get(Face, ids[0]).person_id is None and s.get(Face, ids[0]).cluster_id is None
        assert s.get(Face, ids[2]).person_id == p.id
        # cannot-link recorded between an ejected face and a kept face
        assert s.scalar(select(func.count()).select_from(FaceConstraint).where(FaceConstraint.type == "CANNOT")) >= 1
        assert "undo_token" in res
```

`backend/tests/test_faces_review_notperson_bulk.py`:
```python
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.review import mark_not_a_person, bulk_assign


def _cluster(s, v, fr, axis, n=3):
    p = Person(name=f"P{axis}"); s.add(p); s.flush()
    c = FaceCluster(person_id=p.id, size=n, status="unreviewed", version=1); s.add(c); s.flush()
    e = np.zeros(512, dtype=np.float32); e[axis]=1.0; e=l2_normalize(e)
    for i in range(n):
        s.add(Face(video_id=v, frame_id=fr, det_index=axis*100+i, bbox="[]", det_score=0.9,
                   crop_sha=f"{axis*100+i:064d}", embedding=pack_embedding(e), quality_flags=0,
                   aligned=True, person_id=p.id, cluster_id=c.id))
    s.flush(); return c


def _ctx(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        return eng, Session, v.id, fr.id


def test_not_a_person_marks_faces_ignored(tmp_path):
    eng, Session, vid, frid = _ctx(tmp_path)
    with Session() as s:
        c = _cluster(s, vid, frid, 0); s.commit()
        mark_not_a_person(s, c.id, c.version); s.commit()
        faces = list(s.scalars(select(Face).where(Face.cluster_id == c.id)))
        assert all(f.ignored and f.person_id is None for f in faces)
        assert s.get(FaceCluster, c.id).status == "ignored"


def test_bulk_assign_assigns_many_clusters_to_one_person(tmp_path):
    eng, Session, vid, frid = _ctx(tmp_path)
    with Session() as s:
        c1 = _cluster(s, vid, frid, 0); c2 = _cluster(s, vid, frid, 1)
        person = Person(name="Target"); s.add(person); s.flush()
        s.commit()
        bulk_assign(s, [c1.id, c2.id], [c1.version, c2.version], person.id); s.commit()
        assert s.scalar(select(func.count()).select_from(Face).where(Face.person_id == person.id)) == 6
```

- [ ] **Step 2: Run to verify they fail** — FAIL.

- [ ] **Step 3: Implement** — append to `backend/framewise/faces/review.py`:

```python
from framewise.db.models import FaceConstraint


def eject_faces(session: Session, cluster_id: int, version: int,
                face_ids: list[int]) -> dict:
    """Pull `face_ids` out of a cluster: set them unassigned (person_id/cluster_id
    NULL) and add CANNOT-link constraints between each ejected face and a kept
    representative so a future recluster won't re-merge them. Bumps version."""
    c = session.get(FaceCluster, cluster_id)
    if c is None:
        raise ReviewError("cluster not found")
    _check_version(c, version)
    all_faces = list(session.scalars(select(Face).where(Face.cluster_id == cluster_id)))
    eject_set = set(face_ids)
    ejected = [f for f in all_faces if f.id in eject_set]
    kept = [f for f in all_faces if f.id not in eject_set]
    if not ejected:
        raise ReviewError("no matching faces to eject")
    snap = {"kind": "eject", "cluster_id": cluster_id, "faces": _snapshot_faces(ejected),
            "constraints": []}
    rep = kept[0].id if kept else None
    for f in ejected:
        f.person_id = None
        f.cluster_id = None
        if rep is not None:
            session.add(FaceConstraint(face_a=f.id, face_b=rep, type="CANNOT"))
            snap["constraints"].append([f.id, rep])
    c.version += 1
    token = _log(session, "eject", snap)
    session.flush()
    return {"undo_token": token, "ejected": len(ejected)}


def mark_not_a_person(session: Session, cluster_id: int, version: int) -> dict:
    """Flag the cluster's faces as `ignored` (excluded from clustering/review/
    filter) and unassign them; mark the cluster 'ignored'. Undo-logged."""
    c = session.get(FaceCluster, cluster_id)
    if c is None:
        raise ReviewError("cluster not found")
    _check_version(c, version)
    faces = list(session.scalars(select(Face).where(Face.cluster_id == cluster_id)))
    snap = {"kind": "not_a_person", "cluster_id": cluster_id, "faces": _snapshot_faces(faces)}
    for f in faces:
        f.ignored = True
        f.person_id = None
        f.cluster_id = None
    c.status = "ignored"
    c.version += 1
    token = _log(session, "not_a_person", snap)
    session.flush()
    return {"undo_token": token}


def bulk_assign(session: Session, cluster_ids: list[int], versions: list[int],
                person_id: int) -> dict:
    """Assign every face of the given clusters to an existing person + lock.
    Undo-logged. (The long-tail-of-tiny-clusters fast path for the UI.)"""
    person = session.get(Person, person_id)
    if person is None:
        raise ReviewError("person not found")
    for cid, ver in zip(cluster_ids, versions):
        c = session.get(FaceCluster, cid)
        if c is None:
            raise ReviewError(f"cluster {cid} not found")
        _check_version(c, ver)
    faces = list(session.scalars(select(Face).where(Face.cluster_id.in_(cluster_ids))))
    snap = {"kind": "bulk_assign", "cluster_ids": cluster_ids, "faces": _snapshot_faces(faces)}
    for f in faces:
        f.person_id = person_id
        f.locked = True
    for cid, ver in zip(cluster_ids, versions):
        c = session.get(FaceCluster, cid); c.status = "named"; c.version += 1
    token = _log(session, "bulk_assign", snap)
    session.flush()
    return {"undo_token": token}
```

- [ ] **Step 4: Run to verify pass** — PASS both.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/review.py backend/tests/test_faces_review_eject.py backend/tests/test_faces_review_notperson_bulk.py
git commit -m "feat(faces): eject (split + cannot-link), not_a_person, bulk_assign review ops"
```

---

## Task 5: Cannot-link-aware recluster + skip ignored

**Files:** Modify `backend/framewise/faces/cluster.py`; Create `backend/tests/test_faces_recluster_constraints.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_recluster_constraints.py`

```python
import numpy as np
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, FaceConstraint
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.cluster import recluster


def _seed_close_pair(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
    # 6 near-identical faces that HDBSCAN would group as ONE
    base = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
    ids = []
    for i in range(6):
        jit = l2_normalize(base + 0.005*np.random.RandomState(i).randn(512).astype(np.float32))
        f = Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9,
                 crop_sha=f"{i:064d}", embedding=pack_embedding(jit), quality_flags=0, aligned=True)
        s.add(f); s.flush(); ids.append(f.id)
    return ids


def test_recluster_respects_cannot_link(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        ids = _seed_close_pair(s)
        # user says faces[0] and faces[3] are NOT the same person
        s.add(FaceConstraint(face_a=ids[0], face_b=ids[3], type="CANNOT")); s.commit()
        recluster(s, min_cluster_size=2); s.commit()
        f0 = s.get(Face, ids[0]); f3 = s.get(Face, ids[3])
        # both clustered, but NOT into the same person (cannot-link honored)
        assert f0.person_id is not None and f3.person_id is not None
        assert f0.person_id != f3.person_id


def test_recluster_skips_ignored_faces(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        ids = _seed_close_pair(s)
        for fid in ids[:2]:
            s.get(Face, fid).ignored = True
        s.commit()
        recluster(s, min_cluster_size=2); s.commit()
        # ignored faces never get a person
        assert s.get(Face, ids[0]).person_id is None
        assert s.scalar(select(func.count()).select_from(Face).where(Face.ignored == True, Face.person_id.is_not(None))) == 0  # noqa: E712
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Modify `recluster` in `backend/framewise/faces/cluster.py`** — (a) add `Face.ignored == False` to the `load_face_matrix` filter; (b) after HDBSCAN labels, enforce cannot-link by splitting any cluster that contains a cannot-link pair. Add near the top imports `from framewise.db.models import FaceConstraint`. Replace the label-handling so that, before creating persons, cannot-link violations are resolved:

```python
    ids, mat = load_face_matrix(session, Face.person_id.is_(None),
                                Face.quality_flags == 0, Face.ignored == False)  # noqa: E712
    if len(ids) < min_cluster_size:
        return {"clustered": 0, "noise": len(ids)}
    labels = HDBSCAN(min_cluster_size=min_cluster_size, min_samples=min_samples,
                     metric="euclidean", copy=True, allow_single_cluster=True).fit_predict(mat)
    labels = list(int(x) for x in labels)
    # --- enforce cannot-link: if two faces in the same cluster are cannot-linked,
    # move one to a fresh negative label so they land in different persons ---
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
            labels[ib] = next_label          # split b out into its own cluster
            next_label += 1
    clustered = 0
    for label in sorted(set(labels) - {-1}):
        members = [ids[k] for k, lb in enumerate(labels) if lb == label]
        rows = mat[[k for k, lb in enumerate(labels) if lb == label]]
        ...
```
(keep the existing person/cluster-creation body for each label, unchanged; only the label computation + filter changed). Note: a split-out singleton may be below `min_cluster_size` but we still create a person for it (the user explicitly separated it). That's acceptable — cannot-link is an explicit signal.

- [ ] **Step 4: Run to verify pass** — `pytest tests/test_faces_recluster_constraints.py -v` then `pytest -q` (the Plan-2b recluster tests must still pass — no cannot-link constraints there, so behavior is unchanged).

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/cluster.py backend/tests/test_faces_recluster_constraints.py
git commit -m "feat(faces): recluster honors cannot-link + skips ignored faces"
```

---

## Task 6: Server-backed undo (`faces/review.py` — `undo`)

**Files:** Modify `backend/framewise/faces/review.py`; Create `backend/tests/test_faces_undo.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_faces_undo.py`

```python
import numpy as np
from sqlalchemy import select
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.review import name_cluster, undo, ReviewError


def test_undo_restores_prior_face_state(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        prov = Person(name="Person 1"); s.add(prov); s.flush()
        c = FaceCluster(person_id=prov.id, size=2, status="unreviewed", version=1); s.add(c); s.flush()
        e = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
        for i in range(2):
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9,
                       crop_sha=f"{i:064d}", embedding=pack_embedding(e), quality_flags=0,
                       aligned=True, person_id=prov.id, cluster_id=c.id))
        s.commit()
        res = name_cluster(s, c.id, c.version, name="Mom"); s.commit()
        mom = s.scalar(select(Person).where(Person.name == "Mom"))
        assert all(f.person_id == mom.id and f.locked for f in s.scalars(select(Face)))
        undo(s, res["undo_token"]); s.commit()
        # faces restored to their pre-name state (back to the provisional person, unlocked)
        assert all(f.person_id == prov.id and not f.locked for f in s.scalars(select(Face)))


def test_undo_unknown_token_errors(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        import pytest
        with pytest.raises(ReviewError):
            undo(s, "deadbeefdeadbeef")
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — append to `backend/framewise/faces/review.py`:

```python
def undo(session: Session, token: str) -> dict:
    """Reverse a logged review action by restoring the snapshotted face state and
    removing any constraints the action created. Idempotent-guarded by `undone`."""
    log = session.scalar(
        select(ActionLog).where(ActionLog.snapshot.like(f'%"token": "{token}"%'),
                                ActionLog.undone == False))  # noqa: E712
    if log is None:
        raise ReviewError("unknown or already-undone token")
    snap = json.loads(log.snapshot)
    for fs in snap.get("faces", []):
        f = session.get(Face, fs["id"])
        if f is not None:
            f.person_id = fs["person_id"]
            f.cluster_id = fs["cluster_id"]
            f.locked = fs["locked"]
            f.ignored = fs["ignored"]
    # remove cannot-link constraints this action created (eject)
    for a, b in snap.get("constraints", []):
        for con in session.scalars(
            select(FaceConstraint).where(FaceConstraint.face_a == a,
                                         FaceConstraint.face_b == b,
                                         FaceConstraint.type == "CANNOT")):
            session.delete(con)
    log.undone = True
    session.flush()
    return {"undone": snap.get("kind")}
```
Note: this restores face state; provisional persons created by an action are left orphaned (harmless — they have no faces and are filtered from the people list by Task 8's "has faces" predicate). Document that.

- [ ] **Step 4: Run to verify pass** — PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/review.py backend/tests/test_faces_undo.py
git commit -m "feat(faces): server-backed undo (restore snapshot, drop created constraints)"
```

---

## Task 7: Review API (`api/routers/faces.py`)

**Files:** Create `backend/framewise/api/routers/faces.py`; Modify `backend/framewise/api/app.py`; Create `backend/tests/test_api_clusters.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_api_clusters.py`

```python
import numpy as np
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person, FaceCluster
from framewise.contracts.embeddings import pack_embedding, l2_normalize


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed_cluster(eng):
    from framewise.db.session import make_session_factory
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        p = Person(name="Person 1"); s.add(p); s.flush()
        c = FaceCluster(person_id=p.id, size=3, status="unreviewed", version=1); s.add(c); s.flush()
        e = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
        for i in range(3):
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9,
                       crop_sha=f"{i:064d}", embedding=pack_embedding(e), quality_flags=0,
                       aligned=True, person_id=p.id, cluster_id=c.id))
        s.commit()
        return c.id, c.version


def test_review_list_and_name_and_undo(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        cid, ver = _seed_cluster(eng)
        lst = client.get("/api/clusters/review").json()["data"]["items"]
        assert any(c["cluster_id"] == cid for c in lst)
        r = client.post(f"/api/clusters/{cid}/name", json={"version": ver, "name": "Mom"},
                        headers={"origin": "http://localhost"})
        assert r.status_code == 200
        tok = r.json()["data"]["undo_token"]
        # stale version -> 409
        r2 = client.post(f"/api/clusters/{cid}/name", json={"version": ver, "name": "X"},
                         headers={"origin": "http://localhost"})
        assert r2.status_code == 409 and r2.json()["error"]["code"] == "cluster_superseded"
        u = client.post("/api/actions/undo", json={"undo_token": tok},
                        headers={"origin": "http://localhost"})
        assert u.status_code == 200
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/api/routers/faces.py` (wraps `faces.review` ops; `ReviewError` containing `cluster_superseded` → 409, other ReviewError → 400; review list ordered by size×confidence; cursor pagination via Plan-0 helpers):

```python
from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse
from sqlalchemy import select

from framewise.api.deps import get_engine
from framewise.contracts.envelope import error, ok, encode_cursor, decode_cursor
from framewise.db.models import FaceCluster, Face
from framewise.db.session import make_session_factory
from framewise.faces import review as rv

router = APIRouter()
PAGE = 50


def _err(exc: rv.ReviewError):
    msg = str(exc)
    if "cluster_superseded" in msg:
        return JSONResponse(error("cluster_superseded", msg), status_code=409)
    if "not found" in msg:
        return JSONResponse(error("not_found", msg), status_code=404)
    return JSONResponse(error("review_error", msg), status_code=400)


@router.get("/clusters/review")
def review_list(cursor: str | None = None):
    off = decode_cursor(cursor) or 0
    with make_session_factory(get_engine())() as s:
        rows = s.scalars(
            select(FaceCluster).where(FaceCluster.status == "unreviewed")
            .order_by(FaceCluster.size.desc(), FaceCluster.id).offset(off).limit(PAGE + 1)
        ).all()
        items = [{"cluster_id": c.id, "version": c.version, "size": c.size,
                  "status": c.status} for c in rows[:PAGE]]
        nxt = encode_cursor(off + PAGE) if len(rows) > PAGE else None
    return ok({"items": items, "next_cursor": nxt})


def _run(fn, *a, **k):
    with make_session_factory(get_engine())() as s:
        try:
            res = fn(s, *a, **k); s.commit(); return ok(res)
        except rv.ReviewError as exc:
            return _err(exc)


@router.post("/clusters/{cid}/name")
def name(cid: int, version: int = Body(...), name: str | None = Body(None),
         person_id: int | None = Body(None)):
    return _run(rv.name_cluster, cid, version, name=name, person_id=person_id)


@router.post("/clusters/merge")
def merge(cluster_ids: list[int] = Body(...), versions: list[int] = Body(...),
          target_name: str | None = Body(None), target_person_id: int | None = Body(None)):
    return _run(rv.merge_clusters, cluster_ids, versions,
                target_name=target_name, target_person_id=target_person_id)


@router.post("/clusters/{cid}/eject")
def eject(cid: int, version: int = Body(...), face_ids: list[int] = Body(...)):
    return _run(rv.eject_faces, cid, version, face_ids)


@router.post("/clusters/{cid}/not-a-person")
def not_a_person(cid: int, version: int = Body(...)):
    return _run(rv.mark_not_a_person, cid, version)


@router.post("/clusters/bulk-assign")
def bulk_assign(cluster_ids: list[int] = Body(...), versions: list[int] = Body(...),
                person_id: int = Body(...)):
    return _run(rv.bulk_assign, cluster_ids, versions, person_id)


@router.post("/actions/undo")
def undo(undo_token: str = Body(..., embed=True)):
    return _run(rv.undo, undo_token)
```

- [ ] **Step 4: Include router** — in `backend/framewise/api/app.py`, after the sources router include:

```python
    from framewise.api.routers import faces as faces_router
    app.include_router(faces_router.router, prefix="/api")
```

- [ ] **Step 5: Run + regen contract** — `pytest tests/test_api_clusters.py -v` then `pytest -q`; `python scripts/export_openapi.py`; `cd ../frontend && npx openapi-typescript ../openapi.json -o src/lib/api/types.ts && npx tsc --noEmit`.

- [ ] **Step 6: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add backend/framewise/api/routers/faces.py backend/framewise/api/app.py backend/tests/test_api_clusters.py openapi.json frontend/src/lib/api/types.ts
git commit -m "feat(api): /api/clusters review (list, name, merge, eject, not-a-person, bulk-assign, undo)"
```

---

## Task 8: People + people-filter API (`api/routers/people.py`, `videos.py`)

**Files:** Create `backend/framewise/api/routers/people.py`, `backend/framewise/api/routers/videos.py`; Modify `backend/framewise/api/app.py`; Create `backend/tests/test_api_people_filter.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_api_people_filter.py`

```python
import numpy as np
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.db.session import make_session_factory
from framewise.contracts.embeddings import pack_embedding, l2_normalize


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed(eng):
    e = l2_normalize(np.array([1.0]+[0.0]*511, dtype=np.float32))
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        rahul = Person(name="Rahul"); mom = Person(name="Mom"); s.add_all([rahul, mom]); s.flush()
        def vid(name):
            v = Video(source_id=src.id, abs_path=f"/{name}", content_hash=name, filename=name,
                      status="ready"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
            return v, fr
        def face(v, fr, p, i):
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9,
                       crop_sha=f"{v.id}{i:063d}", embedding=pack_embedding(e), quality_flags=0,
                       aligned=True, person_id=p.id))
        v1, f1 = vid("both.mp4"); face(v1, f1, rahul, 0); face(v1, f1, mom, 1)   # both
        v2, f2 = vid("rahul.mp4"); face(v2, f2, rahul, 0)                          # rahul only
        s.commit()
        return rahul.id, mom.id, v1.id, v2.id


def test_people_and_filter_together(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        rid, mid, v_both, v_rahul = _seed(eng)
        people = client.get("/api/people").json()["data"]["items"]
        assert {p["name"] for p in people} >= {"Rahul", "Mom"}
        # AND: only the video with BOTH
        a = client.get(f"/api/videos?people={rid},{mid}&match=AND").json()["data"]["items"]
        assert [x["id"] for x in a] == [v_both]
        # OR: both videos
        o = client.get(f"/api/videos?people={rid},{mid}&match=OR").json()["data"]["items"]
        assert {x["id"] for x in o} == {v_both, v_rahul}
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — `backend/framewise/api/routers/people.py`:

```python
from fastapi import APIRouter
from sqlalchemy import select, func

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok
from framewise.db.models import Person, Face
from framewise.db.session import make_session_factory

router = APIRouter()


@router.get("/people")
def list_people():
    with make_session_factory(get_engine())() as s:
        # only people who actually have (non-ignored) faces
        rows = s.execute(
            select(Person.id, Person.name, Person.cover_face_id, func.count(Face.id))
            .join(Face, Face.person_id == Person.id)
            .where(Face.ignored == False)  # noqa: E712
            .group_by(Person.id).order_by(func.count(Face.id).desc())
        ).all()
        items = [{"id": pid, "name": name, "cover_face_id": cover, "face_count": n}
                 for pid, name, cover, n in rows]
    return ok({"items": items})
```

`backend/framewise/api/routers/videos.py`:
```python
from fastapi import APIRouter, Query
from sqlalchemy import select, func, distinct

from framewise.api.deps import get_engine
from framewise.contracts.envelope import ok, encode_cursor, decode_cursor
from framewise.contracts.enums import CardStatus, VideoStatus
from framewise.contracts.playable import is_browser_playable
from framewise.db.models import Video, Face
from framewise.db.session import make_session_factory

router = APIRouter()
PAGE = 60


@router.get("/videos")
def list_videos(people: str | None = None, match: str = "AND",
                cursor: str | None = None):
    off = decode_cursor(cursor) or 0
    with make_session_factory(get_engine())() as s:
        stmt = select(Video).where(Video.deleted == False)  # noqa: E712
        if people:
            pids = [int(x) for x in people.split(",") if x.strip()]
            sub = (select(Face.video_id)
                   .where(Face.person_id.in_(pids), Face.ignored == False)  # noqa: E712
                   .group_by(Face.video_id))
            if match.upper() == "AND":
                sub = sub.having(func.count(distinct(Face.person_id)) == len(pids))
            stmt = stmt.where(Video.id.in_(sub))
        rows = s.scalars(stmt.order_by(Video.id).offset(off).limit(PAGE + 1)).all()
        items = []
        for v in rows[:PAGE]:
            playable = bool(v.playable)
            status = (CardStatus.PREVIEW_ONLY.value if (v.status == VideoStatus.READY.value and not playable)
                      else CardStatus.from_video(VideoStatus(v.status)).value)
            items.append({"id": v.id, "filename": v.filename, "thumb_sha": v.thumbnail_sha,
                          "status": status, "playable": playable, "duration": v.duration})
        nxt = encode_cursor(off + PAGE) if len(rows) > PAGE else None
    return ok({"items": items, "next_cursor": nxt})
```

- [ ] **Step 4: Include routers** — in `backend/framewise/api/app.py`, after the faces router:

```python
    from framewise.api.routers import people as people_router
    from framewise.api.routers import videos as videos_router
    app.include_router(people_router.router, prefix="/api")
    app.include_router(videos_router.router, prefix="/api")
```

- [ ] **Step 5: Run + regen contract** — `pytest tests/test_api_people_filter.py -v` then `pytest -q`; regen `openapi.json` + `types.ts`; `npx tsc --noEmit`.

- [ ] **Step 6: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add backend/framewise/api/routers/people.py backend/framewise/api/routers/videos.py backend/framewise/api/app.py backend/tests/test_api_people_filter.py openapi.json frontend/src/lib/api/types.ts
git commit -m "feat(api): /api/people + /api/videos people filter (AND/OR together)"
```

---

## Task 9: Update handoff doc

**Files:** Modify `docs/superpowers/plans/phase-0-handoff.md`

- [ ] **Step 1:** Record Plan 2c delivered (review ops name/merge/eject/not-a-person/bulk-assign with undo log + cluster versioning; cannot-link-aware recluster + ignored-skip; `/api/clusters` review API with 409 stale-version; `/api/people` + `/api/videos` AND/OR people filter). Note remaining faces work for later: api-side centroid cache + "find similar faces/videos" (Plan 3 discovery); per-library threshold self-tuning from undo/merge/split history; the per-video-precise CLUSTERING→READY (still from Plan 2b); DBWriter bulk path. Note the people filter is the foundation for the Library people filter UI (Plan 5).

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/plans/phase-0-handoff.md
git commit -m "docs: mark Plan 2c (review + people filter) delivered in handoff"
```

---

## Self-Review

**Spec coverage (spec §7 review reconciliation + §11/§12 review/filter):**
- name / merge / eject(split) / not-a-person / bulk-assign review ops → Tasks 2,3,4 ✓
- Locked faces (person_id authoritative + locked) → Tasks 2,3,4 ✓
- cannot-link constraints (from eject) + cannot-link-aware recluster → Tasks 4,5 ✓
- ignored faces excluded from clustering/review/filter → Tasks 4,5,8 ✓
- server-backed undo with undo_token → Task 6 ✓
- review list (size×… ordering) + 409 stale-version + action endpoints → Task 7 ✓
- people list + AND/OR people filter ("together") → Task 8 ✓
- cluster versioning to detect re-cluster-under-user → Tasks 2-4,7 ✓

**Deliberate simplifications vs spec (documented):** merge LOCKS faces instead of building must-link super-points (recluster skips locked faces, so super-points are unnecessary) — simpler and equivalent for the user's intent. The "find similar faces" centroid cache + self-tuning calibration are deferred (Plan 3 / later). "Confidence" ordering uses `size` desc (a proxy; a confidence score can refine later).

**Placeholder scan:** all code concrete. Migration default handling for `faces.ignored` is called out explicitly. The undo `LIKE '%"token": "..."%'` lookup is a pragmatic token index (tokens are random hex; acceptable at this scale — a dedicated `token` column is a later optimization).

**Type consistency:** `name_cluster(s,cluster_id,version,name=,person_id=)`, `merge_clusters(s,cluster_ids,versions,target_name=,target_person_id=)`, `eject_faces(s,cluster_id,version,face_ids)`, `mark_not_a_person(s,cluster_id,version)`, `bulk_assign(s,cluster_ids,versions,person_id)`, `undo(s,token)`, all returning `{"undo_token":...}`-shaped dicts; `ReviewError` with `cluster_superseded`/`not found` substrings mapped to 409/404 in the API; `FaceCluster`(version,status,size,person_id) / `Face`(person_id,cluster_id,locked,ignored) / `ActionLog`(kind,snapshot,undone) / `FaceConstraint`(face_a,face_b,type) columns consistent across tasks and matching the Plan-0 schema + Task-1 migration. Reuses Plan-0 envelope/cursor + Plan-2b `recluster`.
