# Framewise — Plan 5a: People · Sources/Settings · Live Jobs (+ review API additions)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the "management" surfaces of the MVP: a People screen (avatars from face crops, rename, jump to a person's videos), a Settings/Sources screen (add a source, scan, see status), and a live jobs indicator (polls `/jobs/summary`). Add the small backend endpoints these screens — and the Plan-5b Face Review UI — need: a cluster's face crops, sample crops on the review queue, person cover-crop resolution, and person rename.

**Architecture:** Backend additions are thin read/rename endpoints over the existing models (`Face.crop_sha`, `FaceCluster.medoid_face_ids`, `Person.cover_face_id`). Frontend reuses the Plan-4 typed-fetcher + TanStack Query + Tailwind foundation; face/person images render via the existing content-addressed `/api/artifacts/crops/{sha}` route. The Face Review UI itself (review queue + cluster actions + undo) is **Plan 5b** and consumes these endpoints.

**Tech Stack:** Backend: FastAPI/SQLAlchemy (no new deps). Frontend: React 19, react-router-dom 7, TanStack Query 5, Tailwind v3, MSW 2, Vitest 4 (no new deps — the naming type-ahead Combobox is built lightweight in 5b, no shadcn/ui).

**Prerequisites:** Plans 0–4 merged. Backend: `cd backend && . .venv/bin/activate`. Frontend: `cd frontend`. Confirm baseline green: `make phase0`.

---

## Frozen contract this plan ADDS (Plan 5b + screens consume it)

- **`GET /api/clusters/{cid}/faces?cursor=`** → `{ faces: [{id:number, crop_sha:string, det_score:number}], next_cursor:string|null }` — faces in a cluster, best detections first (for the review grid + eject selection).
- **`GET /api/clusters/review?cursor=`** (AUGMENTED) → items now `{cluster_id, version, size, status, sample_crops: string[]}` (≤4 medoid/earliest crop_shas for a queue preview).
- **`GET /api/people`** (AUGMENTED) → items now `{id, name, cover_face_id, cover_crop_sha:string|null, face_count}`.
- **`POST /api/people/{id}/rename`** body `{name:string}` → `{id, name}` (404 if missing, 400 if blank).
- Images: `GET /api/artifacts/crops/{sha}` (already exists).

---

## File Structure

```
backend/framewise/api/routers/faces.py    # MODIFY: GET /clusters/{cid}/faces ; review_list sample_crops
backend/framewise/api/routers/people.py   # MODIFY: cover_crop_sha ; POST /people/{id}/rename
backend/tests/test_api_cluster_faces.py   # CREATE
backend/tests/test_api_review_samples.py  # CREATE
backend/tests/test_api_people_cover_rename.py # CREATE
frontend/src/lib/api/models.ts            # MODIFY: Person.cover_crop_sha ; ClusterReviewItem ; ClusterFace
frontend/src/lib/api/client.ts            # MODIFY: fetchReviewQueue/fetchClusterFaces/renamePerson + qk
frontend/src/mocks/handlers.ts            # MODIFY: new endpoints
frontend/src/app/People.tsx               # CREATE (replaces the /people stub)
frontend/src/app/Settings.tsx             # CREATE
frontend/src/components/JobsIndicator.tsx # CREATE (live poll)
frontend/src/app/router.tsx               # MODIFY: real People + /settings route
frontend/src/app/Shell.tsx                # MODIFY: Settings nav link + <JobsIndicator/>
```

---

## Task 1: `GET /api/clusters/{cid}/faces`

**Files:** Modify `backend/framewise/api/routers/faces.py`; Create `backend/tests/test_api_cluster_faces.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_api_cluster_faces.py`:

```python
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, FaceCluster
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def test_cluster_faces_returns_crops_best_first(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            c = FaceCluster(size=2, status="unreviewed", version=1); s.add(c); s.flush()
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox="[]", det_score=0.7,
                       crop_sha="a"*64, quality_flags=0, aligned=True, cluster_id=c.id))
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=1, bbox="[]", det_score=0.95,
                       crop_sha="b"*64, quality_flags=0, aligned=True, cluster_id=c.id))
            s.commit(); cid = c.id
        data = client.get(f"/api/clusters/{cid}/faces").json()["data"]
        assert [f["crop_sha"] for f in data["faces"]] == ["b"*64, "a"*64]  # det_score desc
        assert all("id" in f and "det_score" in f for f in data["faces"])
        assert data["next_cursor"] is None


def test_cluster_faces_unknown_cluster_empty(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        assert client.get("/api/clusters/999/faces").json()["data"]["faces"] == []
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — add to `backend/framewise/api/routers/faces.py` (the imports `select`, `ok`, `encode_cursor`, `Face`, `FaceCluster`, `make_session_factory`, `get_engine`, `_safe_decode_cursor`, `PAGE` already exist in the file):

```python
@router.get("/clusters/{cid}/faces",
            responses={200: {"description": "Faces in a cluster, best detection first"},
                       **_422})
