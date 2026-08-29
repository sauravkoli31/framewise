# Review Name Suggestions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Surface ranked "likely this person" suggestions on unreviewed face clusters in the Review queue, computed from the user's previously-confirmed people, so new groups can be tagged with one click.

**Architecture:** Compute-on-read (no schema change). The `/clusters/review` endpoint compares each unreviewed cluster's stored `centroid` against `person_representatives()` of *confirmed* people and returns a ranked `suggestions` array per item. A pure ranking function lives in `faces/core.py`; the session-touching orchestration lives in a new `faces/suggest.py`. The frontend shows ranked chips in the expanded review view (accepting reuses the existing `name_cluster` path) and a top-1 hint chip on the grid.

**Tech Stack:** Python / FastAPI / SQLAlchemy / NumPy (backend, `pytest`); React / TypeScript / TanStack Query / msw (frontend, `vitest`).

**Spec:** `docs/superpowers/specs/2026-06-13-review-name-suggestions-design.md`

**Out of scope (deferred, tracked in spec):** quick-accept directly from the grid tile; benchmark-harness tuning of `SUGGEST_COS`/`SUGGEST_LIKELY_COS`.

**Test commands:**
- Backend (single file): `cd backend && . .venv/bin/activate && pytest tests/<file>.py -q`
- Frontend (single file): `cd frontend && npx vitest run src/<path>.test.tsx`

---

### Task 1: Config knobs

**Files:**
- Modify: `backend/framewise/faces/cluster_config.py`
- Test: `backend/tests/test_cluster_config.py`

- [ ] **Step 1: Write the failing test**

Add to `backend/tests/test_cluster_config.py`:

```python
def test_suggest_thresholds_respect_invariant():
    from framewise.faces import cluster_config as cfg
    # suggestion floor <= "likely" cutoff <= auto-assign line
    assert cfg.SUGGEST_COS <= cfg.SUGGEST_LIKELY_COS <= cfg.ASSIGN_COS
    assert cfg.SUGGEST_TOP_K >= 1
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_cluster_config.py::test_suggest_thresholds_respect_invariant -q`
Expected: FAIL with `AttributeError: module 'framewise.faces.cluster_config' has no attribute 'SUGGEST_COS'`

- [ ] **Step 3: Add the config constants**

In `backend/framewise/faces/cluster_config.py`, after the `MERGE_COS` line, add:

```python
# Review suggestions: rank CONFIRMED people whose representative is at least this
# similar to an unreviewed cluster's centroid. Strictly below ASSIGN_COS (those
# faces are already auto-assigned by assign_online and never reach review).
# Defaults pending the per-library diagnostic; validate via benchmarks/.
SUGGEST_COS = 0.32          # floor: surface a confirmed-person match >= this
SUGGEST_LIKELY_COS = 0.38   # score >= this -> "likely", else "possible"
SUGGEST_TOP_K = 3           # max ranked suggestions per cluster
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_cluster_config.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/cluster_config.py backend/tests/test_cluster_config.py
git commit -m "feat(faces): add SUGGEST_* config knobs for review suggestions"
```

---

### Task 2: Pure ranking function `rank_person_matches`

**Files:**
- Modify: `backend/framewise/faces/core.py`
- Test: `backend/tests/test_faces_core.py`

The function stays pure (NumPy only) so the existing `test_core_module_stays_pure` guard keeps passing — do NOT import `cluster_config`, `sqlalchemy`, or `framewise.db` here.

- [ ] **Step 1: Write the failing tests**

Add to `backend/tests/test_faces_core.py` (it already imports `numpy as np` and `pytest`; if not, add `import pytest`). Import the new symbol at the top with the others, then:

