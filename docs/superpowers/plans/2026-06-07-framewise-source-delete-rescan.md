# Framewise — Source Delete & Rescan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** From Settings, **Delete** a source (purge all of its app data — videos, frames, faces, watch history, jobs, and the thumbnail/crop/frame artifact files — leaving the source files on disk untouched) and **Rescan** a source (purge that data, keep the source registration, and re-scan from scratch).

**Architecture:** One careful `purge_source(session, source_id, data_dir, *, keep_source)` service does the cross-source-safe cascade: it deletes the source's per-video rows, removes only the `Person`/`FaceCluster` rows left with **no faces** (people/clusters can span sources), and unlinks an artifact file only when **no remaining row references that sha** (artifacts are content-addressed and may be shared). `DELETE /api/sources/{id}` calls it with `keep_source=False`; `POST /api/sources/{id}/rescan` calls it with `keep_source=True` then enqueues `SCAN_SOURCE`. Settings gets Delete + Rescan buttons (confirm-gated).

**Tech Stack:** FastAPI/SQLAlchemy (no new deps); React + TanStack Query.

**Prerequisites:** current `master`. `cd backend && . .venv/bin/activate` / `cd frontend`. Baseline `make phase0` green.

---

## Schema facts (verified)
- `Video(source_id)`; per-video children: `PreviewFrame(video_id, image_sha)`, `DetectionFrame(video_id, image_sha)`, `Face(video_id, crop_sha, person_id, cluster_id)`, `WatchHistory(video_id)`. `Video.thumbnail_sha`.
- `FaceConstraint(face_a, face_b)` → faces. `FaceCluster(person_id)`. `Person(cover_face_id)` (plain int, no FK). `Job(payload JSON has video_id)`, `JobLog(video_id)`.
- `ArtifactKind`: `THUMB="thumbnails"`, `CROP="crops"`, `PREVIEW="preview_frames"`, `DETECTION="detection_frames"`; `artifact_path(data_dir, kind, sha) -> Path`.
- `sources/service.py` already has `SourceError`, `add_source`, `list_sources`. `sources.py` router has `get_sources`, `post_source`, `scan` and imports `get_settings`, `JobType`, `q`, `Source`, `SourceError`.

---

## Task 1: `purge_source` service

**Files:** Modify `backend/framewise/sources/service.py`; Create `backend/tests/test_source_purge.py`

- [ ] **Step 1: Implement** — append to `backend/framewise/sources/service.py` (add imports at top: `import json`, `from pathlib import Path`, `from sqlalchemy import select, delete as sa_delete, func`, and the models `Video, PreviewFrame, DetectionFrame, Face, WatchHistory, FaceConstraint, FaceCluster, Person, Job, JobLog`, plus `from framewise.contracts.paths import ArtifactKind, artifact_path`):

