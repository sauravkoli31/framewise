# Review Hero Flow + Full shadcn Re-skin Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Review lands on an auto-selected high-res hero portrait per face group (expand to the full review screen on click/Enter), and the whole app is re-skinned onto shadcn/ui + Tailwind v4 with a calm, dark-only aesthetic.

**Architecture:** Four sequential, independently-mergeable stages: (1) Tailwind v4 + shadcn foundation with zero visual change; (2) backend hero selection (det_score × bbox_area + Laplacian sharpness over top-5, cropped from stored 1280px detection frames into a new `HERO` artifact kind, computed eagerly in the recluster job + lazy API fallback); (3) the new two-state Review (landing hero + filmstrip ⇄ expanded review screen) as the design-system pilot; (4) page-by-page sweep.

**Tech Stack:** Tailwind v4 (`@tailwindcss/vite`, CSS-first `@theme`), shadcn/ui (new-york, dark-only, Radix + cmdk + sonner), React 19, TanStack Query, FastAPI, SQLAlchemy + Alembic, OpenCV (already a dep via insightface).

**Spec:** `docs/superpowers/specs/2026-06-11-review-hero-reskin-design.md`

**Status: COMPLETE (2026-06-12)** — all 19 tasks executed via subagent-driven development with per-task spec+quality review; final gates (phase0 + golden) green. Notable in-flight additions: brand-token rename (accent→brand), face-region sharpness fix, sonner race guard, e2e ephemeral-port isolation (scripts had been driving the live :8000 instance).

**Branch:** create `review-hero-reskin` off `master` before Task 1.

**Conventions used below:**
- Frontend commands run in `frontend/`; backend commands run in `backend/` with `. .venv/bin/activate`.
- "Suite green" = `npx vitest run` (frontend) / `python -m pytest -q` (backend) with zero failures.
- Stage gates run `make phase0` from the repo root.
- Existing tests are role/testid/text-based (verified by inventory) — re-styling must NOT change `data-testid`s, roles, or visible text unless the task explicitly says so.

---

## Stage 1 — Foundation (Tailwind v4 + shadcn, zero visual change)

### Task 1: Tailwind v3 → v4 migration

**Files:**
- Modify: `frontend/package.json` (deps)
- Modify: `frontend/vite.config.ts`
- Modify: `frontend/src/index.css`
- Delete: `frontend/tailwind.config.js`, `frontend/postcss.config.js`

- [x] **Step 1: Swap packages**

```bash
cd frontend
npm uninstall tailwindcss postcss autoprefixer
npm install tailwindcss@^4 @tailwindcss/vite
```

- [x] **Step 2: Wire the Vite plugin**

In `frontend/vite.config.ts`, add the import and plugin (keep everything else — proxy + test config — untouched):

```ts
import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
// ...
  plugins: [react(), tailwindcss()],
```

- [x] **Step 3: CSS-first theme**

Replace the `@tailwind` directives at the top of `frontend/src/index.css` with:

```css
@import "tailwindcss";

@theme {
  --color-bg: #0b0d10;
  --color-surface: #15191f;
  --color-accent: #7dd3fc;
}
```

Keep the existing `:root { color-scheme: dark; }` and any other rules. This preserves the `bg-bg` / `bg-surface` / `text-accent` / `accent-accent` utilities used ~44 times across the app.

- [x] **Step 4: Delete the v3 config files**

```bash
rm tailwind.config.js postcss.config.js
```

- [x] **Step 5: Scan for v4 breaking renames**

```bash
grep -rn "outline-none\|shadow-sm\b\|rounded-sm\b\|bg-opacity\|ring-opacity\|flex-shrink\|flex-grow\|decoration-slice" src/ index.html
```

For each hit: `outline-none` → `outline-hidden`; `shadow-sm` → `shadow-xs`; `rounded-sm` → `rounded-xs`; `bg-opacity-*`/`ring-opacity-*` → slash opacity (`bg-black/50`); `flex-shrink-*`/`flex-grow-*` → `shrink-*`/`grow-*`. Also note: v4's default `border-*` color is `currentColor` — the codebase always specifies a color (`border-white/15` etc.), so no action expected, but spot-check any bare `border` class hits:

```bash
grep -rnE 'className="[^"]*\bborder\b[^-/]' src/ | grep -v "border-"
```

