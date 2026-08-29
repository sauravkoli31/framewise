# Framewise — Plan 6: Integration & Hardening

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prove the whole product works end-to-end and make it deployable. Three workstreams: (A) **golden-path tests** — a backend integration test that drives the REAL pipeline (scan → probe → sample → detect → embed → cluster → name → filter → stream) on face-containing clips, plus a seeded Playwright UI golden path (Review → name → Library filter → play); (B) **deploy hardening** — migrate-on-start, worker healthcheck, configurable SPA dir, reverse-proxy docs; (C) **frontend polish** — responsive grid, infinite scroll, lint cleanup, query-key consolidation, toast auto-dismiss. (Optional password auth is explicitly OUT of scope for this plan.)

**Architecture:** The backend golden-path test reuses the in-process worker driver (`worker.loop.run_once`) like `test_pipeline_integration.py`, but feeds clips made from the public-domain `fixtures/faces/*.jpg` so real faces are detected and clustered. The Playwright golden path seeds a processed library (real mp4 + crop artifacts) via a small Python seed script in the orchestration, then drives the UI. Deploy hardening adds a Docker entrypoint that runs `alembic upgrade head` before exec'ing the process. Frontend polish is incremental on the Plan-4/5 components.

**Tech Stack:** Backend: pytest + ffmpeg + insightface (already used). Frontend: React 19 + TanStack Query (`useInfiniteQuery`) + a `ResizeObserver`. Docker: a shell entrypoint. No new deps.

**Prerequisites:** Plans 0–5b merged. `make phase0` green. ffmpeg on PATH and the `buffalo_l` model cached at `~/.insightface/models/buffalo_l/` (the existing real-data face test already requires it).

---

## File Structure

```
backend/tests/conftest.py                 # MODIFY: add a `face_clip` fixture (clip from a PD face jpg)
backend/tests/test_golden_path.py         # CREATE: real pipeline → cluster → name → filter → stream
backend/framewise/api/app.py              # MODIFY: FRAMEWISE_STATIC_DIR override for the SPA dir
docker/entrypoint.sh                       # CREATE: alembic upgrade head; exec "$@"
docker/Dockerfile                          # MODIFY: copy entrypoint, ENTRYPOINT
docker/docker-compose.yml                  # MODIFY: worker healthcheck + mem/cpu limits
scripts/seed_golden.py                     # CREATE: seed a processed library for the UI e2e
scripts/run_golden_path.sh                 # CREATE: orchestrate seed + api + Playwright golden path
frontend/e2e/golden_path.spec.ts          # CREATE: Review → name → Library filter → play
frontend/src/components/VirtualGrid.tsx    # MODIFY: responsive columns (ResizeObserver)
frontend/src/app/Library.tsx              # MODIFY: useInfiniteQuery (append, not replace)
frontend/src/app/router.tsx               # MODIFY: split route CONFIG out (lint: react-refresh)
frontend/src/app/routes.tsx               # CREATE: the routes array (config-only module)
frontend/src/components/Toast.tsx          # MODIFY: auto-dismiss timer
Makefile                                   # MODIFY: `make golden` target
docs/...handoff.md                         # MODIFY
```

---

# Group A — Golden path

## Task 1: `face_clip` fixture + backend golden-path integration test

**Files:** Modify `backend/tests/conftest.py`; Create `backend/tests/test_golden_path.py`

- [ ] **Step 1: Add a `face_clip` fixture** to `backend/tests/conftest.py` (after the existing `video_clip` fixture). It loops a public-domain face jpg into a short H.264 mp4 so the real detector finds a face on sampled frames:

```python
import shutil as _shutil
from pathlib import Path as _Path

@pytest.fixture
def face_clip(tmp_path):
    """Make a short H.264 clip whose frames contain a real (public-domain) face,
    so the detect/embed/cluster pipeline has something to find. Skips if ffmpeg
    or the fixture faces are unavailable."""
    ffmpeg = _shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("ffmpeg not on PATH")
    faces_dir = _Path(__file__).resolve().parents[2] / "fixtures" / "faces"

    def _make(face_file: str, out_name: str, seconds: int = 3) -> _Path:
        src = faces_dir / face_file
        if not src.exists():
            pytest.skip(f"fixture face missing: {src}")
        out = tmp_path / out_name
        import subprocess
        subprocess.run(
            [ffmpeg, "-y", "-loop", "1", "-i", str(src),
             "-t", str(seconds), "-r", "10", "-vf", "scale=480:480:force_original_aspect_ratio=increase,crop=480:480",
             "-pix_fmt", "yuv420p", "-c:v", "libx264", str(out)],
            check=True, capture_output=True)
        return out

    return _make
```