```python
def purge_source(session: Session, source_id: int, data_dir: Path, *,
                 keep_source: bool) -> dict:
    """Remove ALL application data derived from a source: its videos and their
    frames/faces/watch-history/jobs, any Person/FaceCluster left with no faces,
    and the thumbnail/crop/frame artifact files (only shas no longer referenced
    by any surviving row — artifacts are content-addressed and may be shared).
    The source's files on disk are NEVER touched. Raises SourceError if missing.
    With keep_source=False the Source row is removed too (Delete); with
    keep_source=True it stays (Rescan, which re-enqueues a scan afterwards)."""
    src = session.get(Source, source_id)
    if src is None:
        raise SourceError("source not found")

    video_ids = [v for (v,) in session.execute(
        select(Video.id).where(Video.source_id == source_id)).all()]
    counts = {"videos": len(video_ids), "thumbnails": 0, "preview_frames": 0,
              "detection_frames": 0, "crops": 0, "people_removed": 0, "clusters_removed": 0}

    if video_ids:
        face_ids = [f for (f,) in session.execute(
            select(Face.id).where(Face.video_id.in_(video_ids))).all()]
        thumb = {s for (s,) in session.execute(
            select(Video.thumbnail_sha).where(Video.id.in_(video_ids))).all() if s}
        prev = {s for (s,) in session.execute(
            select(PreviewFrame.image_sha).where(PreviewFrame.video_id.in_(video_ids))).all() if s}
        det = {s for (s,) in session.execute(
            select(DetectionFrame.image_sha).where(DetectionFrame.video_id.in_(video_ids))).all() if s}
        crop = {s for (s,) in session.execute(
            select(Face.crop_sha).where(Face.video_id.in_(video_ids))).all() if s}
        person_ids = {p for (p,) in session.execute(
            select(Face.person_id).where(Face.video_id.in_(video_ids),
                                         Face.person_id.is_not(None))).all()}
        cluster_ids = {c for (c,) in session.execute(
            select(Face.cluster_id).where(Face.video_id.in_(video_ids),
                                          Face.cluster_id.is_not(None))).all()}

        if face_ids:
            session.execute(sa_delete(FaceConstraint).where(
                FaceConstraint.face_a.in_(face_ids) | FaceConstraint.face_b.in_(face_ids)))
        session.execute(sa_delete(WatchHistory).where(WatchHistory.video_id.in_(video_ids)))
        session.execute(sa_delete(PreviewFrame).where(PreviewFrame.video_id.in_(video_ids)))
        session.execute(sa_delete(DetectionFrame).where(DetectionFrame.video_id.in_(video_ids)))
        session.execute(sa_delete(Face).where(Face.video_id.in_(video_ids)))
        session.execute(sa_delete(JobLog).where(JobLog.video_id.in_(video_ids)))
        # jobs reference video_id inside a JSON payload — filter in Python
        vset = set(video_ids)
        for job in session.scalars(select(Job)).all():
            try:
                if json.loads(job.payload or "{}").get("video_id") in vset:
                    session.delete(job)
            except (ValueError, TypeError):
                pass
        session.execute(sa_delete(Video).where(Video.source_id == source_id))
        session.flush()

        # orphan cleanup — only remove people/clusters with no faces left anywhere
        for cid in cluster_ids:
            if not session.scalar(select(func.count()).select_from(Face).where(Face.cluster_id == cid)):
                session.execute(sa_delete(FaceCluster).where(FaceCluster.id == cid))
                counts["clusters_removed"] += 1
        for pid in person_ids:
            if not session.scalar(select(func.count()).select_from(Face).where(Face.person_id == pid)):
                session.execute(sa_delete(FaceCluster).where(FaceCluster.person_id == pid))
                session.execute(sa_delete(Person).where(Person.id == pid))
                counts["people_removed"] += 1
            else:
                p = session.get(Person, pid)   # survives; null a dangling cover
                if p and p.cover_face_id is not None and session.get(Face, p.cover_face_id) is None:
                    p.cover_face_id = None
        session.flush()

        # artifact files — unlink only shas no remaining row references
        def _purge(shas, kind, still_referenced):
            n = 0
            for sha in shas:
                if not still_referenced(sha):
                    try:
                        artifact_path(data_dir, kind, sha).unlink(missing_ok=True)
                        n += 1
                    except OSError:
                        pass
            return n
        counts["thumbnails"] = _purge(thumb, ArtifactKind.THUMB,
            lambda s: session.scalar(select(func.count()).select_from(Video).where(Video.thumbnail_sha == s)))
        counts["preview_frames"] = _purge(prev, ArtifactKind.PREVIEW,
            lambda s: session.scalar(select(func.count()).select_from(PreviewFrame).where(PreviewFrame.image_sha == s)))
        counts["detection_frames"] = _purge(det, ArtifactKind.DETECTION,
            lambda s: session.scalar(select(func.count()).select_from(DetectionFrame).where(DetectionFrame.image_sha == s)))
        counts["crops"] = _purge(crop, ArtifactKind.CROP,
            lambda s: session.scalar(select(func.count()).select_from(Face).where(Face.crop_sha == s)))

    if not keep_source:
        session.execute(sa_delete(Source).where(Source.id == source_id))
    session.flush()
    return counts
```

- [ ] **Step 2: Write the test** — `backend/tests/test_source_purge.py` (the cross-source safety is the whole point):