```python
from framewise.faces.core import rank_person_matches


def test_rank_person_matches_orders_by_score_desc_and_floors():
    centroid = np.array([1.0, 0.0], dtype=np.float32)
    rep_mat = np.array([[1.0, 0.0],            # person 0: cosine 1.0
                        [0.5, 0.8660254]],     # person 1: cosine 0.5
                       dtype=np.float32)
    owner = np.array([0, 1])
    out = rank_person_matches(centroid, rep_mat, owner, n_persons=2, top_k=3, floor=0.4)
    assert [i for i, _ in out] == [0, 1]
    assert out[0][1] == pytest.approx(1.0)
    # floor above person 1's score drops it
    out2 = rank_person_matches(centroid, rep_mat, owner, n_persons=2, top_k=3, floor=0.6)
    assert [i for i, _ in out2] == [0]


def test_rank_person_matches_takes_max_over_a_persons_reps():
    centroid = np.array([1.0, 0.0], dtype=np.float32)
    rep_mat = np.array([[0.0, 1.0], [1.0, 0.0]], dtype=np.float32)  # both reps -> person 0
    owner = np.array([0, 0])
    out = rank_person_matches(centroid, rep_mat, owner, n_persons=1, top_k=3, floor=0.0)
    assert out[0][0] == 0 and out[0][1] == pytest.approx(1.0)


def test_rank_person_matches_caps_top_k_and_handles_empty():
    centroid = np.array([1.0, 0.0], dtype=np.float32)
    rep_mat = np.array([[1.0, 0.0], [0.9, 0.4358899]], dtype=np.float32)
    owner = np.array([0, 1])
    assert len(rank_person_matches(centroid, rep_mat, owner, 2, top_k=1, floor=0.0)) == 1
    empty = rank_person_matches(np.zeros(2, dtype=np.float32),
                                np.zeros((0, 2), dtype=np.float32),
                                np.array([], dtype=int), n_persons=0, top_k=3, floor=0.3)
    assert empty == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_core.py -k rank_person_matches -q`
Expected: FAIL with `ImportError: cannot import name 'rank_person_matches'`

- [ ] **Step 3: Implement the function**

Append to `backend/framewise/faces/core.py`:

```python
def rank_person_matches(centroid: np.ndarray, rep_mat: np.ndarray, owner: np.ndarray,
                        n_persons: int, top_k: int, floor: float) -> list[tuple[int, float]]:
    """Rank persons by how well a cluster centroid matches their representatives.

    centroid: unit (DIM). rep_mat: (sum_k, DIM) L2-normalized person reps stacked.
    owner: (sum_k,) maps each rep row to a person index in [0, n_persons). Returns
    up to top_k (person_index, score) pairs where score = max-over-that-person's-
    reps cosine and score >= floor, sorted by score desc (ties broken by lower
    person index). All rows are unit vectors, so cosine == dot."""
    if rep_mat.size == 0 or n_persons == 0:
        return []
    sims = rep_mat @ centroid                      # (sum_k,)
    scored: list[tuple[int, float]] = []
    for i in range(n_persons):
        member = sims[owner == i]
        if member.size:
            s = float(member.max())
            if s >= floor:
                scored.append((i, s))
    scored.sort(key=lambda t: (-t[1], t[0]))
    return scored[:top_k]
```

- [ ] **Step 4: Run tests to verify they pass (including the purity guard)**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_core.py -q`
Expected: PASS (all, including `test_core_module_stays_pure`)

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/core.py backend/tests/test_faces_core.py
git commit -m "feat(faces): pure rank_person_matches for centroid-vs-rep ranking"
```

---

### Task 3: Restrict `person_representatives` to specific persons

**Files:**
- Modify: `backend/framewise/faces/medoids.py:26-40`
- Test: `backend/tests/test_faces_medoids.py`

Suggestions must only consider confirmed people. Restricting the query (rather than filtering after) avoids running KMeans over provisional persons. Backward-compatible: default `None` = all persons (current behavior).

- [ ] **Step 1: Write the failing test**

Add to `backend/tests/test_faces_medoids.py` (reuses the existing `_face` helper and imports in that file; add `from framewise.faces.medoids import person_representatives` near the top import if not present):

```python
def test_person_representatives_can_restrict_to_person_ids(tmp_path):
    from framewise.db.session import make_engine, make_session_factory
    from framewise.db.models import Base, Source, Video, DetectionFrame, Person
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    with Session() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
        pa = Person(name="A"); pb = Person(name="B"); s.add_all([pa, pb]); s.flush()
        base = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
        for i in range(3):
            _face(s, v.id, fr.id, i, base, person_id=pa.id)
        for i in range(3, 6):
            _face(s, v.id, fr.id, i, base, person_id=pb.id)
        s.commit()
        only_a = person_representatives(s, person_ids={pa.id})
        assert set(only_a.keys()) == {pa.id}
        both = person_representatives(s)
        assert set(both.keys()) == {pa.id, pb.id}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_medoids.py::test_person_representatives_can_restrict_to_person_ids -q`
Expected: FAIL with `TypeError: person_representatives() got an unexpected keyword argument 'person_ids'`