- [ ] **Step 2: Write the test** — `backend/tests/test_golden_path.py`:

```python
"""Golden path: a folder of face videos indexes, clusters into people, and a
named person filters the library — the whole product in one test."""
from sqlalchemy import select, func
from fastapi.testclient import TestClient

from framewise.api.app import create_app
from framewise.api.deps import get_engine
from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, Face, FaceCluster, Person
from framewise.contracts.enums import JobType, VideoStatus
from framewise.jobs import queue as q
from framewise.worker.loop import run_once
import framewise.media.handlers as H
import framewise.faces.handlers  # noqa: F401  (registers DETECT_FACES/EMBED/RECLUSTER)


def _drain(eng, limit=2000):
    with eng.connect() as conn:
        for _ in range(limit):
            if not run_once(conn, "w1"):
                break


def test_golden_path_scan_cluster_name_filter(tmp_path, face_clip, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setattr(H, "DATA_DIR", data)
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(data))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "lib"))
    eng = make_engine(f"retired embedded database:///{tmp_path/'db.retired embedded database'}")
    Base.metadata.create_all(eng)
    Session = make_session_factory(eng)

    srcdir = tmp_path / "lib"; srcdir.mkdir()
    # two clips of person A, one of person B -> A clusters (>= min_cluster_size)
    for face, name in [("personA_1.jpg", "a1.mp4"), ("personA_2.jpg", "a2.mp4"),
                       ("personB_1.jpg", "b1.mp4")]:
        clip = face_clip(face, name)
        clip.rename(srcdir / name)

    with Session() as s:
        src = Source(label="lib", root_path=str(srcdir)); s.add(src); s.flush()
        q.enqueue(s, JobType.SCAN_SOURCE, {"source_id": src.id}); s.commit()
    _drain(eng)

    with Session() as s:
        vids = list(s.scalars(select(Video)))
        assert len(vids) == 3 and all(v.status == VideoStatus.READY.value for v in vids)
        # the real detector found and embedded faces
        n_faces = s.scalar(select(func.count()).select_from(Face))
        assert n_faces >= 3
        assert s.scalar(select(func.count()).select_from(Face).where(Face.embedding.is_not(None))) >= 3
        # clustering produced at least one group
        clusters = list(s.scalars(select(FaceCluster)))
        assert len(clusters) >= 1
        # pick the largest cluster and remember which videos its faces came from
        biggest = max(clusters, key=lambda c: c.size)
        vids_in_cluster = set(s.scalars(
            select(Face.video_id).where(Face.cluster_id == biggest.id)))
        cid, cver = biggest.id, biggest.version

    # name it through the real API
    monkeypatch.setenv("FRAMEWISE_ALLOWED_ORIGINS", "http://localhost")
    get_engine.cache_clear()
    # point the API at the SAME db the worker used
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(data))
    client = TestClient(create_app(serve_spa=False), base_url="http://localhost",
                        raise_server_exceptions=False)
    # the API engine is cache-cleared and rebuilt from FRAMEWISE_DATA_DIR -> same file
    named = client.post(f"/api/clusters/{cid}/name",
                        json={"version": cver, "name": "Astro"},
                        headers={"origin": "http://localhost"})
    assert named.status_code == 200, named.text
    pid = named.json()["data"]["person_id"]

    # the person now filters the library to exactly the videos that contain them
    listed = client.get(f"/api/videos?people={pid}").json()["data"]["items"]
    listed_ids = {v["id"] for v in listed}
    assert listed_ids == vids_in_cluster and len(listed_ids) >= 1

    # and those videos stream with range support
    one = next(iter(listed_ids))
    part = client.get(f"/api/videos/{one}/stream", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206
    get_engine.cache_clear()
```
NOTE: this loads insightface (slow, ~10–30s) — acceptable, the suite already loads it for `test_faces_recluster_realdata`. The API and the in-process worker must hit the SAME retired embedded database file: the worker uses `make_engine(.../db.retired embedded database)` directly; the API builds its engine from `FRAMEWISE_DATA_DIR/framewise.db`. To keep them identical, the test sets `FRAMEWISE_DATA_DIR` and uses `tmp_path/'db.retired embedded database'` — **align the worker engine path to `data/framewise.db`** by creating the worker engine as `make_engine(f"retired embedded database:///{data}/framewise.db")` and `mkdir` data first; update the test so both point at `data/framewise.db` (adjust the two `make_engine`/`FRAMEWISE_DATA_DIR` lines to agree). Verify by asserting `named.status_code == 200`.