```python
import json
import pytest
from pathlib import Path
from sqlalchemy import select, func
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import (Base, Source, Video, PreviewFrame, DetectionFrame,
                                  Face, WatchHistory, FaceConstraint, FaceCluster, Person, Job, JobLog)
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.sources.service import purge_source, SourceError


def _session(tmp_path):
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}"); Base.metadata.create_all(eng)
    return make_session_factory(eng)


def _write_artifact(data_dir: Path, kind: ArtifactKind, sha: str):
    p = artifact_path(data_dir, kind, sha); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x"); return p


def _seed_two_sources(s, data_dir):
    """Source A (video va) and B (vb). A shared crop sha (dedup) used by a face in
    BOTH. A Person spanning both (a face from A and a face from B). A's exclusive
    thumb. Returns ids + artifact paths for assertions."""
    a = Source(label="A", root_path="/a"); b = Source(label="B", root_path="/b"); s.add_all([a, b]); s.flush()
    va = Video(source_id=a.id, abs_path="/a/v", content_hash="ha", filename="a.mp4", thumbnail_sha="t"*64)
    vb = Video(source_id=b.id, abs_path="/b/v", content_hash="hb", filename="b.mp4", thumbnail_sha="u"*64)
    s.add_all([va, vb]); s.flush()
    fra = DetectionFrame(video_id=va.id, ts_seconds=1, image_sha="d"*64)
    frb = DetectionFrame(video_id=vb.id, ts_seconds=1, image_sha="e"*64); s.add_all([fra, frb]); s.flush()
    person = Person(name="Shared"); s.add(person); s.flush()
    cluster = FaceCluster(person_id=person.id, size=2, status="unreviewed", version=1); s.add(cluster); s.flush()
    # A: a face with the SHARED crop sha + an EXCLUSIVE crop sha; B: a face with the SHARED crop sha
    shared, excl = "c"*64, "f"*64
    fa = Face(video_id=va.id, frame_id=fra.id, det_index=0, bbox="[]", det_score=0.9, crop_sha=shared,
              quality_flags=0, aligned=True, person_id=person.id, cluster_id=cluster.id)
    fa2 = Face(video_id=va.id, frame_id=fra.id, det_index=1, bbox="[]", det_score=0.9, crop_sha=excl,
               quality_flags=0, aligned=True, person_id=person.id, cluster_id=cluster.id)
    fb = Face(video_id=vb.id, frame_id=frb.id, det_index=0, bbox="[]", det_score=0.9, crop_sha=shared,
              quality_flags=0, aligned=True, person_id=person.id, cluster_id=cluster.id)
    s.add_all([fa, fa2, fb]); s.flush()
    person.cover_face_id = fa.id   # cover points at an A face (will be deleted)
    s.add(WatchHistory(video_id=va.id, position_s=5))
    s.add(Job(type="probe", payload=json.dumps({"video_id": va.id}), status="done"))
    s.add(JobLog(job_id=1, video_id=va.id, kind="probe", level="info", message="x"))
    s.flush()
    # write artifact files
    for kind, sha in [(ArtifactKind.THUMB, "t"*64), (ArtifactKind.THUMB, "u"*64),
                      (ArtifactKind.DETECTION, "d"*64), (ArtifactKind.DETECTION, "e"*64),
                      (ArtifactKind.CROP, shared), (ArtifactKind.CROP, excl)]:
        _write_artifact(data_dir, kind, sha)
    s.commit()
    return {"a": a.id, "b": b.id, "va": va.id, "vb": vb.id, "person": person.id,
            "cluster": cluster.id, "fb": fb.id, "shared": shared, "excl": excl}


def test_delete_source_purges_only_its_data(tmp_path):
    data = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        ids = _seed_two_sources(s, data)
        counts = purge_source(s, ids["a"], data, keep_source=False); s.commit()

        # A is gone
        assert s.get(Source, ids["a"]) is None
        assert s.scalar(select(func.count()).select_from(Video).where(Video.source_id == ids["a"])) == 0
        assert s.scalar(select(func.count()).select_from(Face).where(Face.video_id == ids["va"])) == 0
        assert s.scalar(select(func.count()).select_from(WatchHistory).where(WatchHistory.video_id == ids["va"])) == 0
        assert s.scalar(select(func.count()).select_from(JobLog).where(JobLog.video_id == ids["va"])) == 0
        assert s.scalar(select(func.count()).select_from(Job)) == 0  # the only job referenced va

        # B is intact
        assert s.get(Source, ids["b"]) is not None
        assert s.get(Video, ids["vb"]) is not None
        assert s.get(Face, ids["fb"]) is not None

        # the shared Person survives (still has B's face); its cover (an A face) was nulled
        person = s.get(Person, ids["person"])
        assert person is not None and person.cover_face_id is None
        assert s.get(FaceCluster, ids["cluster"]) is not None  # cluster still has B's face

        # shared crop file kept (B still references it); A's exclusive crop + A's thumb + A's frame deleted
        assert artifact_path(data, ArtifactKind.CROP, ids["shared"]).exists()
        assert not artifact_path(data, ArtifactKind.CROP, ids["excl"]).exists()
        assert not artifact_path(data, ArtifactKind.THUMB, "t"*64).exists()
        assert artifact_path(data, ArtifactKind.THUMB, "u"*64).exists()       # B's thumb kept
        assert not artifact_path(data, ArtifactKind.DETECTION, "d"*64).exists()
        assert counts["videos"] == 1 and counts["crops"] == 1 and counts["thumbnails"] == 1


def test_delete_orphans_person_when_not_shared(tmp_path):
    data = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        a = Source(label="A", root_path="/a"); s.add(a); s.flush()
        v = Video(source_id=a.id, abs_path="/a/v", content_hash="h", filename="a.mp4"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        p = Person(name="Solo"); s.add(p); s.flush()
        cl = FaceCluster(person_id=p.id, size=1, status="unreviewed", version=1); s.add(cl); s.flush()
        s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox="[]", det_score=0.9,
                   crop_sha="c"*64, quality_flags=0, aligned=True, person_id=p.id, cluster_id=cl.id))
        s.commit()
        purge_source(s, a.id, data, keep_source=False); s.commit()
        assert s.get(Person, p.id) is None and s.get(FaceCluster, cl.id) is None  # orphan removed


def test_rescan_keeps_source_and_purges_videos(tmp_path):
    data = tmp_path / "data"
    Session = _session(tmp_path)
    with Session() as s:
        a = Source(label="A", root_path="/a"); s.add(a); s.flush()
        s.add(Video(source_id=a.id, abs_path="/a/v", content_hash="h", filename="a.mp4")); s.commit()
        purge_source(s, a.id, data, keep_source=True); s.commit()
        assert s.get(Source, a.id) is not None                       # source kept
        assert s.scalar(select(func.count()).select_from(Video)) == 0  # its videos purged


def test_purge_missing_source_raises(tmp_path):
    Session = _session(tmp_path)
    with Session() as s:
        with pytest.raises(SourceError):
            purge_source(s, 999, tmp_path / "data", keep_source=False)
```