- [ ] **Step 3: Add the `person_ids` parameter**

Replace the body of `person_representatives` in `backend/framewise/faces/medoids.py` with:

```python
def person_representatives(session: Session, k: int = cfg.REP_K,
                          min_support: int = cfg.REP_MIN_SUPPORT,
                          person_ids: set[int] | None = None) -> dict[int, np.ndarray]:
    """Up to `k` diverse unit representatives per person (KMeans-medoid over
    QUALITY-PASSING faces). Captures multi-modal appearance (glasses/lighting)
    without selecting outlier crops. Returns {person_id: (<=k, DIM) float32}.
    When `person_ids` is given, only those persons are considered (the rest are
    never loaded)."""
    q = (select(Face.person_id, Face.embedding)
         .where(Face.person_id.is_not(None), Face.embedding.is_not(None),
                Face.quality_flags == 0))
    if person_ids is not None:
        q = q.where(Face.person_id.in_(person_ids))
    rows = session.execute(q.order_by(Face.id)).all()
    acc: dict[int, list[np.ndarray]] = {}
    for pid, blob in rows:
        acc.setdefault(pid, []).append(unpack_embedding(blob))
    return {pid: representatives(np.stack(vs).astype(np.float32), k, min_support)
            for pid, vs in acc.items()}
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_medoids.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/medoids.py backend/tests/test_faces_medoids.py
git commit -m "feat(faces): optional person_ids filter on person_representatives"
```

---

### Task 4: Orchestration module `faces/suggest.py`

**Files:**
- Create: `backend/framewise/faces/suggest.py`
- Test: `backend/tests/test_faces_suggest.py`

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_faces_suggest.py`:

```python
import json
import numpy as np
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import (Base, Source, Video, DetectionFrame, Face,
                                 FaceCluster, Person)
from framewise.contracts.embeddings import pack_embedding, l2_normalize
from framewise.faces.suggest import cluster_suggestions, _confidence


def _setup(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _face(s, v, fr, idx, emb, person_id=None, cluster_id=None, locked=False, flags=0):
    f = Face(video_id=v, frame_id=fr, det_index=idx, bbox="[]", det_score=0.9,
             crop_sha=f"{idx:064d}", embedding=pack_embedding(emb), quality_flags=flags,
             aligned=True, person_id=person_id, cluster_id=cluster_id, locked=locked)
    s.add(f); s.flush(); return f


def _scaffold(s):
    src = Source(label="s", root_path="/x"); s.add(src); s.flush()
    v = Video(source_id=src.id, abs_path="/x/a", content_hash="h", filename="a"); s.add(v); s.flush()
    fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="a"*64); s.add(fr); s.flush()
    return v, fr


def test_confidence_bands():
    assert _confidence(0.50) == "strong"
    assert _confidence(0.40) == "likely"
    assert _confidence(0.33) == "possible"