def cluster_faces(cid: int, cursor: str | None = None):
    off = _safe_decode_cursor(cursor)
    with make_session_factory(get_engine())() as s:
        try:
            rows = s.scalars(
                select(Face).where(Face.cluster_id == cid)
                .order_by(Face.det_score.desc(), Face.id).offset(off).limit(PAGE + 1)
            ).all()
        except (OverflowError, ValueError):
            rows = []
        faces = [{"id": f.id, "crop_sha": f.crop_sha, "det_score": f.det_score}
                 for f in rows[:PAGE]]
        nxt = encode_cursor(off + PAGE) if len(rows) > PAGE else None
    return ok({"faces": faces, "next_cursor": nxt})
```

- [ ] **Step 4: Run to verify pass** — PASS.

- [ ] **Step 5: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add backend/framewise/api/routers/faces.py backend/tests/test_api_cluster_faces.py
git commit -m "feat(api): GET /clusters/{cid}/faces (crops, best detection first)"
```

---

## Task 2: Sample crops on the review queue

**Files:** Modify `backend/framewise/api/routers/faces.py`; Create `backend/tests/test_api_review_samples.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_api_review_samples.py`:

```python
import json
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, FaceCluster
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def test_review_list_includes_sample_crops(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        with make_session_factory(eng)() as s:
            src = Source(label="s", root_path="/x"); s.add(src); s.flush()
            v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
            fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
            c = FaceCluster(size=3, status="unreviewed", version=1); s.add(c); s.flush()
            fids = []
            for i in range(3):
                f = Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9 - i*0.1,
                         crop_sha=f"{i:064d}", quality_flags=0, aligned=True, cluster_id=c.id)
                s.add(f); s.flush(); fids.append(f.id)
            c.medoid_face_ids = json.dumps([fids[1]])  # medoid first
            s.commit()
        item = client.get("/api/clusters/review").json()["data"]["items"][0]
        assert "sample_crops" in item and len(item["sample_crops"]) >= 1
        assert item["sample_crops"][0] == f"{1:064d}"   # medoid crop leads
```

- [ ] **Step 2: Run to verify it fails** — FAIL (no `sample_crops`).

- [ ] **Step 3: Implement** — modify `review_list` in `backend/framewise/api/routers/faces.py`. Add a helper and use it. Add `import json` at the top of the file if not present, and `from framewise.db.models import ... Face` (Face already imported). Replace the `items = [...]` construction in `review_list`:

```python
def _sample_crops(s, cluster, limit: int = 4) -> list[str]:
    """Up to `limit` crop_shas to preview a cluster: medoids first (if any),
    then fill from the best-scoring faces."""
    shas: list[str] = []
    seen: set[int] = set()
    if cluster.medoid_face_ids:
        try:
            medoids = json.loads(cluster.medoid_face_ids)
        except (ValueError, TypeError):
            medoids = []
        for fid in medoids[:limit]:
            f = s.get(Face, fid)
            if f is not None and f.id not in seen:
                shas.append(f.crop_sha); seen.add(f.id)
    if len(shas) < limit:
        for f in s.scalars(select(Face).where(Face.cluster_id == cluster.id)
                           .order_by(Face.det_score.desc(), Face.id).limit(limit)):
            if f.id not in seen:
                shas.append(f.crop_sha); seen.add(f.id)
            if len(shas) >= limit:
                break
    return shas[:limit]
```
Then in `review_list`, build items as:
```python
        items = [{"cluster_id": c.id, "version": c.version, "size": c.size,
                  "status": c.status, "sample_crops": _sample_crops(s, c)}
                 for c in rows[:PAGE]]
```