- [ ] **Step 3: Run** — `pytest tests/test_source_purge.py -v --tb=short` (PASS).

- [ ] **Step 4: Commit**
```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add backend/framewise/sources/service.py backend/tests/test_source_purge.py
git commit -m "feat(sources): purge_source — cross-source-safe cascade delete of a source's data + artifacts"
```

---

## Task 2: DELETE + rescan endpoints

**Files:** Modify `backend/framewise/api/routers/sources.py`; Create `backend/tests/test_api_source_delete_rescan.py`

- [ ] **Step 1: Implement** — in `backend/framewise/api/routers/sources.py` add (import `purge_source` from `framewise.sources.service`; `get_settings` already imported):

```python
@router.delete("/sources/{source_id}",
               responses={404: {"description": "Source not found"}})
def delete_source(source_id: int):
    Session = make_session_factory(get_engine())
    with Session() as s:
        try:
            counts = purge_source(s, source_id, get_settings().data_dir, keep_source=False)
            s.commit()
        except SourceError:
            return JSONResponse(error("source_not_found", "no such source"), status_code=404)
        except (OverflowError, ValueError):
            return JSONResponse(error("source_not_found", "no such source"), status_code=404)
    return ok({"deleted": True, **counts})


@router.post("/sources/{source_id}/rescan",
             responses={404: {"description": "Source not found"}})
def rescan(source_id: int):
    Session = make_session_factory(get_engine())
    with Session() as s:
        try:
            counts = purge_source(s, source_id, get_settings().data_dir, keep_source=True)
            q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": source_id}, priority=5)
            s.commit()
        except SourceError:
            return JSONResponse(error("source_not_found", "no such source"), status_code=404)
        except (OverflowError, ValueError):
            return JSONResponse(error("source_not_found", "no such source"), status_code=404)
    return ok({"rescanned": True, **counts})
```

- [ ] **Step 2: Test** — `backend/tests/test_api_source_delete_rescan.py`:

```python
from fastapi.testclient import TestClient
from sqlalchemy import select, func
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, Job
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "m")); (tmp_path / "m").mkdir()
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed(eng):
    with make_session_factory(eng)() as s:
        src = Source(label="A", root_path="/a"); s.add(src); s.flush()
        s.add(Video(source_id=src.id, abs_path="/a/v", content_hash="h", filename="a.mp4")); s.commit()
        return src.id


def test_delete_source_endpoint(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path); sid = _seed(eng); h = {"origin": "http://localhost"}
    try:
        r = client.request("DELETE", f"/api/sources/{sid}", headers=h)
        assert r.status_code == 200 and r.json()["data"]["deleted"] is True
        with make_session_factory(eng)() as s:
            assert s.get(Source, sid) is None
            assert s.scalar(select(func.count()).select_from(Video)) == 0
        assert client.request("DELETE", "/api/sources/9999", headers=h).status_code == 404
    finally:
        get_engine.cache_clear()


def test_rescan_endpoint(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path); sid = _seed(eng); h = {"origin": "http://localhost"}
    try:
        r = client.post(f"/api/sources/{sid}/rescan", json={}, headers=h)
        assert r.status_code == 200 and r.json()["data"]["rescanned"] is True
        with make_session_factory(eng)() as s:
            assert s.get(Source, sid) is not None                          # kept
            assert s.scalar(select(func.count()).select_from(Video)) == 0   # purged
            assert s.scalar(select(func.count()).select_from(Job).where(Job.type == "scan_source")) == 1  # re-enqueued
        assert client.post("/api/sources/9999/rescan", json={}, headers=h).status_code == 404
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 3: Run + regen contract** — `pytest tests/test_api_source_delete_rescan.py -v`, then `pytest -q` (full green incl. `test_contract.py`). `python scripts/export_openapi.py`; `cd ../frontend && npx openapi-typescript ../openapi.json -o src/lib/api/types.ts && npx tsc --noEmit`. If the contract test flags the new DELETE/rescan routes, the decorators already document 404; add other statuses if needed.

- [ ] **Step 4: Commit**
```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add backend/framewise/api/routers/sources.py backend/tests/test_api_source_delete_rescan.py openapi.json frontend/src/lib/api/types.ts
git commit -m "feat(api): DELETE /sources/{id} (purge) + POST /sources/{id}/rescan (purge+scan)"
```

---

## Task 3: Settings — Delete + Rescan buttons

**Files:** Modify `frontend/src/lib/api/client.ts`, `frontend/src/app/Settings.tsx`, `frontend/src/mocks/handlers.ts`, `frontend/src/app/__tests__/Settings.test.tsx`

- [ ] **Step 1: Fetchers** — append to `client.ts`:
```typescript
export function deleteSource(id: number) {
  return apiDelete<{ deleted: boolean }>(`/sources/${id}`);
}
export function rescanSource(id: number) {
  return apiPost<{ rescanned: boolean }>(`/sources/${id}/rescan`);
}
```
And add an `apiDelete` helper next to `apiGet`/`apiPost` in `client.ts` (mirror `apiPost` but `method: "DELETE"`, no body):
```typescript
export async function apiDelete<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`, { method: "DELETE", headers: { "content-type": "application/json" } });
  const body = await parseJson(res);
  if (!body.ok) throw new ApiError(body.error?.code ?? "error", body.error?.message ?? "request failed", res.status);
  return body.data as T;
}
```
(`ApiError` already exists in client.ts.)

- [ ] **Step 2: MSW** — add to `handlers.ts`:
```typescript
  http.delete("/api/sources/:id", () => HttpResponse.json({ ok: true, data: { deleted: true } })),
  http.post("/api/sources/:id/rescan", () => HttpResponse.json({ ok: true, data: { rescanned: true } })),
```

- [ ] **Step 3: Settings UI** — in `frontend/src/app/Settings.tsx`:
  - Import `deleteSource, rescanSource`.
  - Add two mutations (like `scan`), each invalidating `qkSources` on success and surfacing errors:
```typescript
  const rescan = useMutation({
    mutationFn: (id: number) => rescanSource(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qkSources }),
    onError: (e: Error) => setErr(e.message),
  });
  const del = useMutation({
    mutationFn: (id: number) => deleteSource(id),
    onSuccess: () => void qc.invalidateQueries({ queryKey: qkSources }),
    onError: (e: Error) => setErr(e.message),
  });
```
  - In each source `<li>`, next to the existing **Scan** button add **Rescan** and **Delete** buttons, both confirm-gated:
```tsx
              <button type="button"
                onClick={() => { if (window.confirm(`Rescan "${s.label}"? This purges its indexed data and rebuilds from scratch.`)) rescan.mutate(s.id); }}
                className="px-3 py-1 text-sm bg-bg border border-white/15 rounded hover:ring-1 hover:ring-accent">
                Rescan
              </button>
              <button type="button"
                onClick={() => { if (window.confirm(`Delete "${s.label}"? This removes all indexed data (your video files are NOT touched).`)) del.mutate(s.id); }}
                className="px-3 py-1 text-sm bg-bg border border-red-500/40 text-red-300 rounded hover:ring-1 hover:ring-red-400">
                Delete
              </button>
```
  (Group the three buttons in a flex container so the row layout stays tidy.)