Any bare `border` without an explicit `border-<color>` on the same element must gain `border-white/15` (the app's universal border color) to render identically.

- [x] **Step 6: Build + test**

```bash
npm run build && npx vitest run
```

Expected: build succeeds, 137+ tests pass.

- [x] **Step 7: Visual smoke**

Run `npm run dev` against the live backend (see memory: backend on :8000) and eyeball Home/Library/Review/People/Settings/Activity — identical look. Stop the dev server.

- [x] **Step 8: Commit**

```bash
git add -A && git commit -m "chore(frontend): migrate Tailwind v3 -> v4 (vite plugin, CSS-first theme)"
```

### Task 2: Path alias + shadcn init + theme token mapping

**Files:**
- Modify: `frontend/tsconfig.json`, `frontend/tsconfig.app.json`, `frontend/vite.config.ts`
- Create: `frontend/components.json`, `frontend/src/lib/utils.ts` (via CLI)
- Modify: `frontend/src/index.css`

- [x] **Step 1: Add the `@/` alias** (shadcn requires it)

`frontend/tsconfig.json` — add to the root object:

```json
  "compilerOptions": {
    "baseUrl": ".",
    "paths": { "@/*": ["./src/*"] }
  },
```

`frontend/tsconfig.app.json` — add inside `compilerOptions`:

```json
    "baseUrl": ".",
    "paths": { "@/*": ["./src/*"] },
```

`frontend/vite.config.ts` — add:

```ts
import path from 'node:path'
// inside defineConfig:
  resolve: { alias: { "@": path.resolve(__dirname, "./src") } },
```

- [x] **Step 2: shadcn init**

```bash
npx shadcn@latest init -y --base-color zinc
```

Expected: creates `components.json`, `src/lib/utils.ts` (`cn()`), injects CSS variables + `@theme inline` block into `src/index.css`, installs `class-variance-authority clsx tailwind-merge lucide-react tw-animate-css`. If the CLI asks questions despite `-y`: style **new-york**, base color **zinc**, CSS variables **yes**.

- [x] **Step 3: Map shadcn tokens onto the Framewise dark palette**

The app is dark-only, so put dark values straight in `:root` (delete any generated `.dark { … }` block or leave it mirroring `:root`). Replace the generated `:root` variable values in `src/index.css` with:

```css
:root {
  --radius: 0.5rem;
  --background: #0b0d10;                    /* legacy bg */
  --foreground: #f4f4f5;
  --card: #15191f;                          /* legacy surface */
  --card-foreground: #f4f4f5;
  --popover: #15191f;
  --popover-foreground: #f4f4f5;
  --primary: #7dd3fc;                       /* legacy accent */
  --primary-foreground: #0b0d10;
  --secondary: #1f242c;
  --secondary-foreground: #f4f4f5;
  --muted: #1f242c;
  --muted-foreground: #a1a1aa;
  --accent: #1f242c;                        /* shadcn "accent" = hover wash, NOT brand accent */
  --accent-foreground: #f4f4f5;
  --destructive: #ef4444;
  --destructive-foreground: #fafafa;
  --border: rgba(255, 255, 255, 0.15);      /* matches border-white/15 idiom */
  --input: rgba(255, 255, 255, 0.15);
  --ring: #7dd3fc;
}
```

Keep the `@theme { --color-bg / --color-surface / --color-accent }` block from Task 1 — legacy utilities keep working until the sweep finishes. Ensure `<html>`/`<body>` get `bg-background text-foreground` semantics eventually, but for now Shell's `bg-bg text-white` stays (identical pixels).

- [x] **Step 4: Add the component set**

```bash
npx shadcn@latest add button slider dropdown-menu badge card command popover dialog input select separator skeleton tooltip sonner
```

Expected: files under `src/components/ui/`, new deps (radix-ui packages or the unified `radix-ui`, `cmdk`, `sonner`).

- [x] **Step 5: Build + test + commit**

```bash
npm run build && npx vitest run
git add -A && git commit -m "chore(frontend): shadcn init — @/ alias, components/ui, dark token mapping"
```

### Task 3: jsdom shims for Radix + Stage-1 gate

**Files:**
- Modify: `frontend/tests/setup.ts`

- [x] **Step 1: Append shims** (Radix needs these under jsdom; harmless otherwise)

```ts
// --- Radix/jsdom shims -------------------------------------------------
class ROShim { observe() {} unobserve() {} disconnect() {} }
(globalThis as unknown as { ResizeObserver?: unknown }).ResizeObserver ??= ROShim;
Element.prototype.scrollIntoView ??= function () {};
Element.prototype.hasPointerCapture ??= () => false;
Element.prototype.setPointerCapture ??= () => {};
Element.prototype.releasePointerCapture ??= () => {};
window.matchMedia ??= ((q: string) => ({
  matches: false, media: q, onchange: null,
  addEventListener() {}, removeEventListener() {},
  addListener() {}, removeListener() {}, dispatchEvent: () => false,
})) as typeof window.matchMedia;
```

- [x] **Step 2: Run suite, then the DoD gate**

```bash
npx vitest run            # all pass
cd .. && make phase0      # full gate green
```

- [x] **Step 3: Commit**

```bash
git add -A && git commit -m "test(frontend): jsdom shims for Radix primitives"
```

**Stage 1 complete — mergeable checkpoint.**

---

## Stage 2 — Backend hero selection & serving

### Task 4: `ArtifactKind.HERO` + `FaceCluster` hero columns + migration

**Files:**
- Modify: `backend/framewise/contracts/paths.py`
- Modify: `backend/framewise/db/models.py` (FaceCluster, ~line 84)
- Create: `backend/framewise/alembic/versions/e7a8b9c0d1e2_cluster_hero.py`

- [x] **Step 1: Extend the artifact enum** in `contracts/paths.py`:

```python
class ArtifactKind(str, Enum):
    THUMB = "thumbnails"
    CROP = "crops"
    PREVIEW = "preview_frames"
    DETECTION = "detection_frames"
    HERO = "hero_crops"
```

(The generic `/api/artifacts/{kind}/{sha}` route in `api/routers/stream.py` validates via this enum, so serving comes free.)

- [x] **Step 2: Add columns** to `FaceCluster` in `db/models.py` (after `superseded_by`):

```python
    hero_face_id: Mapped[int | None] = mapped_column(default=None)
    hero_sha: Mapped[str | None] = mapped_column(String, default=None)
```

- [x] **Step 3: Migration** — create `backend/framewise/alembic/versions/e7a8b9c0d1e2_cluster_hero.py` (current head is `d4e5f6a7b8c9`):

```python
"""face_clusters: hero_face_id + hero_sha for the Review hero landing."""
import sqlalchemy as sa
from alembic import op

revision = "e7a8b9c0d1e2"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("face_clusters", sa.Column("hero_face_id", sa.Integer(), nullable=True))
    op.add_column("face_clusters", sa.Column("hero_sha", sa.String(), nullable=True))


def downgrade() -> None:
    op.drop_column("face_clusters", "hero_sha")
    op.drop_column("face_clusters", "hero_face_id")
```

- [x] **Step 4: Verify**

```bash
cd backend && . .venv/bin/activate
alembic upgrade head --sql | tail -5   # renders the two ADD COLUMNs
python -m pytest -q                    # suite green
```

- [x] **Step 5: Commit**

```bash
git add -A && git commit -m "feat(faces): HERO artifact kind + cluster hero columns (migration e7a8b9c0d1e2)"
```

### Task 5: `faces/hero.py` — selection, portrait crop, sharpness gate (TDD)

**Files:**
- Create: `backend/framewise/faces/hero.py`
- Test: `backend/tests/test_faces_hero.py`

- [x] **Step 1: Write the failing tests.** Mirror the session/engine fixture pattern used by `backend/tests/test_faces_recluster_handler.py` (in-memory/tmp engine + `make_session_factory`); monkeypatch `hero.DATA_DIR` to `tmp_path`. Helper to fabricate a video + detection frame + face:

```python
import json

import cv2
import numpy as np
import pytest

import framewise.faces.hero as hero
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import DetectionFrame, Face, FaceCluster, Video
from framewise.media.artifacts import save_image_bytes

RNG = np.random.default_rng(42)


def _frame_img(sharp: bool, w: int = 1280, h: int = 720) -> np.ndarray:
    img = RNG.integers(0, 255, (h, w, 3), dtype=np.uint8)
    if not sharp:
        img = cv2.GaussianBlur(img, (31, 31), 12)
    return img


def _mk_face(s, data_dir, video, *, bbox, det_score, sharp=True, flags=0, det_index=0, frame=None):
    if frame is None:
        sha = save_image_bytes(data_dir, ArtifactKind.DETECTION, cv2.imencode(".jpg", _frame_img(sharp))[1].tobytes())
        frame = DetectionFrame(video_id=video.id, ts_seconds=1.0, image_sha=sha)
        s.add(frame); s.flush()
    f = Face(video_id=video.id, frame_id=frame.id, det_index=det_index,
             bbox=json.dumps(bbox), det_score=det_score, crop_sha="0" * 64,
             quality_flags=flags, aligned=True)
    s.add(f); s.flush()
    return f
```

Tests (each creates a `FaceCluster`, attaches faces via `f.cluster_id = c.id`):

```python
def test_ranking_prefers_score_times_area(session, tmp_path, monkeypatch):
    # big confident face wins over small one — hero_face_id is the big face
def test_sharpness_falls_back_to_next_candidate(session, tmp_path, monkeypatch):
    # top-ranked face sits on a Gaussian-blurred frame, runner-up on a sharp one
    # -> pick_hero returns the runner-up's id
def test_bbox_at_frame_edge_is_clamped(session, tmp_path, monkeypatch):
    # bbox hugging (0,0) -> no exception, returns a hero, saved jpg decodes
def test_quality_filter_falls_back_to_all_faces(session, tmp_path, monkeypatch):
    # every face has quality_flags != 0 -> still returns a hero
def test_no_faces_returns_none(session, tmp_path, monkeypatch):
def test_compute_cluster_heroes_populates_and_skips_done(session, tmp_path, monkeypatch):
    # two unreviewed clusters -> both get hero_sha; second call recomputes none
    # (assert hero_sha unchanged); a cluster with hero_sha already set is skipped
```

Write them fully (use `monkeypatch.setattr(hero, "DATA_DIR", tmp_path)`; assert saved artifact exists via `artifact_path(tmp_path, ArtifactKind.HERO, sha).exists()` and `cv2.imread` of it is not None; for the sharpness assertion give the blurry face a higher `det_score × area` so only the sharpness gate can demote it).

- [x] **Step 2: Run to verify failure**

```bash
python -m pytest tests/test_faces_hero.py -q
```

Expected: FAIL — `ModuleNotFoundError: framewise.faces.hero`.

- [x] **Step 3: Implement `backend/framewise/faces/hero.py`:**

```python
"""Hero selection: a high-res portrait of the face that best represents a cluster.

Candidates = the cluster's quality_flags==0 faces (fallback: all of them),
ranked by det_score * bbox_area. The crop is cut from the stored 1280px
detection frame, expanded to a 3:4 portrait with headroom, and saved as a
content-addressed ArtifactKind.HERO jpeg. A Laplacian-variance gate walks down
the top-K so a blurry top pick doesn't become the hero. No new ML model: the
detector confidence IS the signal (spec 2026-06-11)."""
import json
from pathlib import Path

import cv2
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from framewise.config import get_settings
from framewise.contracts.paths import ArtifactKind, artifact_path
from framewise.db.models import DetectionFrame, Face, FaceCluster
from framewise.media.artifacts import save_image_bytes

DATA_DIR: Path = get_settings().data_dir
TOP_K = 5
EXPAND = 2.2        # crop width = bbox width * EXPAND
HEADROOM = 0.12     # shift the crop up by this fraction of its height
SHARP_MIN = 60.0    # Laplacian variance floor (same scale as quality.BLUR_MIN)
MAX_DIM = 768       # cap the longest crop side


def _bbox_area(face: Face) -> float:
    x1, y1, x2, y2 = json.loads(face.bbox)
    return max(0.0, x2 - x1) * max(0.0, y2 - y1)


def _candidates(s: Session, cluster_id: int, k: int = TOP_K) -> list[Face]:
    faces = list(s.scalars(select(Face).where(Face.cluster_id == cluster_id)))
    good = [f for f in faces if f.quality_flags == 0] or faces
    return sorted(good, key=lambda f: f.det_score * _bbox_area(f), reverse=True)[:k]


def _portrait_box(bbox: list[float], fw: int, fh: int) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = bbox
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    w = min((x2 - x1) * EXPAND, float(fw))
    h = min(w * 4.0 / 3.0, float(fh))
    w = min(w, h * 3.0 / 4.0)            # keep 3:4 when height got clamped
    cy -= h * HEADROOM
    left = min(max(cx - w / 2.0, 0.0), fw - w)
    top = min(max(cy - h / 2.0, 0.0), fh - h)
    return int(left), int(top), int(left + w), int(top + h)


def _encode_crop(img: np.ndarray, bbox: list[float]) -> tuple[float, bytes] | None:
    fh, fw = img.shape[:2]
    x1, y1, x2, y2 = _portrait_box(bbox, fw, fh)
    crop = img[y1:y2, x1:x2]
    if crop.size == 0:
        return None
    if max(crop.shape[:2]) > MAX_DIM:
        sc = MAX_DIM / max(crop.shape[:2])
        crop = cv2.resize(crop, (max(1, round(crop.shape[1] * sc)), max(1, round(crop.shape[0] * sc))))
    sharp = float(cv2.Laplacian(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
    ok, buf = cv2.imencode(".jpg", crop, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    if not ok:
        return None
    return sharp, buf.tobytes()


def pick_hero(s: Session, cluster: FaceCluster) -> tuple[int, str] | None:
    """Best (face_id, hero_sha) for the cluster, or None if nothing usable."""
    best: tuple[float, int, bytes] | None = None
    for f in _candidates(s, cluster.id):
        fr = s.get(DetectionFrame, f.frame_id)
        if fr is None:
            continue
        img = cv2.imread(str(artifact_path(DATA_DIR, ArtifactKind.DETECTION, fr.image_sha)))
        if img is None:
            continue   # purged/unreadable frame -> next candidate (spec failure chain)
        enc = _encode_crop(img, json.loads(f.bbox))
        if enc is None:
            continue
        sharp, raw = enc
        if sharp >= SHARP_MIN:
            return f.id, save_image_bytes(DATA_DIR, ArtifactKind.HERO, raw)
        if best is None or sharp > best[0]:
            best = (sharp, f.id, raw)
    if best is None:
        return None
    return best[1], save_image_bytes(DATA_DIR, ArtifactKind.HERO, best[2])


def compute_cluster_heroes(s: Session) -> int:
    """Eager pass over unreviewed clusters missing a hero (recluster job tail)."""
    done = 0
    for c in s.scalars(select(FaceCluster).where(FaceCluster.status == "unreviewed",
                                                 FaceCluster.hero_sha.is_(None))):
        res = pick_hero(s, c)
        if res is not None:
            c.hero_face_id, c.hero_sha = res
            done += 1
    return done
```

- [x] **Step 4: Run the new tests, then the suite**

```bash
python -m pytest tests/test_faces_hero.py -v   # all PASS
python -m pytest -q                            # suite green
```

- [x] **Step 5: Commit**

```bash
git add -A && git commit -m "feat(faces): hero selection — score*area ranking, portrait crop, sharpness gate"
```

### Task 6: Eager heroes in the recluster job

**Files:**
- Modify: `backend/framewise/faces/handlers.py:82-90` (`recluster_job`)
- Test: `backend/tests/test_faces_hero.py` (extend)

- [x] **Step 1: Failing test** — in `test_faces_hero.py`, add a test that builds faces with embeddings (reuse the embedding/fixture helpers from `tests/test_faces_recluster_handler.py`), runs `recluster(s)` then `compute_cluster_heroes(s)` via the job path:

```python
def test_recluster_job_populates_heroes(...):
    # arrange faces+frames with real-ish embeddings (copy fixture approach from
    # test_faces_recluster_handler.py), run the registered RECLUSTER handler,
    # assert every resulting unreviewed cluster has hero_sha set and the
    # artifact file exists.
```

Run: `python -m pytest tests/test_faces_hero.py::test_recluster_job_populates_heroes -q` → FAIL (heroes are None).

- [x] **Step 2: Implement** — in `recluster_job` (handlers.py), after `recluster(s)`:

```python
    from framewise.faces.cluster import recluster
    from framewise.faces.hero import compute_cluster_heroes
    ...
        recluster(s)
        compute_cluster_heroes(s)   # worker = the dedicated writer; ~30ms/cluster
```

- [x] **Step 3: Run + commit**

```bash
python -m pytest tests/test_faces_hero.py -q && python -m pytest -q
git add -A && git commit -m "feat(faces): compute cluster heroes at recluster-job tail"
```

### Task 7: API — `hero_sha`/`videos` on the queue + lazy `GET /clusters/{cid}/hero`

**Files:**
- Modify: `backend/framewise/api/routers/faces.py` (`review_list` ~line 70; new endpoint after it)
- Test: `backend/tests/test_api_cluster_hero.py` (create)

- [x] **Step 1: Failing tests** (mirror the TestClient/app fixture pattern of `backend/tests/test_api_people_excludes_provisional.py`):

```python
def test_review_queue_carries_hero_and_videos(...):
    # cluster with hero_sha set + faces across 2 videos ->
    # items[0]["hero_sha"] == sha and items[0]["videos"] == 2
def test_hero_endpoint_returns_cached(...):
    # hero_face_id/hero_sha set and face still in cluster -> returns them, no recompute
def test_hero_endpoint_recomputes_when_hero_ejected(...):
    # hero_face_id points at a face whose cluster_id was nulled (ejected) ->
    # recomputes from remaining faces, persists new hero_face_id/hero_sha
def test_hero_endpoint_404_unknown_cluster(...):
def test_hero_endpoint_null_for_empty_cluster(...):
    # cluster with no faces -> 200 {"face_id": None, "hero_sha": None}
```

(For recompute paths, fabricate detection frames in the test data dir exactly as in `test_faces_hero.py` — extract the `_frame_img`/`_mk_face` helpers into module-level functions there and import them.)

Run: `python -m pytest tests/test_api_cluster_hero.py -q` → FAIL.

- [x] **Step 2: Implement.** In `review_list`, replace the items comprehension with a loop that also counts distinct videos:

```python
        items = []
        for c in rows[:PAGE]:
            vids = s.scalar(select(func.count(func.distinct(Face.video_id)))
                            .where(Face.cluster_id == c.id)) or 0
            items.append({"cluster_id": c.id, "version": c.version, "size": c.size,
                          "status": c.status, "hero_sha": c.hero_sha, "videos": vids,
                          "sample_crops": _sample_crops(s, c)})
```

New endpoint (after `review_list`):

```python
@router.get("/clusters/{cid}/hero",
            responses={200: {"description": "Hero face for the cluster (lazy-computed)"},
                       404: {"description": "Cluster not found"}, **_422})
def cluster_hero(cid: int):
    from framewise.faces.hero import pick_hero
    try:
        with make_session_factory(get_engine())() as s:
            c = s.get(FaceCluster, cid)
            if c is None:
                return JSONResponse(error("not_found", "cluster not found"), status_code=404)
            if c.hero_sha and c.hero_face_id:
                f = s.get(Face, c.hero_face_id)
                if f is not None and f.cluster_id == c.id:
                    return ok({"face_id": c.hero_face_id, "hero_sha": c.hero_sha})
            res = pick_hero(s, c)            # lazy fallback (pre-feature clusters,
            if res is None:                  # ejected hero) — sanctioned rare API write
                return ok({"face_id": None, "hero_sha": None})
            c.hero_face_id, c.hero_sha = res
            s.commit()
            return ok({"face_id": c.hero_face_id, "hero_sha": c.hero_sha})
    except (OverflowError, ValueError):
        return JSONResponse(error("not_found", "cluster not found"), status_code=404)
```

- [x] **Step 3: Run + full suite + gate + commit**

```bash
python -m pytest tests/test_api_cluster_hero.py -q && python -m pytest -q
cd .. && make phase0
git add -A && git commit -m "feat(api): review queue hero_sha+videos; lazy GET /clusters/{cid}/hero"
```

**Stage 2 complete — mergeable checkpoint.**

---

## Stage 3 — New Review experience (design-system pilot)

### Task 8: Frontend types, client, MSW fixtures

**Files:**
- Modify: `frontend/src/lib/api/models.ts` (ClusterReviewItem, line 37)
- Modify: `frontend/src/lib/format.ts` (artifactUrl kind union)
- Modify: `frontend/src/lib/api/client.ts`
- Modify: `frontend/src/mocks/handlers.ts` (review fixtures ~line 83)

- [x] **Step 1:**

`models.ts`:

```ts
export interface ClusterReviewItem {
  cluster_id: number;
  version: number;
  size: number;
  status: string;
  sample_crops: string[];
  hero_sha: string | null;
  videos: number;
}
```

`format.ts`:

```ts
export function artifactUrl(kind: "thumbnails" | "crops" | "hero_crops", sha: string | null): string | null {
  return sha ? `/api/artifacts/${kind}/${sha}` : null;
}
```

`client.ts` (after `fetchClusterFaces`):

```ts
export function fetchClusterHero(cid: number) {
  return apiGet<{ face_id: number | null; hero_sha: string | null }>(`/clusters/${cid}/hero`);
}
```

`mocks/handlers.ts`: add `hero_sha` (a 64-char hex string for the first item, `null` for one item to exercise the fallback) and `videos` to every review-queue fixture item; add:

```ts
  http.get("/api/clusters/:cid/hero", () =>
    HttpResponse.json(ok({ face_id: 1, hero_sha: "ab".repeat(32) }))),
```

(match the envelope helper already used in this file for other endpoints).

- [x] **Step 2: Typecheck + suite + commit**

```bash
npm run build && npx vitest run
git add -A && git commit -m "feat(frontend): hero_sha/videos types, fetchClusterHero, msw fixtures"
```

### Task 9: `HeroCard` + `HeroFilmstrip` components (TDD)

**Files:**
- Create: `frontend/src/components/HeroCard.tsx`, `frontend/src/components/HeroFilmstrip.tsx`
- Test: `frontend/src/components/__tests__/HeroCard.test.tsx`, `frontend/src/components/__tests__/HeroFilmstrip.test.tsx`

- [x] **Step 1: Failing tests:**

`HeroCard.test.tsx`:

```tsx
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";   // if not a dep, use fireEvent.click
import { HeroCard } from "../HeroCard";

it("renders the hero image and counts badge", () => {
  render(<HeroCard heroSha={"ab".repeat(32)} fallbackSha={null} faces={42} videos={3} onExpand={() => {}} />);
  expect(screen.getByRole("img")).toHaveAttribute("src", `/api/artifacts/hero_crops/${"ab".repeat(32)}`);
  expect(screen.getByText("42 faces · 3 videos")).toBeInTheDocument();
});

it("falls back to the sample crop when no hero", () => {
  render(<HeroCard heroSha={null} fallbackSha={"cd".repeat(32)} faces={1} videos={1} onExpand={() => {}} />);
  expect(screen.getByRole("img")).toHaveAttribute("src", `/api/artifacts/crops/${"cd".repeat(32)}`);
  expect(screen.getByText("1 face · 1 video")).toBeInTheDocument();
});

it("calls onExpand on click", () => { /* fireEvent.click(getByTestId("hero-card")); expect spy called */ });
```

`HeroFilmstrip.test.tsx`: renders one tile per item with hero→sample fallback per tile, `+N` overflow badge, `onJump(cluster_id)` on tile click, renders nothing when `items` is empty.

Run: `npx vitest run src/components/__tests__/HeroCard.test.tsx src/components/__tests__/HeroFilmstrip.test.tsx` → FAIL (modules missing).

- [x] **Step 2: Implement.**

`HeroCard.tsx`:

```tsx
import { artifactUrl } from "../lib/format";
import { Badge } from "@/components/ui/badge";

export interface HeroCardProps {
  heroSha: string | null;
  fallbackSha: string | null;
  faces: number;
  videos: number;
  onExpand: () => void;
  disabled?: boolean;
}

/** The Review landing portrait — click (or Enter, handled by the page) expands
 *  into the full review screen. */
export function HeroCard({ heroSha, fallbackSha, faces, videos, onExpand, disabled }: HeroCardProps) {
  const src = artifactUrl("hero_crops", heroSha) ?? artifactUrl("crops", fallbackSha);
  return (
    <button type="button" data-testid="hero-card" onClick={onExpand} disabled={disabled}
      aria-label="Review and name this group"
      className="group relative mx-auto block w-full max-w-sm overflow-hidden rounded-xl border bg-card shadow-lg transition will-change-transform hover:-translate-y-1 hover:shadow-xl focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50">
      {src
        ? <img src={src} alt="Best face of this group" className="aspect-[3/4] w-full object-cover" />
        : <div className="aspect-[3/4] w-full bg-muted" />}
      <Badge variant="secondary" className="absolute bottom-3 left-1/2 -translate-x-1/2">
        {faces} face{faces === 1 ? "" : "s"} · {videos} video{videos === 1 ? "" : "s"}
      </Badge>
    </button>
  );
}
```

`HeroFilmstrip.tsx`:

```tsx
import { artifactUrl } from "../lib/format";
import { Badge } from "@/components/ui/badge";

export interface FilmstripItem {
  cluster_id: number;
  hero_sha: string | null;
  sample: string | null;
}

export function HeroFilmstrip({ items, overflow, onJump, disabled }: {
  items: FilmstripItem[];
  overflow: number;
  onJump: (clusterId: number) => void;
  disabled?: boolean;
}) {
  if (items.length === 0) return null;
  return (
    <div data-testid="hero-filmstrip" className="flex items-center justify-center gap-2">
      <span className="text-xs text-muted-foreground">Up next:</span>
      {items.map((it) => {
        const src = artifactUrl("hero_crops", it.hero_sha) ?? artifactUrl("crops", it.sample);
        return (
          <button key={it.cluster_id} type="button" disabled={disabled}
            aria-label={`Jump to group ${it.cluster_id}`} onClick={() => onJump(it.cluster_id)}
            className="w-12 overflow-hidden rounded-md border opacity-60 transition hover:opacity-100 focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none">
            {src
              ? <img src={src} alt="" className="aspect-[3/4] w-full object-cover" />
              : <div className="aspect-[3/4] w-full bg-muted" />}
          </button>
        );
      })}
      {overflow > 0 && <Badge variant="outline">+{overflow}</Badge>}
    </div>
  );
}
```

- [x] **Step 3: Run the two test files (PASS), then commit**

```bash
git add -A && git commit -m "feat(review): HeroCard + HeroFilmstrip components"
```

### Task 10: Review.tsx — two-state landing ⇄ expanded

**Files:**
- Modify: `frontend/src/app/Review.tsx`
- Modify: `frontend/src/app/__tests__/Review.test.tsx`

- [x] **Step 1: Write/adjust the failing tests first.** In `Review.test.tsx`:

New tests:
- `landing shows hero card and does not fetch faces` — render; expect `hero-card` visible, `face-grid` absent; assert MSW `/clusters/:cid/faces` was NOT called (add a `vi.fn` spy via `server.use` wrapper or check absence of grid after `findByTestId("hero-card")`).
- `clicking the hero expands to the review grid` — click `hero-card`; `face-grid` appears with all faces selected.
- `Enter expands, Escape collapses` — keyboard.
- `filmstrip shows next groups and jumps on click` — queue fixture with ≥3 items; click a filmstrip tile; expect that group's landing (position label updates).
- `after naming, the next group shows its landing` — expand, name via combobox, expect `hero-card` (not `face-grid`).

Existing tests that drive the grid/toolbar/combobox: prepend `fireEvent.click(await screen.findByTestId("hero-card"))` after initial render.

Run: `npx vitest run src/app/__tests__/Review.test.tsx` → FAIL.

- [x] **Step 2: Implement in `Review.tsx`.** Keep ALL existing queue/faces/mutation/undo logic. Changes:

State + gating:

```tsx
const [expanded, setExpanded] = useState(false);

// Collapse whenever the current cluster changes (render-phase, mirrors the
// pointer clamp pattern above).
const cidRef = useRef<number>(0);
if (cidRef.current !== cid) { cidRef.current = cid; if (expanded) setExpanded(false); }

const facesQ = useInfiniteQuery({
  ...,
  enabled: !!current && expanded,   // landing never pays the load-all-faces cost
});
```

Lazy hero for pre-feature clusters (queue rows with `hero_sha: null` — the GET
computes and caches server-side):

```tsx
const heroQ = useQuery({
  queryKey: ["cluster-hero", cid],
  queryFn: () => fetchClusterHero(cid),
  enabled: !!current && current.hero_sha == null,
  staleTime: Infinity,
});
const heroSha = current?.hero_sha ?? heroQ.data?.hero_sha ?? null;
// ...and pass heroSha (not current.hero_sha) to <HeroCard>.
```

Combobox autofocus only on expand (replace the current effect):

```tsx
useEffect(() => {
  if (current && expanded) comboRef.current?.focus();
}, [current, expanded]);
```

Keyboard handler additions (inside `onKey`, before the `typing` guard for Escape, after it for Enter):

```tsx
if (e.key === "Escape") { e.preventDefault(); setExpanded(false); return; }
// ... after the typing guard:
if (e.key === "Enter" && !expanded) { e.preventDefault(); setExpanded(true); return; }
if (k === "a") { if (!expanded) return; e.preventDefault(); selectAll(); }
```

Render: keep the header row (title + ReviewNav). Then:

```tsx
{!expanded ? (
  <div className="space-y-6">
    <HeroCard heroSha={heroSha} fallbackSha={current.sample_crops[0] ?? null}
              faces={current.size} videos={current.videos}
              onExpand={() => setExpanded(true)} disabled={busy} />
    <div className="flex flex-wrap items-center justify-center gap-3">
      <Button onClick={() => setExpanded(true)} disabled={busy}>Review &amp; name ⏎</Button>
      {lastNamed && <Button variant="outline" disabled={busy} onClick={sameAsLast}>
        Same as "{lastNamed.name}" <span className="opacity-50">(P)</span></Button>}
      <Button variant="outline" disabled={busy} onClick={skip}>Skip <span className="opacity-50">(S)</span></Button>
      <Button variant="outline" disabled={busy} onClick={() => napMut.mutate()}>Not a person <span className="opacity-50">(X)</span></Button>
    </div>
    <HeroFilmstrip
      items={items.slice(safePointer + 1, safePointer + 6).map((it) => ({
        cluster_id: it.cluster_id, hero_sha: it.hero_sha, sample: it.sample_crops[0] ?? null }))}
      overflow={Math.max(0, items.length - safePointer - 6)}
      onJump={jumpTo} disabled={busy} />
  </div>
) : (
  <> {/* existing expanded content: Back button + toolbar/slider row + FaceGrid +
        NameCombobox box + quick-actions row, with a Back control: */}
    <Button variant="ghost" size="sm" onClick={() => setExpanded(false)}>‹ Back</Button>
    ...existing JSX...
  </>
)}
```

Note: "Same as last" from the landing names the WHOLE cluster — `selected` is empty when faces were never fetched, so `nameMut` must not send a misleading empty `face_ids`. Change the mutation to omit `face_ids` when faces were never loaded:

```tsx
mutationFn: (pick: NamePick) =>
  nameCluster(cid, current!.version,
    expanded && facesLoaded ? { ...pick, face_ids: [...selected] } : pick),
```

(Backend treats missing `face_ids` as "all faces" — existing behavior.)

- [x] **Step 3: Run + commit**

```bash
npx vitest run src/app/__tests__/Review.test.tsx && npx vitest run
git add -A && git commit -m "feat(review): hero landing + filmstrip, expand-to-review flow"
```

### Task 11: Stage-3 gates (incl. golden-path e2e)

- [x] **Step 1:** `npx vitest run` (frontend), `python -m pytest -q` (backend) — green.
- [x] **Step 2:** The golden-path Playwright e2e drives Review naming — update it to click `[data-testid="hero-card"]` (or press Enter) before interacting with the grid (find it: `grep -rn "review\|face-grid" frontend/e2e/`).
- [x] **Step 3:** `make phase0 && make golden` from repo root — green.
- [x] **Step 4:** `git add -A && git commit -m "test(e2e): golden path opens hero landing before review grid"`

**Stage 3 complete — mergeable checkpoint.**

---

## Stage 4 — Page-by-page sweep (behavior-preserving)

Sweep rules for every task below: keep `data-testid`s, roles, visible text, and URL behavior identical; replace bespoke `bg-surface border border-white/15 …` button/panel/input idioms with shadcn primitives (`Button`, `Card`, `Input`, `Badge`) and token classes (`bg-card`, `text-muted-foreground`, `border` = token border); page tests must pass with at most assertion-neutral edits. After EACH task: `npx vitest run` green + commit.

**Deliberate divergence from the spec's component table:** `Library.test.tsx` asserts `role="radio"` inside the filter menus, and `NameCombobox.test.tsx` asserts combobox/listbox/option + `aria-activedescendant`. Radix `DropdownMenuRadioItem` renders `role="menuitemradio"`, and cmdk's list semantics differ — swapping those primitives would break behavior contracts for zero functional gain. So: FilterMenu/SortMenu/TypeFilter/SizeFilter/PeopleFilter and NameCombobox keep their logic and ARIA markup and are **re-skinned in place** with token classes. (If during Task 14 cmdk turns out to satisfy the existing NameCombobox tests unchanged, prefer cmdk; otherwise re-skin in place — the tests are the contract either way.)

### Task 12: Shared controls

**Files:**
- Modify: `frontend/src/components/ImageSizeSlider.tsx` (swap `<input type="range">` for `@/components/ui/slider`; keep props, `aria-label`, sizes: `onValueChange={([v]) => onChange(v)}`, `value={[value]}`, `min`/`max` passthrough)
- Modify: `frontend/src/components/StatusChip.tsx` (render a `Badge` variant per status; keep visible text)
- Modify: `frontend/src/components/EmptyState.tsx` (token classes: `text-muted-foreground`; keep `data-testid="empty-state"`)
- Modify: `frontend/src/components/ReviewToolbar.tsx`, `frontend/src/components/ReviewNav.tsx` (buttons → `<Button variant="outline" size="sm">`; menu panel → `bg-popover border rounded-md shadow-md`; keep testids/text)

- [x] Steps: restyle → `npx vitest run` → commit `refactor(ui): shared controls on shadcn primitives`.

### Task 13: Toast → sonner

**Files:**
- Modify: `frontend/src/app/Shell.tsx` (mount `<Toaster position="bottom-center" theme="dark" />` from `@/components/ui/sonner`)
- Modify: `frontend/src/components/Toast.tsx`
- Modify: `frontend/src/components/__tests__/Toast.test.tsx`, plus Review/People/Settings tests that assert toast text if they break

- [x] **Step 1:** Reimplement `Toast.tsx` as a sonner bridge with the SAME props (`message`, `onUndo?`, `onDismiss`, `timeoutMs?`) so no caller changes:

```tsx
import { useEffect } from "react";
import { toast } from "sonner";

export function Toast({ message, onUndo, onDismiss, timeoutMs = 6000 }: {
  message: string; onUndo?: () => void; onDismiss: () => void; timeoutMs?: number;
}) {
  useEffect(() => {
    const id = toast(message, {
      duration: timeoutMs,
      action: onUndo ? { label: "Undo", onClick: onUndo } : undefined,
      onDismiss, onAutoClose: onDismiss,
    });
    return () => toast.dismiss(id);
  }, [message, onUndo, onDismiss, timeoutMs]);
  return null;
}
```

- [x] **Step 2:** Tests render `<Toast …/>` standalone — they now need a `<Toaster />` alongside; update `Toast.test.tsx` (and any failing page test) to render `<><Toaster /><Toast … /></>` and use `findByText`. Run `npx vitest run` → fix → commit `refactor(ui): toasts via sonner (Undo as action)`.

### Task 14: NameCombobox re-skin

**Files:**
- Modify: `frontend/src/components/NameCombobox.tsx`

- [x] **Step 1:** Try the cmdk path behind the existing test contract: keep `NameComboboxProps`/`NameComboboxHandle`/`NamePick` and ALL behavior logic (open-only-on-input at line ~237, dropUp placement at ~99-109, merge semantics at ~73-97). Replace only the rendering shell with `Command`/`CommandInput`/`CommandList`/`CommandItem` styled tokens. Run `npx vitest run src/components/__tests__/NameCombobox.test.tsx`.
- [x] **Step 2:** If any of the 97-line test contract fails on ARIA/roles (`combobox`, `listbox`, `option`, `aria-activedescendant`) — REVERT the cmdk shell and re-skin in place instead: swap class strings to tokens (`bg-popover`, `border`, `text-muted-foreground`, keep the violet merge affordance as `bg-violet-500`), zero logic edits. Tests must pass UNCHANGED in either path.
- [x] **Step 3:** `npx vitest run` → commit `refactor(ui): NameCombobox on design tokens (behavior contract unchanged)`.

### Task 15: Shell + nav

**Files:** `frontend/src/app/Shell.tsx`

- [x] NavLinks restyled with token classes (`text-muted-foreground` inactive / `text-foreground` active), review-count badge → `<Badge>` (keep `data-testid="review-badge"` and the count text), body classes `bg-background text-foreground` replacing `bg-bg text-white`. `npx vitest run src/app/__tests__/Shell.test.tsx` + full run → commit `refactor(ui): Shell/nav on shadcn tokens`.

### Task 16: Home + Library

**Files:** `frontend/src/app/Home.tsx`, `frontend/src/app/Library.tsx`, `frontend/src/components/SearchBar.tsx`, `frontend/src/components/VideoCard.tsx`, `frontend/src/components/VideoResults.tsx`, `frontend/src/components/PeopleStrip.tsx`, plus FilterMenu/SortMenu/TypeFilter/SizeFilter (re-skin in place per the divergence note)

- [x] SearchBar input → `<Input>` (keep `role="searchbox"` semantics — `<Input type="search">`), VideoCard panel → `Card` idiom (keep link/img roles + hrefs), filter/sort trigger buttons → `Button variant="outline" size="sm"`, menu popovers re-skinned with `bg-popover border rounded-md shadow-md`. Library/Home tests pass unchanged. Commit `refactor(ui): Home+Library on shadcn`.

### Task 17: People + VideoDetail

**Files:** `frontend/src/app/People.tsx`, `frontend/src/app/VideoDetail.tsx`, `frontend/src/components/FaceGrid.tsx`

- [x] Person cards → `Card` (cover img + name + count; keep rename `textbox` + buttons), ReviewBanner → `Card` with `Button` CTA (keep `data-testid="review-banner"`), FaceGrid tiles keep selection ring but use `ring-ring` token; VideoDetail people circles keep classes but tokens (`ring-border`, `hover:ring-ring`). Tests pass. Commit `refactor(ui): People+VideoDetail on shadcn`.

### Task 18: Settings + Activity

**Files:** `frontend/src/app/Settings.tsx`, `frontend/src/app/Activity.tsx`, `frontend/src/components/JobsIndicator.tsx`

- [x] Source rows → `Card`; Rescan/Rebuild → `Button variant="outline" size="sm"`, Delete → `variant="destructive"` (keep confirm flow + visible text); add-source form inputs → `Input` + `Button`. Activity totals → `Badge` variants (running/queued/done/failed), log panel keeps `font-mono` black panel + `data-testid="log-panel"`, level colors unchanged. Tests pass. Commit `refactor(ui): Settings+Activity on shadcn`.

### Task 19: Final cleanup + full gates

- [x] **Step 1:** Remove the legacy theme bridge once nothing references it:

```bash
grep -rn "bg-bg\|bg-surface\|text-accent\|border-accent\|ring-accent\|accent-accent\|bg-accent" src/ || echo CLEAN
```

If CLEAN, delete the `--color-bg/--color-surface/--color-accent` `@theme` block from `index.css`; otherwise migrate the stragglers first.
- [x] **Step 2:** `npm run lint && npm run build && npx vitest run` — green.
- [x] **Step 3:** Backend suite + gates from repo root: `python -m pytest -q` (in backend), `make phase0`, `make golden` — green.
- [x] **Step 4:** Visual smoke on the live instance (all pages + full review flow: landing → expand → name → next landing; filmstrip jump; undo toast).
- [x] **Step 5:** Commit `chore(ui): drop legacy theme tokens — re-skin complete`.

**Stage 4 complete — branch ready to merge to master.**