- [ ] **Step 4: Run to verify pass** — PASS. Also run `pytest tests/test_api_faces_review.py -q` (or the existing review test) to confirm no regression in the existing review_list shape consumers.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/api/routers/faces.py backend/tests/test_api_review_samples.py
git commit -m "feat(api): sample_crops on the review queue (medoids first)"
```

---

## Task 3: Person cover_crop_sha + rename

**Files:** Modify `backend/framewise/api/routers/people.py`; Create `backend/tests/test_api_people_cover_rename.py`

- [ ] **Step 1: Write the failing test** — `backend/tests/test_api_people_cover_rename.py`:

```python
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, Person
from framewise.db.session import make_session_factory


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "media"))
    (tmp_path / "media").mkdir()
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    eng = get_engine(); Base.metadata.create_all(eng)
    return TestClient(create_app(serve_spa=False), base_url="http://localhost",
                      raise_server_exceptions=False), eng


def _seed_person(eng):
    with make_session_factory(eng)() as s:
        src = Source(label="s", root_path="/x"); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path="/a", content_hash="h", filename="a"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        p = Person(name="Mom"); s.add(p); s.flush()
        f = Face(video_id=v.id, frame_id=fr.id, det_index=0, bbox="[]", det_score=0.9,
                 crop_sha="c"*64, quality_flags=0, aligned=True, person_id=p.id); s.add(f); s.flush()
        p.cover_face_id = f.id
        s.commit(); return p.id