- [ ] **Step 3: Run** — `cd backend && . .venv/bin/activate && pytest tests/test_golden_path.py -v --tb=short`. Expected PASS (or SKIP if ffmpeg/model absent — must PASS in the dev/CI env that has them). If clustering yields 0 clusters, increase clip length/sampling (more frames → more faces per identity ≥ the HDBSCAN min).

- [ ] **Step 4: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add backend/tests/conftest.py backend/tests/test_golden_path.py
git commit -m "test(golden): real pipeline -> cluster -> name -> filter -> stream integration test"
```

---

## Task 2: Seeded Playwright UI golden path

**Files:** Create `scripts/seed_golden.py`, `scripts/run_golden_path.sh`, `frontend/e2e/golden_path.spec.ts`; Modify `Makefile`

- [ ] **Step 1: Seed script** — `scripts/seed_golden.py` (writes a real streamable mp4 + crop artifacts, inserts a ready video with an unreviewed face cluster so the UI golden path is deterministic and fast — no insightface):

```python
"""Seed a processed library for the UI golden-path e2e: one ready+playable video
under the source root, one unreviewed face cluster with two real crop artifacts.
Fast + deterministic (no model)."""
import os
import subprocess
import sys
from pathlib import Path

from framewise.db.session import make_engine, make_session_factory
from framewise.db.models import Base, Source, Video, DetectionFrame, Face, FaceCluster
from framewise.contracts.paths import ArtifactKind
from framewise.media.artifacts import save_image_bytes

DATA = Path(os.environ["FRAMEWISE_DATA_DIR"])
ROOT = Path(os.environ["FRAMEWISE_SOURCE_ROOTS"].split(":")[0])

# 1x1 jpeg bytes (valid enough for an <img>)
_JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb004300080606070605080707"
    "07090908"  # truncated header...
)

def _mp4(path: Path):
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i",
                    "testsrc=duration=2:size=320x240:rate=10",
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", str(path)],
                   check=True, capture_output=True)

def main():
    DATA.mkdir(parents=True, exist_ok=True); ROOT.mkdir(parents=True, exist_ok=True)
    eng = make_engine(f"retired embedded database:///{DATA}/framewise.db"); Base.metadata.create_all(eng)
    Session = make_session_factory(eng)
    vpath = ROOT / "golden.mp4"; _mp4(vpath)
    # write two crop artifacts so the Review face grid renders
    import io
    from PIL import Image
    def crop_bytes(color):
        b = io.BytesIO(); Image.new("RGB", (64, 64), color).save(b, "JPEG"); return b.getvalue()
    sha1 = save_image_bytes(DATA, ArtifactKind.CROP, crop_bytes((200, 80, 80)))
    sha2 = save_image_bytes(DATA, ArtifactKind.CROP, crop_bytes((80, 80, 200)))
    with Session() as s:
        src = Source(label="Golden", root_path=str(ROOT)); s.add(src); s.flush()
        v = Video(source_id=src.id, abs_path=str(vpath), content_hash="golden",
                  filename="golden.mp4", status="ready", playable=True, duration=2.0,
                  video_codec="h264", container="mp4"); s.add(v); s.flush()
        fr = DetectionFrame(video_id=v.id, ts_seconds=1, image_sha="z"*64); s.add(fr); s.flush()
        c = FaceCluster(size=2, status="unreviewed", version=1); s.add(c); s.flush()
        for i, sha in enumerate((sha1, sha2)):
            s.add(Face(video_id=v.id, frame_id=fr.id, det_index=i, bbox="[]", det_score=0.9 - i*0.1,
                       crop_sha=sha, quality_flags=0, aligned=True, cluster_id=c.id))
        s.commit()
    print("seeded golden library", flush=True)

if __name__ == "__main__":
    sys.exit(main())