- [ ] **Step 4: Test** — extend `frontend/src/app/__tests__/Settings.test.tsx` (mock `window.confirm`):
```typescript
test("delete source calls the API after confirm", async () => {
  let deleted = false;
  vi.spyOn(window, "confirm").mockReturnValue(true);
  server.use(http.delete("/api/sources/1", () => { deleted = true;
    return HttpResponse.json({ ok: true, data: { deleted: true } }); }));
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: /delete/i }));
  await waitFor(() => expect(deleted).toBe(true));
  vi.restoreAllMocks();
});

test("rescan source calls the API after confirm", async () => {
  let rescanned = false;
  vi.spyOn(window, "confirm").mockReturnValue(true);
  server.use(http.post("/api/sources/1/rescan", () => { rescanned = true;
    return HttpResponse.json({ ok: true, data: { rescanned: true } }); }));
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: /rescan/i }));
  await waitFor(() => expect(rescanned).toBe(true));
  vi.restoreAllMocks();
});

test("delete is a no-op when not confirmed", async () => {
  let deleted = false;
  vi.spyOn(window, "confirm").mockReturnValue(false);
  server.use(http.delete("/api/sources/1", () => { deleted = true;
    return HttpResponse.json({ ok: true, data: { deleted: true } }); }));
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: /delete/i }));
  await new Promise((r) => setTimeout(r, 30));
  expect(deleted).toBe(false);
  vi.restoreAllMocks();
});
```
(`vi` is global under vitest; if the existing test file lacks `waitFor`, add it to the testing-library import.)

- [ ] **Step 5: Run** — `npx vitest run src/app/__tests__/Settings.test.tsx` (PASS); full `npx vitest run`; `npx tsc --noEmit`; `npm run build`; `npx eslint .` (0 errors). Commit:
```bash
git add frontend/src/lib/api/client.ts frontend/src/app/Settings.tsx frontend/src/mocks/handlers.ts frontend/src/app/__tests__/Settings.test.tsx
git commit -m "feat(fe): Settings Delete + Rescan source buttons (confirm-gated)"
```

---

## Task 4: Handoff

- [ ] **Step 1:** Add a note to `docs/superpowers/plans/phase-0-handoff.md`: `purge_source` (cross-source-safe cascade: per-video rows, orphaned people/clusters, content-addressed artifact files only when unreferenced; never touches source files); `DELETE /api/sources/{id}` + `POST /api/sources/{id}/rescan`; Settings Delete/Rescan buttons. Carry-forward: purge during active processing lets in-flight worker jobs fail gracefully; queued-but-not-yet-created scan/probe jobs for the source aren't purged; no soft-delete/undo (it's a hard purge, confirm-gated in the UI).

- [ ] **Step 2: Commit**
```bash
git add docs/superpowers/plans/phase-0-handoff.md
git commit -m "docs: source delete/rescan (purge) delivered"
```

---

## Self-Review
**Spec coverage:**
- Delete source removes all app data (videos, frames, faces, watch, jobs, orphaned people/clusters) + artifacts (thumbnails/crops/frames), leaves source files untouched → Task 1 (`keep_source=False`) + Task 2 (`DELETE`) ✓
- Rescan purges all app data + rebuilds from scratch → Task 1 (`keep_source=True`) + Task 2 (`rescan` enqueues `SCAN_SOURCE`) ✓
- UI options → Task 3 ✓

**Cross-source safety (the risk):** artifacts unlinked only when no surviving row references the sha; people/clusters removed only when faceless; a shared person's dangling cover is nulled. Proven by `test_delete_source_purges_only_its_data` (shared crop + shared person survive; A's exclusive data gone).

**Placeholder scan:** all code complete. Source files on disk are never referenced for deletion — only DB rows + `data_dir` artifacts.

**Type/path consistency:** `purge_source(session, source_id, data_dir, *, keep_source) -> counts dict`; endpoints `DELETE /sources/{id}` / `POST /sources/{id}/rescan`; FE `apiDelete` + `deleteSource`/`rescanSource`; Settings mutations invalidate `qkSources`. `ArtifactKind`/`artifact_path` reused.