def test_people_list_includes_cover_crop_sha(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        _seed_person(eng)
        item = client.get("/api/people").json()["data"]["items"][0]
        assert item["cover_crop_sha"] == "c"*64
    finally:
        get_engine.cache_clear()


def test_rename_person(monkeypatch, tmp_path):
    client, eng = _client(monkeypatch, tmp_path)
    try:
        pid = _seed_person(eng)
        h = {"origin": "http://localhost"}
        r = client.post(f"/api/people/{pid}/rename", json={"name": "Mum"}, headers=h)
        assert r.status_code == 200 and r.json()["data"]["name"] == "Mum"
        assert client.get("/api/people").json()["data"]["items"][0]["name"] == "Mum"
        assert client.post(f"/api/people/{pid}/rename", json={"name": "  "}, headers=h).status_code == 400
        assert client.post("/api/people/999999/rename", json={"name": "X"}, headers=h).status_code == 404
    finally:
        get_engine.cache_clear()
```

- [ ] **Step 2: Run to verify it fails** — FAIL.

- [ ] **Step 3: Implement** — rewrite `backend/framewise/api/routers/people.py`:

```python
from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse
from sqlalchemy import select, func

from framewise.api.deps import get_engine
from framewise.contracts.envelope import error, ok
from framewise.db.models import Person, Face
from framewise.db.session import make_session_factory

router = APIRouter()


@router.get("/people",
            responses={200: {"description": "People with non-ignored faces, by face count"}})
def list_people():
    with make_session_factory(get_engine())() as s:
        rows = s.execute(
            select(Person.id, Person.name, Person.cover_face_id, func.count(Face.id))
            .join(Face, Face.person_id == Person.id)
            .where(Face.ignored == False)  # noqa: E712
            .group_by(Person.id).order_by(func.count(Face.id).desc())
        ).all()
        # resolve cover_face_id -> crop_sha in one query
        cover_ids = [cover for _, _, cover, _ in rows if cover is not None]
        crops: dict[int, str] = {}
        if cover_ids:
            crops = {fid: sha for fid, sha in s.execute(
                select(Face.id, Face.crop_sha).where(Face.id.in_(cover_ids))).all()}
        items = [{"id": pid, "name": name, "cover_face_id": cover,
                  "cover_crop_sha": crops.get(cover) if cover is not None else None,
                  "face_count": n}
                 for pid, name, cover, n in rows]
    return ok({"items": items})


@router.post("/people/{person_id}/rename",
             responses={200: {"description": "Renamed"},
                        400: {"description": "Blank name"},
                        404: {"description": "Person not found"}})
def rename_person(person_id: int, name: str = Body(..., embed=True)):
    cleaned = name.strip()
    if not cleaned:
        return JSONResponse(error("blank_name", "name cannot be blank"), status_code=400)
    with make_session_factory(get_engine())() as s:
        try:
            p = s.get(Person, person_id)
        except (OverflowError, ValueError):
            p = None
        if p is None:
            return JSONResponse(error("not_found", "person not found"), status_code=404)
        p.name = cleaned
        s.commit()
        return ok({"id": p.id, "name": p.name})
```

- [ ] **Step 4: Run to verify pass** — PASS. Run `pytest tests/test_api_people_filter.py -q` to confirm the existing people-list consumers still pass (the added field is additive).

- [ ] **Step 5: Regenerate the contract** —
```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/backend && . .venv/bin/activate && python scripts/export_openapi.py
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/frontend && npx openapi-typescript ../openapi.json -o src/lib/api/types.ts && npx tsc --noEmit
```

- [ ] **Step 6: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add backend/framewise/api/routers/people.py backend/tests/test_api_people_cover_rename.py openapi.json frontend/src/lib/api/types.ts
git commit -m "feat(api): people cover_crop_sha + POST /people/{id}/rename"
```

---

## Task 4: Frontend API layer additions

**Files:** Modify `frontend/src/lib/api/models.ts`, `frontend/src/lib/api/client.ts`, `frontend/src/mocks/handlers.ts`; Create `frontend/src/lib/api/__tests__/people_review.test.ts`

- [ ] **Step 1: Extend `models.ts`** — add `cover_crop_sha` to `Person`, and two new interfaces:

```typescript
// add to interface Person:  (after face_count)
//   cover_crop_sha: string | null;
export interface ClusterReviewItem {
  cluster_id: number;
  version: number;
  size: number;
  status: string;
  sample_crops: string[];
}

export interface ClusterFace {
  id: number;
  crop_sha: string;
  det_score: number;
}
```
Edit the existing `Person` interface to add `cover_crop_sha: string | null;`.

- [ ] **Step 2: Extend `client.ts`** — add fetchers + keys (append):

```typescript
import type { ClusterFace, ClusterReviewItem } from "./models";

export function fetchReviewQueue(cursor?: string | null) {
  const q = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return apiGet<{ items: ClusterReviewItem[]; next_cursor: string | null }>(`/clusters/review${q}`);
}

export function fetchClusterFaces(cid: number, cursor?: string | null) {
  const q = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return apiGet<{ faces: ClusterFace[]; next_cursor: string | null }>(`/clusters/${cid}/faces${q}`);
}

export function renamePerson(id: number, name: string) {
  return apiPost<{ id: number; name: string }>(`/people/${id}/rename`, { name });
}

export const qkReview = {
  queue: ["clusters", "review"] as const,
  clusterFaces: (cid: number) => ["clusters", cid, "faces"] as const,
};
```

- [ ] **Step 3: Extend MSW** — in `frontend/src/mocks/handlers.ts`, update the `/api/people` handler to include `cover_crop_sha`, and add handlers for the review queue, cluster faces, and rename:

```typescript
  http.get("/api/clusters/review", () =>
    HttpResponse.json({ ok: true, data: { items: [
      { cluster_id: 1, version: 1, size: 5, status: "unreviewed", sample_crops: ["aa", "bb"] },
    ], next_cursor: null } })),
  http.get("/api/clusters/:cid/faces", () =>
    HttpResponse.json({ ok: true, data: { faces: [
      { id: 1, crop_sha: "aa", det_score: 0.9 }, { id: 2, crop_sha: "bb", det_score: 0.8 },
    ], next_cursor: null } })),
  http.post("/api/people/:id/rename", async ({ request, params }) => {
    const body = (await request.json()) as { name: string };
    return HttpResponse.json({ ok: true, data: { id: Number(params.id), name: body.name } });
  }),
```
And change the existing `/api/people` mock items to include `cover_crop_sha: "aa"` (Mom) / `cover_crop_sha: null` (Dad).

- [ ] **Step 4: Write the test** — `frontend/src/lib/api/__tests__/people_review.test.ts`:

```typescript
import { expect, test } from "vitest";
import { http, HttpResponse } from "msw";
import { server } from "../../../mocks/server";
import { fetchReviewQueue, fetchClusterFaces, renamePerson, fetchPeople } from "../client";

test("fetchReviewQueue returns items with sample_crops", async () => {
  const { items } = await fetchReviewQueue();
  expect(items[0].sample_crops.length).toBeGreaterThan(0);
});

test("fetchClusterFaces returns faces", async () => {
  const { faces } = await fetchClusterFaces(1);
  expect(faces[0].crop_sha).toBe("aa");
});

test("people include cover_crop_sha", async () => {
  const { items } = await fetchPeople();
  expect(items[0]).toHaveProperty("cover_crop_sha");
});

test("renamePerson posts the new name", async () => {
  let body: unknown = null;
  server.use(http.post("/api/people/4/rename", async ({ request }) => {
    body = await request.json();
    return HttpResponse.json({ ok: true, data: { id: 4, name: "Z" } });
  }));
  const res = await renamePerson(4, "Z");
  expect(body).toEqual({ name: "Z" });
  expect(res.name).toBe("Z");
});
```

- [ ] **Step 5: Run** — `npx vitest run src/lib` PASS; `npx tsc --noEmit` clean.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/lib/api/models.ts frontend/src/lib/api/client.ts frontend/src/mocks/handlers.ts frontend/src/lib/api/__tests__/people_review.test.ts
git commit -m "feat(fe): API layer for review queue / cluster faces / person rename + cover_crop_sha"
```

---

## Task 5: People screen

**Files:** Create `frontend/src/app/People.tsx`, `frontend/src/app/__tests__/People.test.tsx`; Modify `frontend/src/app/router.tsx`

- [ ] **Step 1: Write the test** — `frontend/src/app/__tests__/People.test.tsx`:

```typescript
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { People } from "../People";

function renderPeople() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter([{ path: "/people", element: <People /> }], { initialEntries: ["/people"] });
  return render(<QueryClientProvider client={client}><RouterProvider router={r} /></QueryClientProvider>);
}