```
(If the truncated `_JPEG` constant is unused, delete it — the script uses Pillow to make valid crops. Pillow is a dev dependency already used by `fixtures/gen_faces.py`.)

- [ ] **Step 2: Orchestration** — `scripts/run_golden_path.sh` (mirror `run_skeleton.sh`, but seed first and run only the golden spec; no worker needed — data is pre-seeded):

```bash
#!/usr/bin/env bash
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
export FRAMEWISE_DATA_DIR="$(mktemp -d)/data"
export FRAMEWISE_SOURCE_ROOTS="$(mktemp -d)/media"
export FRAMEWISE_ALLOWED_ORIGINS="http://127.0.0.1:8000,http://localhost:8000"

echo "==> Building SPA..."; (cd "$REPO/frontend" && npm run build)
echo "==> Migrating + seeding..."
(cd "$REPO/backend" && . .venv/bin/activate \
  && alembic -x "url=retired embedded database:///$FRAMEWISE_DATA_DIR/framewise.db" upgrade head \
  && python "$REPO/scripts/seed_golden.py")

echo "==> Starting API..."
(cd "$REPO/backend" && . .venv/bin/activate && exec uvicorn framewise.api.app:create_app \
  --factory --host 127.0.0.1 --port 8000) &
API_PID=$!
trap 'kill "$API_PID" 2>/dev/null || true; wait "$API_PID" 2>/dev/null || true' EXIT

echo "==> Waiting for API..."
for _ in $(seq 1 20); do
  curl -sf -H "Host: 127.0.0.1" "http://127.0.0.1:8000/api/health" >/dev/null 2>&1 && break
  sleep 1
done

echo "==> Playwright golden path..."
set +e; (cd "$REPO/frontend" && npx playwright test golden_path); CODE=$?; set -e
exit $CODE
```

- [ ] **Step 3: The spec** — `frontend/e2e/golden_path.spec.ts`:

```typescript
import { test, expect } from "@playwright/test";

test("golden path: review → name → filter → play", async ({ page }) => {
  // 1. Review the seeded cluster and name it
  await page.goto("/review");
  await expect(page.getByTestId("face-grid")).toBeVisible();
  await page.getByRole("combobox").fill("Astro");
  await page.getByText(/create .*astro/i).click();
  await expect(page.getByRole("status")).toBeVisible(); // undo toast

  // 2. The person now exists; filter the Library by them
  await page.goto("/people");
  await expect(page.getByText("Astro")).toBeVisible();
  await page.getByText("Astro").click();               // -> /library?people=<id>
  await expect(page).toHaveURL(/\/library\?people=/);
  await expect(page.getByText("golden.mp4")).toBeVisible();

  // 3. Open it and confirm the player points at the stream
  await page.getByText("golden.mp4").click();
  const video = page.getByTestId("player-video");
  await expect(video).toHaveAttribute("src", /\/api\/videos\/\d+\/stream/);
});
```
NOTE: the people chip click navigates to `/library?people=ID`; if the People card links the avatar and the name separately, click the name link. Adjust the selector to whatever the People screen renders (the name is a link to `/library?people=ID`).

- [ ] **Step 4: Makefile target** — add to `Makefile`:

```makefile
golden:
	bash scripts/run_golden_path.sh
```
(Add `golden` to `.PHONY`. Do NOT add it to `phase0` — it's a separate, heavier capstone; `phase0`'s `test-e2e` keeps the fast skeleton smoke.)

- [ ] **Step 5: Run** — `make golden`. Expected: the spec passes (SPA served, seeded cluster named, person filters the library, player has the stream src). Debug selectors against the real People/Review markup if needed.

- [ ] **Step 6: Commit**

```bash
git add scripts/seed_golden.py scripts/run_golden_path.sh frontend/e2e/golden_path.spec.ts Makefile
git commit -m "test(golden): seeded Playwright UI golden path (review->name->filter->play) + make golden"
```

---

# Group B — Deploy hardening

## Task 3: Migrate-on-start entrypoint

**Files:** Create `docker/entrypoint.sh`; Modify `docker/Dockerfile`

- [ ] **Step 1: Entrypoint** — `docker/entrypoint.sh`:

```bash
#!/usr/bin/env sh
set -e
# Run migrations to head before starting any process (api or worker). Idempotent.
alembic -x "url=retired embedded database:///${FRAMEWISE_DATA_DIR:-/data}/framewise.db" upgrade head
exec "$@"
```

- [ ] **Step 2: Wire it into the Dockerfile** — in `docker/Dockerfile`, after installing the backend and before `USER appuser`, copy the entrypoint and make it executable; the package's `alembic.ini` must be on the workdir. Add:

```dockerfile
# Migrate-on-start: run alembic upgrade head, then exec the given command.
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN chmod +x /usr/local/bin/entrypoint.sh
WORKDIR /app/backend
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
```
(`alembic` resolves config from `/app/backend/alembic.ini`; the backend source was copied to `/app/backend`. Keep the existing `CMD [...uvicorn...]` — it becomes the arg to the entrypoint.)

- [ ] **Step 3: Verify the image builds + migrates** — `docker build -f docker/Dockerfile -t framewise:hardening ..` from repo root, then a smoke run that confirms migrations run and the DB has tables:

```bash
docker run --rm -e FRAMEWISE_DATA_DIR=/data -v "$(mktemp -d):/data" framewise:hardening \
  python -c "from sqlalchemy import create_engine, inspect; print('action_log' in inspect(create_engine('retired embedded database:////data/framewise.db')).get_table_names())"