def test_suggests_confirmed_person_and_skips_provisional(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        momv = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
        otherv = l2_normalize(np.array([0.0, 1.0] + [0.0]*510, dtype=np.float32))
        # Confirmed person "Mom" (locked faces)
        mom = Person(name="Mom"); s.add(mom); s.flush()
        for i in range(3):
            _face(s, v.id, fr.id, i, momv, person_id=mom.id, locked=True)
        # Provisional person (NO locked faces) near `otherv` — must NOT be suggested
        prov = Person(name="Person 2"); s.add(prov); s.flush()
        for i in range(3, 6):
            _face(s, v.id, fr.id, i, otherv, person_id=prov.id, locked=False)
        # Unreviewed cluster whose centroid == momv
        c = FaceCluster(size=2, status="unreviewed", version=1,
                        centroid=pack_embedding(momv)); s.add(c); s.flush()
        s.commit()
        out = cluster_suggestions(s, [c.id])
        assert [g["person_id"] for g in out[c.id]] == [mom.id]
        assert out[c.id][0]["name"] == "Mom"
        assert out[c.id][0]["confidence"] == "strong"
        assert prov.id not in [g["person_id"] for g in out[c.id]]


def test_no_confirmed_people_yields_empty(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        momv = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
        c = FaceCluster(size=2, status="unreviewed", version=1,
                        centroid=pack_embedding(momv)); s.add(c); s.flush()
        s.commit()
        assert cluster_suggestions(s, [c.id]) == {c.id: []}


def test_missing_centroid_falls_back_to_faces(tmp_path):
    Session = _setup(tmp_path)
    with Session() as s:
        v, fr = _scaffold(s)
        momv = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
        mom = Person(name="Mom"); s.add(mom); s.flush()
        for i in range(3):
            _face(s, v.id, fr.id, i, momv, person_id=mom.id, locked=True)
        # cluster with NO centroid but member faces near momv
        c = FaceCluster(size=2, status="unreviewed", version=1, centroid=None); s.add(c); s.flush()
        for i in range(3, 5):
            _face(s, v.id, fr.id, i, momv, cluster_id=c.id)
        s.commit()
        out = cluster_suggestions(s, [c.id])
        assert out[c.id] and out[c.id][0]["person_id"] == mom.id
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_suggest.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'framewise.faces.suggest'`

- [ ] **Step 3: Implement the module**

Create `backend/framewise/faces/suggest.py`:

```python
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.contracts.embeddings import l2_normalize, unpack_embedding
from framewise.db.models import Face, FaceCluster, Person
from framewise.faces import cluster_config as cfg
from framewise.faces.core import rank_person_matches
from framewise.faces.identity import confirmed_person_ids_subq
from framewise.faces.medoids import person_representatives


def _confidence(score: float) -> str:
    """Map a cosine score to a display tier. Cosine 0.45 is the auto-assign line,
    so a raw percentage would read as misleadingly weak; we show a label instead."""
    if score >= cfg.ASSIGN_COS:
        return "strong"
    if score >= cfg.SUGGEST_LIKELY_COS:
        return "likely"
    return "possible"


def _cluster_centroid(session: Session, c: FaceCluster | None) -> np.ndarray | None:
    """The cluster's stored unit centroid, or a recomputed one from its quality-
    passing faces if the column is empty (legacy clusters). None if neither."""
    if c is None:
        return None
    if c.centroid:
        return unpack_embedding(c.centroid)
    rows = session.execute(
        select(Face.embedding).where(Face.cluster_id == c.id,
                                     Face.embedding.is_not(None),
                                     Face.quality_flags == 0)).all()
    if not rows:
        return None
    mat = np.stack([unpack_embedding(b) for (b,) in rows])
    return l2_normalize(mat.mean(axis=0))


def cluster_suggestions(session: Session, cluster_ids: list[int], *,
                        top_k: int = cfg.SUGGEST_TOP_K,
                        floor: float = cfg.SUGGEST_COS) -> dict[int, list[dict]]:
    """For each cluster id, up to `top_k` ranked suggestions of which CONFIRMED
    person it likely is. Returns {cluster_id: [{person_id, name, score,
    confidence}, ...]} sorted by score desc. Reps + names are computed once.
    Provisional (unconfirmed) persons are never suggested."""
    confirmed = set(session.scalars(confirmed_person_ids_subq()).all())
    if not confirmed:
        return {cid: [] for cid in cluster_ids}
    reps = person_representatives(session, person_ids=confirmed)
    if not reps:
        return {cid: [] for cid in cluster_ids}
    pids = list(reps.keys())
    blocks = [reps[p] for p in pids]
    rep_mat = np.concatenate(blocks, axis=0)
    owner = np.concatenate([np.full(len(b), i) for i, b in enumerate(blocks)])
    names = dict(session.execute(
        select(Person.id, Person.name).where(Person.id.in_(pids))).all())
    out: dict[int, list[dict]] = {}
    for cid in cluster_ids:
        centroid = _cluster_centroid(session, session.get(FaceCluster, cid))
        if centroid is None:
            out[cid] = []
            continue
        ranked = rank_person_matches(centroid, rep_mat, owner, len(pids), top_k, floor)
        out[cid] = [{"person_id": pids[i], "name": names.get(pids[i], ""),
                     "score": round(s, 4), "confidence": _confidence(s)}
                    for i, s in ranked]
    return out
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_faces_suggest.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/faces/suggest.py backend/tests/test_faces_suggest.py
git commit -m "feat(faces): cluster_suggestions ranks confirmed people for review"
```

---

### Task 5: Wire suggestions into the review list endpoint

**Files:**
- Modify: `backend/framewise/api/routers/faces.py:70-101` (`review_list`)
- Test: `backend/tests/test_api_review_suggestions.py`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_api_review_suggestions.py`:

```python
import numpy as np
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import (Base, Source, Video, DetectionFrame, Face,
                                 FaceCluster, Person)
from framewise.db.session import make_session_factory
from framewise.contracts.embeddings import pack_embedding, l2_normalize


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def test_review_list_includes_suggestions_for_confirmed_person(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            momv = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
            mom = Person(name="Mom"); s.add(mom); s.flush()
            for i in range(3):
                s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9,
                           crop_sha=f"{i:064d}", embedding=pack_embedding(momv), quality_flags=0,
                           aligned=True, person_id=mom.id, locked=True)); s.flush()
            c = FaceCluster(size=2, status="unreviewed", version=1,
                            centroid=pack_embedding(momv)); s.add(c); s.flush()
            for i in range(3, 5):
                s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9,
                           crop_sha=f"{i:064d}", embedding=pack_embedding(momv), quality_flags=0,
                           aligned=True, cluster_id=c.id)); s.flush()
            s.commit()
        item = client.get("/api/clusters/review").json()["data"]["items"][0]
        assert "suggestions" in item
        assert item["suggestions"][0]["name"] == "Mom"
        assert item["suggestions"][0]["confidence"] in {"strong", "likely", "possible"}
    finally:
        get_engine.cache_clear()


def test_review_list_suggestions_empty_when_no_confirmed_people(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            momv = l2_normalize(np.array([1.0] + [0.0]*511, dtype=np.float32))
            c = FaceCluster(size=2, status="unreviewed", version=1,
                            centroid=pack_embedding(momv)); s.add(c); s.flush()
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox="[]", det_score=0.9,
                       crop_sha="0"*64, embedding=pack_embedding(momv), quality_flags=0,
                       aligned=True, cluster_id=c.id)); s.flush()
            s.commit()
        item = client.get("/api/clusters/review").json()["data"]["items"][0]
        assert item["suggestions"] == []
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_api_review_suggestions.py -q`
Expected: FAIL with `KeyError: 'suggestions'`

- [ ] **Step 3: Wire the batch call into `review_list`**

In `backend/framewise/api/routers/faces.py`, add the import near the other `framewise.faces` import:

```python
from framewise.faces.suggest import cluster_suggestions
```

Then in `review_list`, replace the item-building loop so suggestions are computed once for the page and attached per item:

```python
        page = rows[:PAGE]
        sugg = cluster_suggestions(s, [c.id for c in page])
        items = []
        for c in page:
            vids = s.scalar(select(func.count(func.distinct(Face.video_id)))
                            .where(Face.cluster_id == c.id)) or 0
            items.append({"cluster_id": c.id, "version": c.version, "size": c.size,
                          "status": c.status, "hero_sha": c.hero_sha, "videos": vids,
                          "sample_crops": _sample_crops(s, c),
                          "suggestions": sugg.get(c.id, [])})
```

(The `nxt`/`total` lines below stay unchanged; note `nxt` still uses `len(rows) > PAGE`.)

- [ ] **Step 4: Run tests to verify they pass (and no regression on the existing review-list tests)**

Run: `cd backend && . .venv/bin/activate && pytest tests/test_api_review_suggestions.py tests/test_api_review_samples.py -q`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/api/routers/faces.py backend/tests/test_api_review_suggestions.py
git commit -m "feat(api): include ranked person suggestions in /clusters/review"
```

---

### Task 6: Frontend model type

**Files:**
- Modify: `frontend/src/lib/api/models.ts:62-69`

No test of its own (exercised by Tasks 7–8). The field is optional so the existing msw mocks that omit it keep type-checking.

- [ ] **Step 1: Add the `Suggestion` type and field**

In `frontend/src/lib/api/models.ts`, immediately before `export interface ClusterReviewItem {`, add:

```typescript
export interface Suggestion {
  person_id: number;
  name: string;
  score: number;
  confidence: "strong" | "likely" | "possible";
}
```

Then add the field inside `ClusterReviewItem` (after `videos: number;`):

```typescript
  /** Ranked confirmed-person matches for this unreviewed cluster (may be empty
   *  or absent on older payloads). */
  suggestions?: Suggestion[];
```

- [ ] **Step 2: Type-check**

Run: `cd frontend && npx tsc --noEmit`
Expected: PASS (no errors)

- [ ] **Step 3: Commit**

```bash
git add frontend/src/lib/api/models.ts
git commit -m "feat(web): add Suggestion type to ClusterReviewItem"
```

---

### Task 7: Suggestion chips in the expanded review view

**Files:**
- Modify: `frontend/src/app/Review.tsx`
- Test: `frontend/src/app/__tests__/Review.test.tsx`

Accepting a chip reuses the existing `namePick({ person_id })` path (same as "Same as last"), so it assigns + locks + propagates and is undoable with no new mutation code.

- [ ] **Step 1: Write the failing test**

Add to `frontend/src/app/__tests__/Review.test.tsx` (the file already imports `http`, `HttpResponse`, `server`, `screen`, `fireEvent`, `waitFor`, `within`, and defines `SHA` and `expandReview`):

```typescript
test("accepting a suggestion names the cluster with that person_id", async () => {
  let body: Record<string, unknown> | null = null;
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({ ok: true, data: {
        items: [{
          cluster_id: 1, version: 4, size: 5, status: "unreviewed",
          sample_crops: ["aa"], hero_sha: SHA, videos: 1,
          suggestions: [{ person_id: 9, name: "Mom", score: 0.41, confidence: "likely" }],
        }],
        next_cursor: null, total: 1,
      } })),
    http.get("/api/clusters/:cid/faces", () =>
      HttpResponse.json({ ok: true, data: {
        faces: [{ id: 100, crop_sha: "aa", det_score: 0.9 }], next_cursor: null,
      } })),
    http.post("/api/clusters/:cid/name", async ({ request }) => {
      body = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json({ ok: true, data: { undo_token: "t", person_id: 9, cluster_version: 5 } });
    }),
  );
  renderReview();
  await expandReview();
  const chip = await screen.findByTestId("suggestion-chip");
  expect(chip).toHaveTextContent("Mom");
  fireEvent.click(chip);
  await waitFor(() => expect(body).toMatchObject({ person_id: 9, version: 4 }));
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npx vitest run src/app/__tests__/Review.test.tsx -t "accepting a suggestion"`
Expected: FAIL — `Unable to find an element by: [data-testid="suggestion-chip"]`

- [ ] **Step 3: Render the chip row**

In `frontend/src/app/Review.tsx`, inside the expanded branch, add a suggestions row directly above the `NameCombobox` box (the `<div className="border border-border rounded-[10px] ...">`):

```tsx
          {(current.suggestions ?? []).length > 0 && (
            <div className="flex flex-wrap items-center gap-2" data-testid="suggestion-row">
              <span className="text-meta">Suggestions:</span>
              {(current.suggestions ?? []).map((sg) => (
                <button
                  key={sg.person_id}
                  type="button"
                  data-testid="suggestion-chip"
                  className={quickBtn}
                  disabled={busy}
                  onClick={() => namePick({ person_id: sg.person_id })}
                >
                  {sg.name} <span className="opacity-50">· {sg.confidence}</span>
                </button>
              ))}
            </div>
          )}
```

(`quickBtn`, `busy`, and `namePick` are already defined above in the component.)

- [ ] **Step 4: Run test to verify it passes**

Run: `cd frontend && npx vitest run src/app/__tests__/Review.test.tsx -t "accepting a suggestion"`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add frontend/src/app/Review.tsx frontend/src/app/__tests__/Review.test.tsx
git commit -m "feat(web): ranked suggestion chips in expanded review view"
```

---

### Task 8: Top-1 suggestion hint chip on the grid tile

**Files:**
- Modify: `frontend/src/components/ReviewGroupGrid.tsx`
- Test: `frontend/src/app/__tests__/Review.test.tsx`

- [ ] **Step 1: Write the failing test**

Add to `frontend/src/app/__tests__/Review.test.tsx`:

```typescript
test("grid tile shows a top-1 suggestion hint chip", async () => {
  server.use(http.get("/api/clusters/review", () =>
    HttpResponse.json({ ok: true, data: {
      items: [{
        cluster_id: 1, version: 1, size: 5, status: "unreviewed",
        sample_crops: ["aa"], hero_sha: SHA, videos: 1,
        suggestions: [
          { person_id: 9, name: "Mom", score: 0.41, confidence: "likely" },
          { person_id: 8, name: "Aunt", score: 0.33, confidence: "possible" },
        ],
      }],
      next_cursor: null, total: 1,
    } })));
  renderReview();
  const grid = await screen.findByTestId("review-grid");
  expect(within(grid).getByTestId("suggestion-hint")).toHaveTextContent("Likely Mom");
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd frontend && npx vitest run src/app/__tests__/Review.test.tsx -t "top-1 suggestion hint"`
Expected: FAIL — `Unable to find an element by: [data-testid="suggestion-hint"]`

- [ ] **Step 3: Render the hint chip**

In `frontend/src/components/ReviewGroupGrid.tsx`, add a label map above the `ReviewGroupGrid` function (below the imports):

```tsx
const HINT_LABEL: Record<"strong" | "likely" | "possible", string> = {
  strong: "Likely",
  likely: "Likely",
  possible: "Maybe",
};
```

Then in `ReviewGroupTile`, compute the top suggestion and render a chip in the top-left. Replace the `return (` body's opening so the `<button>` contains a hint overlay; specifically add this block immediately after the `{src ? (...) : (...)}` image block and before the bottom gradient `<div>`:

```tsx
      {item.suggestions && item.suggestions.length > 0 && (
        <Badge
          variant="secondary"
          data-testid="suggestion-hint"
          className="pointer-events-none absolute left-1 top-1 text-[13px]"
        >
          {HINT_LABEL[item.suggestions[0].confidence]} {item.suggestions[0].name}
        </Badge>
      )}
```

(`Badge` is already imported in this file.)

- [ ] **Step 4: Run tests to verify they pass (and the existing grid tests still pass)**

Run: `cd frontend && npx vitest run src/app/__tests__/Review.test.tsx`
Expected: PASS (all)

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/ReviewGroupGrid.tsx frontend/src/app/__tests__/Review.test.tsx
git commit -m "feat(web): top-1 suggestion hint chip on review grid tiles"
```

---

### Task 9: Full suite + final verification

**Files:** none (verification only)

- [ ] **Step 1: Backend suite**

Run: `cd backend && . .venv/bin/activate && pytest -q`
Expected: PASS (no regressions; new `test_faces_core.py`, `test_faces_medoids.py`, `test_faces_suggest.py`, `test_api_review_suggestions.py`, `test_cluster_config.py` cases included)

- [ ] **Step 2: Frontend suite + type-check**

Run: `cd frontend && npx vitest run && npx tsc --noEmit`
Expected: PASS

- [ ] **Step 3: Confirm no commits left uncommitted**

Run: `git status --short`
Expected: clean working tree

---

## Self-Review

**Spec coverage:**
- Pure `rank_person_matches` in `core.py` → Task 2. ✓
- `faces/suggest.py` `cluster_suggestions` (confirmed-only, names, scores, missing-centroid fallback, cold start) → Task 4. ✓
- Confirmed-only filter via `person_representatives` restriction + `identity` subquery → Tasks 3 & 4. ✓
- Config `SUGGEST_COS` / `SUGGEST_LIKELY_COS` / `SUGGEST_TOP_K` + invariant → Task 1. ✓
- Confidence labels (strong/likely/possible) → `_confidence` in Task 4. ✓
- API contract: `suggestions` array on each review item, batched once per page, cold-start empty → Task 5. ✓
- Frontend model `Suggestion` → Task 6. ✓
- Expanded-view ranked chips, accept reuses `name_cluster` → Task 7. ✓
- Grid top-1 hint chip (hint-only) → Task 8. ✓
- Tests for each (pure ranking, orchestration, endpoint, expanded accept, grid hint) → Tasks 2,4,5,7,8. ✓
- Person-count warn-log guard (spec, "mirroring MERGE_WARN_P"): **intentionally deferred** — `cluster_suggestions` already restricts the reps query to confirmed people only, so the O(P²)-style blowup `MERGE_WARN_P` guards against does not apply here; a warn-log is noise until a real large-library signal exists. Not implemented; noted here so it is a conscious omission, not a gap.
- Benchmarks suggestion-precision metric: out of scope (deferred, per plan header). ✓

**Placeholder scan:** No TBD/TODO; every code step shows complete code; every command has expected output. ✓

**Type consistency:** `rank_person_matches(centroid, rep_mat, owner, n_persons, top_k, floor)` is defined in Task 2 and called identically in Task 4. `cluster_suggestions(session, cluster_ids, *, top_k, floor)` defined in Task 4, called as `cluster_suggestions(s, [...])` in Task 5. `person_representatives(..., person_ids=...)` defined in Task 3, called with `person_ids=confirmed` in Task 4. Suggestion object keys `{person_id, name, score, confidence}` are identical across backend output (Task 4), API test (Task 5), TS type (Task 6), and both frontend renders (Tasks 7–8). ✓