test("lists people with a link to their videos", async () => {
  renderPeople();
  const mom = await screen.findByText("Mom");
  const link = mom.closest("a");
  expect(link).toHaveAttribute("href", "/library?people=1");
});

test("renames a person", async () => {
  let renamed: unknown = null;
  server.use(http.post("/api/people/1/rename", async ({ request }) => {
    renamed = await request.json();
    return HttpResponse.json({ ok: true, data: { id: 1, name: "Mum" } });
  }));
  renderPeople();
  fireEvent.click((await screen.findAllByRole("button", { name: /rename/i }))[0]);
  const input = await screen.findByRole("textbox");
  fireEvent.change(input, { target: { value: "Mum" } });
  fireEvent.submit(input.closest("form")!);
  await waitFor(() => expect(renamed).toEqual({ name: "Mum" }));
});

test("empty state when no people", async () => {
  server.use(http.get("/api/people", () =>
    HttpResponse.json({ ok: true, data: { items: [] } })));
  renderPeople();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run** — FAIL.

- [ ] **Step 3: Implement** — `frontend/src/app/People.tsx`:

```typescript
import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchPeople, qk, renamePerson } from "../lib/api/client";
import type { Person } from "../lib/api/models";
import { artifactUrl } from "../lib/format";
import { EmptyState } from "../components/EmptyState";

function PersonCard({ p }: { p: Person }) {
  const qc = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(p.name);
  const cover = artifactUrl("crops", p.cover_crop_sha);
  const rename = useMutation({
    mutationFn: () => renamePerson(p.id, name),
    onSuccess: () => { setEditing(false); void qc.invalidateQueries({ queryKey: qk.people }); },
  });

  return (
    <div className="bg-surface rounded-lg overflow-hidden">
      <Link to={`/library?people=${p.id}`} className="block aspect-square bg-black/40">
        {cover
          ? <img src={cover} alt={p.name} className="w-full h-full object-cover" />
          : <div className="w-full h-full grid place-items-center text-white/30 text-xs">no face</div>}
      </Link>
      <div className="p-2">
        {editing ? (
          <form onSubmit={(e) => { e.preventDefault(); rename.mutate(); }} className="flex gap-1">
            <input autoFocus value={name} onChange={(e) => setName(e.target.value)}
              className="min-w-0 flex-1 bg-bg border border-white/15 rounded px-1 text-sm" />
            <button type="submit" className="text-xs text-accent">save</button>
          </form>
        ) : (
          <div className="flex items-center justify-between gap-2">
            <Link to={`/library?people=${p.id}`} className="truncate text-sm hover:text-accent">{p.name}</Link>
            <button type="button" onClick={() => { setName(p.name); setEditing(true); }}
              className="text-xs opacity-60 hover:opacity-100" aria-label={`Rename ${p.name}`}>rename</button>
          </div>
        )}
        <p className="text-xs opacity-50">{p.face_count} faces</p>
      </div>
    </div>
  );
}

export function People() {
  const { data, isLoading } = useQuery({ queryKey: qk.people, queryFn: fetchPeople });
  if (isLoading) return <div className="opacity-60">Loading…</div>;
  const people = data?.items ?? [];
  if (people.length === 0) {
    return <EmptyState title="No people yet"
      hint="Once videos are scanned, recognized faces are grouped here for naming." />;
  }
  return (
    <div data-testid="people" className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-3">
      {people.map((p) => <PersonCard key={p.id} p={p} />)}
    </div>
  );
}
```

- [ ] **Step 4: Wire the route** — in `frontend/src/app/router.tsx`, replace the `PeopleStub` import/usage with the real screen: add `import { People } from "./People";` and change the `people` route element to `<People />` (delete the `PeopleStub` function).

- [ ] **Step 5: Run** — `npx vitest run src/app/__tests__/People.test.tsx` PASS; `npx tsc --noEmit` clean.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/app/People.tsx frontend/src/app/__tests__/People.test.tsx frontend/src/app/router.tsx
git commit -m "feat(fe): People screen (avatars, face counts, rename, jump to videos)"
```

---

## Task 6: Settings / Sources screen

**Files:** Create `frontend/src/app/Settings.tsx`, `frontend/src/app/__tests__/Settings.test.tsx`; Modify `frontend/src/lib/api/client.ts`, `frontend/src/mocks/handlers.ts`, `frontend/src/app/router.tsx`, `frontend/src/app/Shell.tsx`

- [ ] **Step 1: Add source fetchers to `client.ts`** (append):

```typescript
export interface SourceItem { id: number; label: string; root_path: string; type: string; status: string; }

export function fetchSources() {
  return apiGet<{ items: SourceItem[] }>("/sources");
}
export function addSource(sub_path: string, label: string) {
  return apiPost<SourceItem>("/sources", { sub_path, label });
}
export function scanSource(id: number) {
  return apiPost<{ queued: boolean }>(`/sources/${id}/scan`);
}
export const qkSources = ["sources"] as const;
```

- [ ] **Step 2: Add MSW handlers** — in `handlers.ts`:

```typescript
  http.get("/api/sources", () =>
    HttpResponse.json({ ok: true, data: { items: [
      { id: 1, label: "Home videos", root_path: "/media/home", type: "local", status: "ready" },
    ] } })),
  http.post("/api/sources", async ({ request }) => {
    const b = (await request.json()) as { sub_path: string; label: string };
    return HttpResponse.json({ ok: true, data: { id: 2, label: b.label, root_path: `/media/${b.sub_path}`,
      type: "local", status: "pending" } });
  }),
  http.post("/api/sources/:id/scan", () =>
    HttpResponse.json({ ok: true, data: { queued: true } })),
```

- [ ] **Step 3: Write the test** — `frontend/src/app/__tests__/Settings.test.tsx`:

```typescript
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { Settings } from "../Settings";

function renderSettings() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><Settings /></QueryClientProvider>);
}