```
Expected output `True` (entrypoint ran migrations before the command). If the existing `scripts/docker_smoke.sh` checks `/api/health`, ensure it still passes (the entrypoint adds latency but starts the same server).

- [ ] **Step 4: Commit**

```bash
git add docker/entrypoint.sh docker/Dockerfile
git commit -m "feat(docker): migrate-on-start entrypoint (alembic upgrade head before exec)"
```

---

## Task 4: Worker healthcheck + resource limits + SPA dir override

**Files:** Modify `docker/docker-compose.yml`, `backend/framewise/api/app.py`; Create `backend/tests/test_static_dir_override.py`

- [ ] **Step 1: SPA dir override** — in `backend/framewise/api/app.py`, change the dist resolution to honor `FRAMEWISE_STATIC_DIR`:

```python
    import os
    static_override = os.environ.get("FRAMEWISE_STATIC_DIR")
    dist = Path(static_override) if static_override else Path(__file__).resolve().parents[3] / "frontend" / "dist"
    if serve_spa and dist.exists():
        from fastapi.staticfiles import StaticFiles
        app.mount("/", StaticFiles(directory=dist, html=True), name="spa")
```

- [ ] **Step 2: Test the override** — `backend/tests/test_static_dir_override.py`:

```python
from fastapi.testclient import TestClient
from framewise.api.app import create_app
from framewise.api.deps import get_engine


def test_spa_served_from_static_dir_override(monkeypatch, tmp_path):
    static = tmp_path / "spa"; static.mkdir()
    (static / "index.html").write_text("<!doctype html><title>framewise</title>hi")
    monkeypatch.setenv("FRAMEWISE_STATIC_DIR", str(static))
    monkeypatch.setenv("FRAMEWISE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FRAMEWISE_SOURCE_ROOTS", str(tmp_path / "m")); (tmp_path / "m").mkdir()
    get_engine.cache_clear()
    client = TestClient(create_app(serve_spa=True), base_url="http://localhost",
                        raise_server_exceptions=False)
    r = client.get("/")
    assert r.status_code == 200 and "framewise" in r.text
    get_engine.cache_clear()
```

- [ ] **Step 3: Worker healthcheck + limits** — in `docker/docker-compose.yml`, add to the `worker` service a healthcheck (the worker has no HTTP port; check the process/DB heartbeat) and resource limits; add limits to `api` too:

```yaml
    # under worker:
    healthcheck:
      test: ["CMD", "python", "-c", "import retired embedded database3,os,sys; sys.exit(0 if os.path.exists(os.environ.get('FRAMEWISE_DATA_DIR','/data')+'/framewise.db') else 1)"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 20s
    mem_limit: 2g
    cpus: 2.0
```
And under `api:` add `mem_limit: 1g` and `cpus: 1.0`. (The worker check is intentionally shallow — it confirms the DB file exists, i.e. the entrypoint migrated and the worker booted; a deeper liveness probe would need a worker heartbeat row, noted as carry-forward.)

- [ ] **Step 4: Run** — `pytest tests/test_static_dir_override.py -v` PASS; `docker compose -f docker/docker-compose.yml config` validates the YAML.

- [ ] **Step 5: Commit**

```bash
git add backend/framewise/api/app.py backend/tests/test_static_dir_override.py docker/docker-compose.yml
git commit -m "feat(deploy): FRAMEWISE_STATIC_DIR override + worker healthcheck + resource limits"
```

---

# Group C — Frontend polish

## Task 5: Responsive VirtualGrid columns

**Files:** Modify `frontend/src/components/VirtualGrid.tsx`, `frontend/src/app/Library.tsx`; Modify `frontend/src/components/__tests__/VirtualGrid.test.tsx`

- [ ] **Step 1: Make columns responsive** — change `VirtualGrid` to accept an optional `minColWidth` and measure its container with a `ResizeObserver`, deriving `columns` (falling back to the `columns` prop when measurement is unavailable, e.g. jsdom):

```typescript
import { useEffect, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import type { ReactNode } from "react";

export function VirtualGrid<T>({ items, columns, minColWidth, rowHeight, gap = 12, renderItem }: {
  items: T[]; columns: number; minColWidth?: number; rowHeight: number; gap?: number;
  renderItem: (item: T, index: number) => ReactNode;
}) {
  const parentRef = useRef<HTMLDivElement>(null);
  const [cols, setCols] = useState(columns);

  useEffect(() => {
    const el = parentRef.current;
    if (!el || !minColWidth || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      const w = el.clientWidth;
      if (w > 0) setCols(Math.max(1, Math.floor((w + gap) / (minColWidth + gap))));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [minColWidth, gap]);

  const rowCount = Math.ceil(items.length / cols);
  const v = useVirtualizer({
    count: rowCount, getScrollElement: () => parentRef.current,
    estimateSize: () => rowHeight + gap, overscan: 4,
  });
  const virtualItems = v.getVirtualItems();
  const isTest = import.meta.env.MODE === "test";
  const rowsToRender = isTest && virtualItems.length === 0 && rowCount > 0
    ? Array.from({ length: rowCount }, (_, i) => ({ key: i, index: i, start: i * (rowHeight + gap) }))
    : virtualItems;

  return (
    <div ref={parentRef} data-testid="virtual-grid" style={{ height: "100%", overflow: "auto" }}>
      <div style={{ height: v.getTotalSize() || rowCount * (rowHeight + gap), position: "relative" }}>
        {rowsToRender.map((row) => {
          const start = row.index * cols;
          const cells = items.slice(start, start + cols);
          return (
            <div key={row.key} data-grid-row
              style={{ position: "absolute", top: 0, left: 0, width: "100%",
                       transform: `translateY(${row.start}px)`, display: "grid",
                       gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gap }}>
              {cells.map((item, i) => <div key={start + i}>{renderItem(item, start + i)}</div>)}
            </div>
          );
        })}
      </div>
    </div>
  );
}
```
The existing tests pass `columns` only (no `minColWidth`), so `cols` stays at the prop value in jsdom — they remain green. In `Library.tsx`, pass `minColWidth={180}` to opt into responsiveness.

- [ ] **Step 2: Add a test** — append to `VirtualGrid.test.tsx`:

```typescript
test("falls back to the columns prop when minColWidth measurement is unavailable", () => {
  const items = Array.from({ length: 12 }, (_, i) => i);
  render(<VirtualGrid items={items} columns={3} minColWidth={200} rowHeight={100}
    renderItem={(n) => <div data-testid="cell">{n}</div>} />);
  // jsdom has no layout, so it falls back to columns=3 and still renders content
  expect(screen.getAllByTestId("cell").length).toBeGreaterThan(0);
});
```

- [ ] **Step 3: Run** — `npx vitest run src/components/__tests__/VirtualGrid.test.tsx` PASS; `npx tsc --noEmit`.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/components/VirtualGrid.tsx frontend/src/app/Library.tsx frontend/src/components/__tests__/VirtualGrid.test.tsx
git commit -m "feat(fe): responsive VirtualGrid columns (ResizeObserver + minColWidth)"
```

---

## Task 6: Library infinite scroll (append, not replace)

**Files:** Modify `frontend/src/app/Library.tsx`, `frontend/src/app/__tests__/Library.test.tsx`

- [ ] **Step 1: Switch to `useInfiniteQuery`** — replace the `useQuery` + `cursor` state in `Library.tsx` with:

```typescript
import { useInfiniteQuery } from "@tanstack/react-query";
// ...
  const { data, isLoading, fetchNextPage, hasNextPage, isFetchingNextPage } = useInfiniteQuery({
    queryKey: qk.videos(people.join(","), match),
    queryFn: ({ pageParam }) => fetchVideos({ people, match, cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
  const items = data?.pages.flatMap((p) => p.items) ?? [];
```
Replace the "Load more" button's `onClick` with `() => fetchNextPage()` and its `disabled` with `isFetchingNextPage`, and render it only when `hasNextPage`. Remove the now-unused `useState` cursor. `applyFilter` no longer needs `setCursor` (the query key change refetches from page 1).

- [ ] **Step 2: Update/extend the test** — the existing Library tests use a single-page MSW handler (`next_cursor:null`), so they still pass (one page, no "Load more"). Add an append test to `Library.test.tsx`:

```typescript
test("Load more appends the next page", async () => {
  let call = 0;
  server.use(http.get("/api/videos", () => {
    call += 1;
    return call === 1
      ? HttpResponse.json({ ok: true, data: { items: [{ id: 1, filename: "v1.mp4", thumb_sha: null,
          status: "ready", playable: true, duration: 1 }], next_cursor: "c2" } })
      : HttpResponse.json({ ok: true, data: { items: [{ id: 2, filename: "v2.mp4", thumb_sha: null,
          status: "ready", playable: true, duration: 1 }], next_cursor: null } });
  }));
  renderLib();
  expect(await screen.findByText("v1.mp4")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /load more/i }));
  expect(await screen.findByText("v2.mp4")).toBeInTheDocument();
  expect(screen.getByText("v1.mp4")).toBeInTheDocument(); // page 1 still present (appended)
});
```

- [ ] **Step 3: Run** — `npx vitest run src/app/__tests__/Library.test.tsx` PASS; `npx tsc --noEmit`; `npm run build`.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/app/Library.tsx frontend/src/app/__tests__/Library.test.tsx
git commit -m "feat(fe): Library infinite scroll (useInfiniteQuery appends pages)"
```

---

## Task 7: Lint cleanup (react-refresh) + queryKeys consolidation + toast auto-dismiss

**Files:** Create `frontend/src/app/routes.tsx`; Modify `frontend/src/app/router.tsx`, `frontend/src/app/__tests__/router.test.tsx`, `frontend/src/components/JobsDrawer.tsx`, `frontend/src/components/Toast.tsx`; Modify the legacy `queryKeys` usage

- [ ] **Step 1: Split route config out** — create `frontend/src/app/routes.tsx` exporting ONLY the `routes` array (config, no component), so `router.tsx` and `routes.tsx` each stop mixing component + non-component exports:

```typescript
import { Shell } from "./Shell";
import { Home } from "./Home";
import { Library } from "./Library";
import { VideoDetail } from "./VideoDetail";
import { People } from "./People";
import { Settings } from "./Settings";
import { Review } from "./Review";

export const routes = [
  {
    path: "/",
    element: <Shell />,
    children: [
      { index: true, element: <Home /> },
      { path: "library", element: <Library /> },
      { path: "library/:id", element: <VideoDetail /> },
      { path: "people", element: <People /> },
      { path: "review", element: <Review /> },
      { path: "settings", element: <Settings /> },
    ],
  },
];
```
Then `router.tsx` becomes config-light — re-export `routes` and build `router`:
```typescript
import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { routes } from "./routes";

export { routes };
export const router = createBrowserRouter(routes);

export function AppRouter() {
  return <RouterProvider router={router} />;
}
```
`router.tsx` still exports `AppRouter` (component) AND `routes`/`router` — to fully satisfy `react-refresh/only-export-components`, move `AppRouter` into `main.tsx` instead: update `main.tsx` to `import { router } from "./app/router"` and render `<RouterProvider router={router} />` directly, and delete `AppRouter` from `router.tsx`. Update any test that imported `AppRouter` (the smoke test) to render `<RouterProvider router={router} />`. The router test imports `routes` — repoint it to `./routes`.

- [ ] **Step 2: JobsDrawer lint** — `react-refresh` flags `JobsDrawer.tsx` exporting the `useJobsDrawer` hook beside components. Since the live `JobsIndicator` (Plan 5a) replaced the drawer's role and the `JobsDrawerProvider/Slot` are unused, REMOVE `JobsDrawer.tsx` and its usage in `Shell.tsx` (Shell no longer needs the provider/slot — JobsIndicator is self-contained), and delete `JobsDrawer.test.tsx`. (Confirm nothing else imports it: `grep -rn JobsDrawer frontend/src`.)

- [ ] **Step 3: Consolidate queryKeys** — remove the legacy `queryKeys` export from `client.ts` and have `JobsIndicator` use a `qk`-style key. Add `qk.jobsSummary = ["jobs","summary"]` and update `JobsIndicator` to use it; delete `export const queryKeys`. Grep to confirm no remaining `queryKeys` references.

- [ ] **Step 4: Toast auto-dismiss** — in `Toast.tsx`, auto-dismiss after a timeout (keep manual dismiss + Undo):

```typescript
import { useEffect } from "react";

export function Toast({ message, onUndo, onDismiss, timeoutMs = 6000 }: {
  message: string; onUndo?: () => void; onDismiss: () => void; timeoutMs?: number;
}) {
  useEffect(() => {
    const t = setTimeout(onDismiss, timeoutMs);
    return () => clearTimeout(t);
  }, [onDismiss, timeoutMs]);
  // ...existing markup...
}
```
The Review tests assert the toast appears synchronously after an action — a 6s timeout doesn't affect them (jsdom fake/real timers won't fire within the test). Verify the Review tests still pass.

- [ ] **Step 5: Run** — full `npx vitest run` (ALL green), `npx tsc --noEmit` (clean), `npm run build` (succeeds), and `npx eslint . 2>&1 | tail -5` — confirm the `react-refresh` errors on `router.tsx`/`JobsDrawer.tsx` are GONE (lint should be clean of those; remaining "Compilation Skipped" warnings on VirtualGrid/VirtualList are acceptable plugin noise).

- [ ] **Step 6: Commit**

```bash
git add frontend/src
git commit -m "chore(fe): split route config (lint), drop unused JobsDrawer, consolidate query keys, toast auto-dismiss"
```

---

## Task 8: Update handoff doc

**Files:** Modify `docs/superpowers/plans/phase-0-handoff.md`

- [ ] **Step 1:** Add a "Plan 6 delivered" note: golden-path backend integration test (real pipeline → cluster → name → filter → stream) + seeded Playwright UI golden path (`make golden`); migrate-on-start entrypoint; `FRAMEWISE_STATIC_DIR`; worker healthcheck + resource limits; responsive grid; Library infinite scroll; lint cleanup (route-config split, JobsDrawer removed, queryKeys consolidated); toast auto-dismiss. Note remaining/explicit non-goals: **optional password auth deferred** (config slot exists, no auth middleware — implement before any non-localhost exposure); worker healthcheck is shallow (DB-file existence, not a heartbeat row); `make golden` is not in `phase0` (heavier capstone, run on demand); `409` envelope still `{code,message}`.

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/plans/phase-0-handoff.md
git commit -m "docs: mark Plan 6 (integration & hardening) delivered"
```

---

## Self-Review

**Spec coverage (the user-chosen Plan-6 scope):**
- Golden-path E2E (capstone) → Task 1 (backend real-pipeline) + Task 2 (seeded Playwright UI) ✓
- Deploy hardening → Task 3 (migrate-on-start) + Task 4 (worker healthcheck, limits, static-dir override) ✓
- Frontend polish → Task 5 (responsive grid) + Task 6 (infinite scroll) + Task 7 (lint cleanup, queryKeys, toast auto-dismiss) ✓

**Deliberate non-goals (documented):** optional password auth (user did not select it); deep worker liveness heartbeat; folding `make golden` into the default DoD gate.

**Placeholder scan:** all tasks have complete code/commands. The only "fill-in" is aligning the golden-path test's worker/API db path (Task 1 Step 2 NOTE) — explicitly called out with the fix. The truncated `_JPEG` constant in `seed_golden.py` is explicitly to be deleted (Pillow makes the crops).

**Type/path consistency:** `face_clip(face_file, out_name)` fixture used by `test_golden_path`; the API + in-process worker both point at `data/framewise.db`. `VirtualGrid` gains optional `minColWidth` (existing callers unaffected; Library opts in). `useInfiniteQuery` keeps `qk.videos(people,match)`. Routes move to `routes.tsx`; `main.tsx` renders `<RouterProvider router={router}>`; smoke + router tests repointed. `queryKeys`→`qk.jobsSummary`. Toast gains optional `timeoutMs`. Docker entrypoint runs `alembic upgrade head` from `/app/backend` then `exec "$@"` (the existing `CMD` uvicorn line).