test("lists sources and can add one", async () => {
  let added: unknown = null;
  server.use(http.post("/api/sources", async ({ request }) => {
    added = await request.json();
    return HttpResponse.json({ ok: true, data: { id: 2, label: "Trips", root_path: "/media/trips",
      type: "local", status: "pending" } });
  }));
  renderSettings();
  expect(await screen.findByText("Home videos")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText(/folder/i), { target: { value: "trips" } });
  fireEvent.change(screen.getByLabelText(/label/i), { target: { value: "Trips" } });
  fireEvent.click(screen.getByRole("button", { name: /add source/i }));
  await waitFor(() => expect(added).toEqual({ sub_path: "trips", label: "Trips" }));
});

test("scan button enqueues a scan", async () => {
  let scanned = false;
  server.use(http.post("/api/sources/1/scan", () => { scanned = true;
    return HttpResponse.json({ ok: true, data: { queued: true } }); }));
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: /scan/i }));
  await waitFor(() => expect(scanned).toBe(true));
});
```

- [ ] **Step 4: Implement** — `frontend/src/app/Settings.tsx`:

```typescript
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { addSource, fetchSources, qkSources, scanSource } from "../lib/api/client";

export function Settings() {
  const qc = useQueryClient();
  const { data } = useQuery({ queryKey: qkSources, queryFn: fetchSources });
  const [subPath, setSubPath] = useState("");
  const [label, setLabel] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const add = useMutation({
    mutationFn: () => addSource(subPath, label),
    onSuccess: () => { setSubPath(""); setLabel(""); setErr(null);
      void qc.invalidateQueries({ queryKey: qkSources }); },
    onError: (e: Error) => setErr(e.message),
  });
  const scan = useMutation({ mutationFn: (id: number) => scanSource(id) });

  const sources = data?.items ?? [];
  return (
    <div className="max-w-2xl space-y-6">
      <section>
        <h1 className="text-xl font-bold mb-3">Sources</h1>
        <ul className="space-y-2">
          {sources.map((s) => (
            <li key={s.id} className="flex items-center justify-between bg-surface rounded p-3">
              <div>
                <p className="font-medium">{s.label}</p>
                <p className="text-xs opacity-60">{s.root_path} · {s.status}</p>
              </div>
              <button type="button" onClick={() => scan.mutate(s.id)}
                className="px-3 py-1 text-sm bg-bg border border-white/15 rounded hover:ring-1 hover:ring-accent">
                Scan
              </button>
            </li>
          ))}
          {sources.length === 0 && <li className="opacity-60 text-sm">No sources yet.</li>}
        </ul>
      </section>

      <section>
        <h2 className="font-semibold mb-2">Add a source</h2>
        <form onSubmit={(e) => { e.preventDefault(); add.mutate(); }} className="space-y-2">
          <label className="block text-sm">Folder (under the configured media roots)
            <input value={subPath} onChange={(e) => setSubPath(e.target.value)}
              className="mt-1 w-full bg-bg border border-white/15 rounded px-2 py-1" placeholder="home/2024" />
          </label>
          <label className="block text-sm">Label
            <input value={label} onChange={(e) => setLabel(e.target.value)}
              className="mt-1 w-full bg-bg border border-white/15 rounded px-2 py-1" placeholder="Home videos" />
          </label>
          {err && <p className="text-sm text-red-400">{err}</p>}
          <button type="submit" disabled={add.isPending || !subPath || !label}
            className="px-4 py-2 bg-accent text-black rounded disabled:opacity-40">Add source</button>
        </form>
      </section>
    </div>
  );
}
```

- [ ] **Step 5: Wire the route + nav** — in `router.tsx` add `import { Settings } from "./Settings";` and a child route `{ path: "settings", element: <Settings /> }`. In `Shell.tsx` add a `<NavLink to="/settings" className={link}>Settings</NavLink>` after People.

- [ ] **Step 6: Run** — `npx vitest run src/app/__tests__/Settings.test.tsx` PASS; `npx tsc --noEmit` clean; `npm run build` succeeds.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/app/Settings.tsx frontend/src/app/__tests__/Settings.test.tsx frontend/src/lib/api/client.ts frontend/src/mocks/handlers.ts frontend/src/app/router.tsx frontend/src/app/Shell.tsx
git commit -m "feat(fe): Settings/Sources screen (list, add, scan)"
```

---

## Task 7: Live jobs indicator

**Files:** Create `frontend/src/components/JobsIndicator.tsx`, `frontend/src/components/__tests__/JobsIndicator.test.tsx`; Modify `frontend/src/app/Shell.tsx`

- [ ] **Step 1: Write the test** — `frontend/src/components/__tests__/JobsIndicator.test.tsx`:

```typescript
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { JobsIndicator } from "../JobsIndicator";

function renderInd() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><JobsIndicator /></QueryClientProvider>);
}

test("shows active work when queued/running > 0", async () => {
  server.use(http.get("/api/jobs/summary", () =>
    HttpResponse.json({ ok: true, data: { totals: { queued: 2, running: 1, done: 5, failed: 0 }, jobs: [] } })));
  renderInd();
  expect(await screen.findByText(/3 processing/i)).toBeInTheDocument();
});

test("shows idle when nothing queued/running", async () => {
  server.use(http.get("/api/jobs/summary", () =>
    HttpResponse.json({ ok: true, data: { totals: { queued: 0, running: 0, done: 9, failed: 0 }, jobs: [] } })));
  renderInd();
  expect(await screen.findByText(/idle/i)).toBeInTheDocument();
});
```

- [ ] **Step 2: Run** — FAIL.

- [ ] **Step 3: Implement** — `frontend/src/components/JobsIndicator.tsx`:

```typescript
import { useQuery } from "@tanstack/react-query";
import { apiGet, queryKeys } from "../lib/api/client";

interface Summary { totals: { queued: number; running: number; done: number; failed: number }; }

export function JobsIndicator() {
  const { data } = useQuery({
    queryKey: queryKeys.jobsSummary,
    queryFn: () => apiGet<Summary>("/jobs/summary"),
    refetchInterval: 3000, // live poll (jobs summary only)
  });
  const t = data?.totals;
  const active = (t?.queued ?? 0) + (t?.running ?? 0);
  return (
    <span data-testid="jobs-indicator" className="ml-auto text-xs px-2 py-1 rounded bg-surface">
      {active > 0
        ? <span className="text-accent">● {active} processing</span>
        : <span className="opacity-50">● idle</span>}
      {t && t.failed > 0 && <span className="ml-2 text-red-400">{t.failed} failed</span>}
    </span>
  );
}
```

- [ ] **Step 4: Mount it** — in `Shell.tsx`, add `import { JobsIndicator } from "../components/JobsIndicator";` and place `<JobsIndicator />` at the end of the `<nav>`'s parent `<header>` (so it sits on the right via `ml-auto`).

- [ ] **Step 5: Run** — `npx vitest run src/components/__tests__/JobsIndicator.test.tsx` PASS; full `npx vitest run`; `npx tsc --noEmit`; `npm run build`.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/JobsIndicator.tsx frontend/src/components/__tests__/JobsIndicator.test.tsx frontend/src/app/Shell.tsx
git commit -m "feat(fe): live jobs indicator (polls /jobs/summary every 3s)"
```

---

## Task 8: Update handoff doc

**Files:** Modify `docs/superpowers/plans/phase-0-handoff.md`

- [ ] **Step 1:** Add a "Plan 5a delivered" note under the frontend section: review/people API additions (`/clusters/{cid}/faces`, review `sample_crops`, people `cover_crop_sha`, `POST /people/{id}/rename`); People screen (avatars/rename/jump-to-videos); Settings/Sources (list/add/scan); live JobsIndicator (3s poll). Carry-forward: Face Review UI is Plan 5b (consumes `/clusters/review` + `/clusters/{cid}/faces` + the Plan-2c action endpoints + undo); person-level merge/delete not built (cluster-level merge is in 5b); jobs indicator shows totals only (`/jobs/summary` returns no per-job list); `409 cluster_superseded` is surfaced as a refetch in 5b (the error envelope still can't embed `current`).

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/plans/phase-0-handoff.md
git commit -m "docs: mark Plan 5a (people/sources/jobs + review API) delivered"
```

---

## Self-Review

**Spec coverage (5-screen MVP — People, Settings/Sources; + plumbing for Face Review):**
- People screen (avatars via crops, face counts, rename, jump to a person's videos) → Task 5 ✓
- Settings/Sources (list, add by sub_path+label, scan, status) → Task 6 ✓
- Live jobs indicator (2–5s poll of `/jobs/summary`) → Task 7 ✓
- Backend plumbing for Face Review (cluster faces, review sample crops, cover crop, rename) → Tasks 1–3 ✓
- Typed FE API layer + MSW for all of it → Task 4 ✓

**Deliberate scoping (documented):** the Face Review UI (review queue, name/merge/split/eject/bulk-assign/undo, the naming Combobox) is **Plan 5b**. Person-level merge/delete deferred. Jobs indicator is totals-only. No shadcn/ui (lightweight components).

**Placeholder scan:** all endpoints + components have complete code + tests. No TODOs.

**Type consistency:** `Person` gains `cover_crop_sha:string|null` (backend `/people` + MSW + People screen all aligned). `ClusterReviewItem`/`ClusterFace` match the backend JSON. Fetchers `fetchReviewQueue/fetchClusterFaces/renamePerson/fetchSources/addSource/scanSource` + keys `qkReview`/`qkSources` used consistently. `artifactUrl("crops", sha)` reused for avatars. Routes add real `People` + `Settings`; `Shell` adds the Settings link + `<JobsIndicator/>`. Backend `cluster_faces`/`_sample_crops`/`rename_person` signatures match the tests.
