# Photo-Upload & Face-Review Refinement Implementation Plan (v2)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the single-photo, modal-based reference search into a top-right Photos panel with multi-photo upload, a higher-confidence detection gate on uploaded photos, an async library-wide matching job with a live progress banner whose ready-state carries a "Review" CTA, and a widened review modal showing detected faces **and** the videos each person appears in.

**Architecture:** A new `reference_searches` row groups N uploaded `PersonReference` photos and owns the lifecycle of one `MATCH_REFERENCE` worker job. The job scores every analyzed face in the library (already detected + embedded at scan time) against the photos' embeddings, writing per-video matches (whole library) and per-cluster suggestions (un-named clusters only — poisoning guard intact), **committing** progress onto the row as it pages through faces. The frontend uploads photos via client-side fan-out (one action → N parallel uploads), renders each as a full-image thumbnail with a bounding box over the selected face, keeps the active `searchId` in the URL (`?search=`), polls the search row, shows a single non-blocking banner (progress → ready CTA), and opens a widened `ReviewMatchesModal` (faces + videos) reusing the create/attach confirm ops.

**Tech Stack:** Backend — Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, NumPy, pytest, uv-managed venv. Frontend — React, TypeScript, React Query, react-router (`useSearchParams`), shadcn/ui, Vite, Vitest, Testing Library, pnpm, biome.

> **Revision note (v2):** This plan was revised after a 5-persona senior review (PM / backend / frontend / UX / QA). Folded-in changes: (1) the matching handler **commits** progress via independent sessions (the v1 `flush()` never persisted — flush ≠ commit; the worker loop only commits the jobs row); (2) a covering index for the full-library face scan; (3) the auto-opening popover is **removed** — its CTA folds into the banner ready-state; (4) `searchId` lives in the URL; (5) multi-reference confirm is undoable (snapshot stores `reference_ids[]`) and uses a dedicated array attach route; (6) search create dedupes/coalesces, caps `reference_ids`, validates `person_id`, and enqueues at low priority; (7) added: remove-photo/start-over, zero-match & failed recovery, and a `reference_searches` reaper. Mobile/narrow placement and manual face re-selection are explicit **non-goals** (below).

## Global Constraints

- **ml-free API boot invariant:** `cv2` / `insightface` / `onnxruntime` / `sklearn` may be imported ONLY in worker-side handler code. API routers and pure modules must not import them at module load. Matching uses NumPy only (cosine == dot on L2-normalized vecs).
- **Poisoning guard (load-bearing):** reference/photo embeddings feed the SUGGESTION path only. NEVER passed to `assign_online` (cluster.py) or `auto_merge_persons` (merge.py). Per-cluster suggestions come ONLY from `load_candidates(...)` (un-named, `status='unreviewed'` clusters). Per-video results may include named people's videos, but that is **read-only display** — confirming a search only assigns the user-selected clusters/refs; it never reassigns the displayed videos' faces.
- **Embeddings:** 512-d float32, L2-normalized, packed via `pack_embedding`/`unpack_embedding` (`framewise/contracts/embeddings.py`). Cosine == dot.
- **Tier thresholds (verbatim, `framewise/faces/cluster_config.py`):** `REF_STRONG = 0.45`, `REF_LIKELY = 0.38`, `REF_FLOOR = 0.32`. Reuse `tier_for_score` (`framewise/faces/reference.py`) for both video and cluster tiers. NOTE: per-video tiers use **raw per-face max cosine** (outlier-sensitive — one strong face tiers a whole video); cluster tiers use **medoid-max** (smoothed). A video can out-tier its own cluster by design.
- **Reference-photo detection gate:** setting `ref_det_threshold` default `0.80` (> the video-path `DET_MIN = 0.65`). A photo whose best face scores below it fails with `failure_reason = "low_confidence"`.
- **Result caps:** at most `200` videos and `100` clusters per search result. The modal must show a "showing top N" indicator when truncated (no silent caps).
- **Reference-id cap:** a single search accepts at most `MAX_SEARCH_REFERENCES = 20` reference photos.
- **Artifact kinds (`framewise/contracts/paths.py`):** REFERENCE (`reference`) = full image; CROP (`crops`) = aligned face crop; HERO (`hero_crops`) = cluster hero; THUMB (`thumbnails`) = video thumbnail. `artifactUrl(kind, sha)` supports all four (`frontend/src/lib/format.ts`).
- **Worker commit rule:** the worker loop (`framewise/worker/loop.py`) commits only the `jobs` row (via `q.complete`/`q.fail`); a handler's own ORM writes are lost unless the handler **commits them itself**. Every existing handler calls `s.commit()`. The new handler MUST too.
- **Test-env (memory `framewise-test-env-gotchas`):** tests pin a fresh per-test retired embedded database via `tests/api/_helpers.py::make_client`. No `ruff` in the venv — lint with `uvx ruff check --select F <paths>`. Run backend tests from `backend/` with the venv active.
- **Commits:** Conventional Commits. NO `Co-Authored-By` / AI-attribution footers (subagent commits included).
- **Branch:** all work on `feat/photo-review-refinement` off `master` (`8849d40`). Never commit to `master`.

## Non-Goals (explicit, deferred with rationale)

- **Mobile/narrow-viewport panel layout.** The Photos panel is a desktop right-rail (`lg+`). On narrow screens we keep a visible "Add photos" entry (header button) that opens the same panel inline/stacked, but a polished drawer/sheet is out of scope. *Rationale:* desktop is the primary tagging surface; a stacked fallback prevents a feature blackout without the full responsive build.
- **Manual face re-selection in a multi-person photo.** Detection auto-picks the best face (`pick_best_face`); the boxed thumbnail shows which. A "pick a different face" UI is deferred. *Rationale:* the source-of-truth gate + boxed preview cover the common case; re-selection is a follow-up.

## Metrics / validation (instrument with existing rows; no new infra)

- **Activation:** % of searches that reach a confirm (the JTBD: faster tagging).
- **Precision proxy:** confirm-rate by tier (strong/likely/possible) + **undo rate** on confirms (existing `action_log`/undo). High undo on auto-surfaced matches ⇒ thresholds need recalibration.
- **Funnel:** uploaded → ready → search-created → review-opened → confirmed; watch the zero-match and failed buckets.
- **Latency:** scan p50/p95 vs library size (validates `_CHUNK`, the 200/100 caps).

---

## Contracts (single source of truth — every task uses these names verbatim)

### DB schema changes

`person_references` — ADD columns (nullable, populated by the embed job):
- `bbox: str | None` (`Text`, JSON `"[x1,y1,x2,y2]"` floats, selected face in ORIGINAL image px).
- `image_w: int | None`, `image_h: int | None` (original image px).

New table `reference_searches`:
- `id: int` PK.
- `person_id: int | None` (FK `people.id`).
- `reference_ids: str` (`Text`, JSON `list[int]`).
- `status: str` default `"pending"` (`pending|running|ready|failed`).
- `scanned: int` default `0`; `total: int` default `0`.
- `result: str | None` (`Text`, JSON result doc).
- `failure_reason: str | None`.
- `created_at: datetime` (`utcnow()`, migration uses `server_default=CURRENT_TIMESTAMP`).

`faces` — ADD index `ix_faces_match_scan` on `(quality_flags, ignored)` (covers the scan filter; the historical library-wipe was an unindexed full-table op).

### Enums / payloads / settings

- `JobType.MATCH_REFERENCE = "match_reference"`.
- `MatchReferencePayload(BaseModel)` `search_id: int`, registered in `PAYLOAD_MODELS`.
- `Settings.ref_det_threshold: float = 0.80` (env `FRAMEWISE_REF_DET_THRESHOLD`).
- Module constants: `MAX_SEARCH_REFERENCES = 20` (API), `SEARCH_RESULT_TTL_DAYS = 7` (reaper), `MATCH_REFERENCE_PRIORITY = 150` (enqueue priority — higher int = later than ingestion).

### Result document (`reference_searches.result`, JSON)

```json
{
  "videos": [{"video_id": 1, "filename": "a.mp4", "thumbnail_sha": "abc", "duration": 12.3,
              "score": 0.52, "tier": "strong", "face_count": 4}],
  "clusters": [{"cluster_id": 7, "version": 2, "score": 0.50, "tier": "strong", "size": 20,
                "hero_sha": "def", "sample_crops": ["..."], "video_count": 3}],
  "counts": {"videos": 12, "strong": 5, "likely": 4, "possible": 3,
             "videos_truncated": false, "clusters_truncated": false},
  "references": {"usable": 2, "total": 2}
}
```

### HTTP API (under `/api`, envelope `{ "ok": true, "data": {...} }`)

- `POST /people/references` — UNCHANGED (multipart `file`, one photo → one `PersonReference`, enqueues `EMBED_REFERENCE`).
- `GET /people/references/{id}` — data adds `bbox: number[4]|null`, `image_w|null`, `image_h|null`, `image_sha: str|null`.
- `DELETE …` existing reference-delete endpoint — REUSED by remove-photo (read the current path in `people.py`; it backs `useDeleteReference`).
- `POST /people/searches` — body `{reference_ids: int[], person_id?: int}`. Validates: non-empty; `len <= MAX_SEARCH_REFERENCES` (else `400`); every ref exists (`400`) and is `ready` (`409`); `person_id`, if given, exists (`400`). **Dedupe:** if a non-terminal (`pending|running`) search exists with the same sorted `reference_ids` + `person_id`, return that one (`{search_id, status, deduped: true}`) instead of enqueuing again. Else create row, `enqueue(... priority=MATCH_REFERENCE_PRIORITY)`, return `{search_id, status: "pending", deduped: false}`.
- `GET /people/searches/{id}` — `{status, scanned, total, percent, person_id, failure_reason, result|null}`. `percent = round(100*scanned/total)` (0 when `total==0`). `404` if missing.
- `POST /people` (create-from-reference) — body adds `reference_ids: int[]` (legacy singular `reference_id` still accepted → wrapped to a 1-list). Attaches all to the new person; cover = first ready ref.
- `POST /people/{person_id}/attach-references` — NEW. body `{reference_ids: int[], cluster_ids: int[], versions: int[], set_cover: bool}`. Attaches all refs + assigns selected clusters (version-guarded), undoable. (The legacy single-path attach `POST /people/{person_id}/references/{reference_id}/attach` stays for back-compat.)

### Frontend types (`src/lib/api/models.ts`)

```typescript
export interface ReferenceDetail {
  status: ReferenceStatus; crop_sha: string | null; image_sha: string | null;
  bbox: [number, number, number, number] | null;
  image_w: number | null; image_h: number | null;
  det_score: number | null; quality_flags: number | null;
  faces_detected: number | null; failure_reason: string | null;
}
export interface SearchVideoMatch {
  video_id: number; filename: string; thumbnail_sha: string | null;
  duration: number | null; score: number; tier: "strong" | "likely" | "possible";
  face_count: number;
}
export interface SearchClusterMatch {
  cluster_id: number; version: number; score: number;
  tier: "strong" | "likely" | "possible"; size: number;
  hero_sha: string | null; sample_crops: string[]; video_count: number;
}
export interface SearchResult {
  videos: SearchVideoMatch[]; clusters: SearchClusterMatch[];
  counts: { videos: number; strong: number; likely: number; possible: number;
            videos_truncated: boolean; clusters_truncated: boolean };
  references: { usable: number; total: number };
}
export interface SearchStatus {
  status: "pending" | "running" | "ready" | "failed";
  scanned: number; total: number; percent: number;
  person_id: number | null; failure_reason: string | null; result: SearchResult | null;
}
```

### Frontend hooks / state

- `searchKeys.detail(id) = ["searches", id] as const` (`people.ts`).
- `SEARCH_POLL_MS = 1500`.
- `useCreateSearch()` → mutation `{reference_ids, person_id?} → {search_id, status, deduped}`.
- `useSearch(id, {enabled})` → `useQuery<SearchStatus>`; `refetchInterval` = `false` on `ready|failed`, else `SEARCH_POLL_MS`.
- `useReference(id, ...)` → return type widened to `ReferenceDetail`.
- `useActiveSearch()` (`src/state/useActiveSearch.ts`) → `{ searchId: number|null, setSearchId(id|null) }` backed by `useSearchParams` (`?search=`). This is the single source of truth for the active search (survives reload + People↔Person navigation).
- `MatchReviewProvider({personId, children})` + `useMatchReview()` (`src/state/MatchReviewContext.tsx`) → context holds ONLY `{ modalOpen, setModalOpen, personId }`. `searchId`/`search` are NOT in context — consumers call `useActiveSearch()` + `useSearch(searchId)` (avoids a context re-render every poll).

---

## Dependency / Parallelization Map

```
BE-1 Foundation (models + scan index + migration + enum + payload + setting)   [no deps]
   ├── BE-2 reference_handler: bbox/dims + ref_det_threshold gate               [BE-1]
   ├── BE-3 pure scoring module (vectorized)                                    [no deps]  ∥
   ├── BE-6 confirm ops: reference_ids[] + array attach route + array undo      [BE-1]     ∥
   ├── BE-4 MATCH_REFERENCE handler (commits progress; uses BE-3)               [BE-1, BE-3]
   ├── BE-5 API: searches (create/poll, dedupe/caps) + extend ref detail        [BE-1, BE-4]
   └── BE-7 reaper for reference_searches + TTL                                  [BE-1]     ∥

FE-1 contracts: models + client + hooks + useActiveSearch + context            [contract]  ∥ all BE
   ├── FE-2 PhotosPanel (multi-upload + boxed thumbs + remove/start-over)       [FE-1]      ∥
   ├── FE-3 MatchProgressBanner (progress → CTA; zero/failed; aria-live)        [FE-1]      ∥
   ├── FE-4 ReviewMatchesModal (faces + videos + confirm + invalidate)         [FE-1]      ∥
   └── FE-5 wire into People + PersonDetail (URL state), retire old dialog       [FE-2,3,4]

BE chain ∥ FE chain (contract-first). Final smoke (Task 12) needs BE-5 live.
```
**Wave A (∥):** BE-1, BE-3, FE-1. **Wave B (∥):** BE-2, BE-6, BE-7 (need BE-1); FE-2, FE-3, FE-4 (need FE-1). **Wave C (serial):** BE-4 → BE-5. **Wave D:** FE-5 → Task 12.

---

## Task 1 (BE-1): Foundation — models, scan index, migration, enum, payload, setting

**Files:** Modify `backend/framewise/db/models.py`, `backend/framewise/contracts/enums.py`, `backend/framewise/contracts/payloads.py`, `backend/framewise/config.py`; Create `backend/alembic/versions/<rev>_reference_search.py`; Test `backend/tests/db/test_reference_search_model.py`.

**Interfaces — Produces:** `ReferenceSearch` model; `PersonReference.bbox/image_w/image_h`; `ix_faces_match_scan`; `JobType.MATCH_REFERENCE`; `MatchReferencePayload(search_id:int)`; `Settings.ref_det_threshold`.

- [ ] **Step 1: Write the failing test** — `backend/tests/db/test_reference_search_model.py`:
```python
import json
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session
from framewise.db.models import Base, PersonReference, ReferenceSearch
from framewise.contracts.enums import JobType
from framewise.contracts.payloads import PAYLOAD_MODELS
from framewise.config import Settings

def _session():
    eng = create_engine("retired embedded database://"); Base.metadata.create_all(eng); return Session(eng), eng

def test_reference_has_bbox_and_dims():
    s, _ = _session()
    ref = PersonReference(status="ready", bbox=json.dumps([1.0,2.0,3.0,4.0]), image_w=640, image_h=480)
    s.add(ref); s.commit(); got = s.get(PersonReference, ref.id)
    assert json.loads(got.bbox) == [1.0,2.0,3.0,4.0] and got.image_w == 640 and got.image_h == 480

def test_reference_search_roundtrip():
    s, _ = _session()
    search = ReferenceSearch(reference_ids=json.dumps([1,2]), status="pending", scanned=0, total=0)
    s.add(search); s.commit(); got = s.get(ReferenceSearch, search.id)
    assert got.status == "pending" and json.loads(got.reference_ids) == [1,2]
    assert got.result is None and got.person_id is None

def test_faces_scan_index_exists():
    _, eng = _session()
    idx = {i["name"] for i in inspect(eng).get_indexes("faces")}
    assert "ix_faces_match_scan" in idx

def test_match_reference_job_type_and_payload():
    assert JobType.MATCH_REFERENCE.value == "match_reference"
    assert PAYLOAD_MODELS[JobType.MATCH_REFERENCE](search_id=5).search_id == 5

def test_ref_det_threshold_default():
    assert Settings().ref_det_threshold == 0.80
```

- [ ] **Step 2: Run to verify it fails** — `cd backend && . .venv/bin/activate && pytest tests/db/test_reference_search_model.py -v` → ImportError/AttributeError.

- [ ] **Step 3: Enum** — in `enums.py` add `MATCH_REFERENCE = "match_reference"` after `EMBED_REFERENCE`.

- [ ] **Step 4: Payload** — in `payloads.py` add `class MatchReferencePayload(BaseModel): search_id: int` and `JobType.MATCH_REFERENCE: MatchReferencePayload` to `PAYLOAD_MODELS`.

- [ ] **Step 5: Setting** — in `config.py` `Settings` add `ref_det_threshold: float = 0.80`.

- [ ] **Step 6: Models + index** — in `models.py`: add to `PersonReference` (after `failure_reason`):
```python
    bbox: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_w: Mapped[int | None] = mapped_column(nullable=True)
    image_h: Mapped[int | None] = mapped_column(nullable=True)
```
Add to `Face.__table_args__` a new index entry: `Index("ix_faces_match_scan", "quality_flags", "ignored")`. Add the new model after `PersonReference`:
```python
class ReferenceSearch(Base):
    __tablename__ = "reference_searches"
    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("people.id"), nullable=True)
    reference_ids: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(default="pending")
    scanned: Mapped[int] = mapped_column(default=0)
    total: Mapped[int] = mapped_column(default=0)
    result: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=lambda: datetime.now(UTC))
```
Match the file's existing `created_at` idiom (`utcnow` vs `datetime.now(UTC)`); ensure `Text`, `ForeignKey`, `Index`, `Mapped`, `mapped_column`, `datetime`, `UTC` are imported.

- [ ] **Step 7: Run model test** — `pytest tests/db/test_reference_search_model.py -v` → PASS (5 passed).

- [ ] **Step 8: Migration** — `alembic heads` to find current head, then create `backend/alembic/versions/<rev>_reference_search.py`:
```python
from alembic import op
import sqlalchemy as sa
revision = "c2d3e4f5a6b7"
down_revision = "<CURRENT_HEAD_FROM_alembic_heads>"
branch_labels = None; depends_on = None

def upgrade() -> None:
    op.add_column("person_references", sa.Column("bbox", sa.Text(), nullable=True))
    op.add_column("person_references", sa.Column("image_w", sa.Integer(), nullable=True))
    op.add_column("person_references", sa.Column("image_h", sa.Integer(), nullable=True))
    op.create_index("ix_faces_match_scan", "faces", ["quality_flags", "ignored"])
    op.create_table(
        "reference_searches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("person_id", sa.Integer(), sa.ForeignKey("people.id"), nullable=True),
        sa.Column("reference_ids", sa.Text(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("scanned", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("result", sa.Text(), nullable=True),
        sa.Column("failure_reason", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
    )

def downgrade() -> None:
    op.drop_table("reference_searches")
    op.drop_index("ix_faces_match_scan", table_name="faces")
    op.drop_column("person_references", "image_h")
    op.drop_column("person_references", "image_w")
    op.drop_column("person_references", "bbox")
```
> **Live-PG operator note:** `faces` is large on the live DB. Apply `ix_faces_match_scan` with `CREATE INDEX CONCURRENTLY` (outside the migration transaction) on Postgres to avoid a write-lock stall; the in-migration `create_index` is fine for retired embedded database/tests and small DBs.

- [ ] **Step 9: Verify migration round-trips on scratch retired embedded database** — `FRAMEWISE_DATABASE_URL="retired embedded database:///$(mktemp -u).db" alembic upgrade head` then `alembic downgrade -1` then `alembic upgrade head`. Expected: no error.

- [ ] **Step 10: Lint + commit**
```bash
cd backend && uvx ruff check --select F framewise/db/models.py framewise/contracts/enums.py framewise/contracts/payloads.py framewise/config.py
git add backend/framewise/db/models.py backend/framewise/contracts/enums.py backend/framewise/contracts/payloads.py backend/framewise/config.py backend/alembic/versions/ backend/tests/db/test_reference_search_model.py
git commit -m "feat(references): ReferenceSearch model, bbox/dims, scan index, MATCH_REFERENCE type"
```

---

## Task 2 (BE-2): Embed handler — store bbox/dims + reference-photo detection gate

**Files:** Modify `backend/framewise/faces/reference_handler.py`; Test `backend/tests/faces/test_reference_handler_gate.py`.

**Interfaces — Consumes:** `Settings.ref_det_threshold`, `pick_best_face`. **Produces:** success → row has `bbox`(JSON original-image bbox)/`image_w`/`image_h`; best face `< threshold` → `status="failed"`, `failure_reason="low_confidence"`.

- [ ] **Step 1: Read the handler, then write the failing test.** Read `reference_handler.py` to learn exactly how `embed_reference` obtains the decoded image (`img`), opens its session, and the no-face branch. Create `backend/tests/faces/test_reference_handler_gate.py` with a fake backend (no ML import) mirroring that setup. Contract assertions:
```python
# low-confidence (best det_score 0.5 < 0.80):  status=="failed", failure_reason=="low_confidence"
# high-confidence (0.92):                       status=="ready",
#   json.loads(bbox)==[10.0,20.0,110.0,140.0], image_w==640, image_h==480
```
Use a `_FakeBackend.process_frames([img]) -> [[_FakeFace(det_score, bbox, emb)]]` where `_FakeFace` has `.det_score, .bbox(np.float32), .embedding(np.float32), .aligned(112×112×3 uint8), .quality_flags=0`; monkeypatch `reference_handler._resolve_backend` to return it; encode a 480×640 JPEG via `cv2.imencode` for the stored REFERENCE artifact the handler decodes.

- [ ] **Step 2: Run to verify it fails** — `pytest tests/faces/test_reference_handler_gate.py -v`.

- [ ] **Step 3: Implement gate + capture.** In `embed_reference`, after `best = pick_best_face(faces)` and the no-face guard:
```python
    from framewise.config import get_settings  # local import; config has no ml deps
    h, w = img.shape[:2]
    threshold = get_settings().ref_det_threshold
    if best is None or float(best.det_score) < threshold:
        ref.status = "failed"
        ref.failure_reason = "no_face" if best is None else "low_confidence"
        ref.faces_detected = len(faces)
        # commit per existing pattern in this handler
        return
    # success path (keep existing artifact-encode + pack_embedding(l2_normalize(best.embedding)) + status="ready"):
    ref.bbox = json.dumps([float(x) for x in best.bbox.tolist()])
    ref.image_w = int(w); ref.image_h = int(h)
```
Ensure `import json` at top.

- [ ] **Step 4: Run gate test** — PASS (2 passed).

- [ ] **Step 5: No regressions** — `pytest tests/api/test_people_references_upload.py tests/api/test_people_references_status.py -v`. If a fixture used `det_score` in [0.65,0.80) and now fails as `low_confidence`, bump that fixture to ≥0.80 (the gate is intended) and note it in the report.

- [ ] **Step 6: Lint + commit**
```bash
cd backend && uvx ruff check --select F framewise/faces/reference_handler.py
git add backend/framewise/faces/reference_handler.py backend/tests/faces/test_reference_handler_gate.py
git commit -m "feat(references): gate reference photos on ref_det_threshold; store bbox + image dims"
```

---

## Task 3 (BE-3): Pure scoring module (vectorized)

**Files:** Create `backend/framewise/faces/reference_search.py`; Test `backend/tests/faces/test_reference_search.py`.

**Interfaces — Produces (NumPy-only):**
- `best_scores(query_vecs (Q,512), face_vecs (N,512)) -> (N,)` per-face max cosine; empty faces → empty.
- `fold_video_scores(video_ids (N,), scores (N,)) -> dict[int,(max_score,count)]` — **vectorized** (`np.maximum.at`/`np.add.at` over unique ids), not a Python loop.
- `VideoMatch` dataclass `video_id:int, score:float, tier:str, face_count:int`.
- `rank_video_matches(folded, floor, top_k) -> list[VideoMatch]` — drop `< floor`, tier via `tier_for_score`, sort `(-score, video_id)`, truncate.

- [ ] **Step 1: Write the failing test** — `backend/tests/faces/test_reference_search.py`:
```python
import numpy as np
from framewise.faces.reference_search import best_scores, fold_video_scores, rank_video_matches, VideoMatch
from framewise.faces.cluster_config import REF_FLOOR, REF_STRONG, REF_LIKELY

def _u(v): v = np.asarray(v, np.float32); return v/np.linalg.norm(v)

def test_best_scores_max_over_queries():
    q = np.stack([_u([1,0,0]), _u([0,1,0])])
    faces = np.stack([_u([1,0,0]), _u([0,0,1]), _u([1,1,0])])
    out = best_scores(q, faces)
    assert out.shape == (3,)
    assert out[0] == np.float32(1.0); assert out[1] < 0.01
    assert abs(out[2] - np.float32(0.70710677)) < 1e-5

def test_best_scores_empty():
    assert best_scores(np.stack([_u([1,0,0])]), np.zeros((0,3), np.float32)).shape == (0,)

def test_fold_video_scores_vectorized_max_and_count():
    vids = np.array([5,5,7], np.int64); scores = np.array([0.4,0.9,0.2], np.float32)
    f = fold_video_scores(vids, scores)
    assert abs(f[5][0]-0.9) < 1e-6 and f[5][1] == 2 and f[7][1] == 1

def test_rank_filters_sorts_truncates_and_tiers_boundaries():
    folded = {1:(np.float32(REF_STRONG+0.05),3), 2:(np.float32(REF_FLOOR-0.05),1), 3:(np.float32(REF_FLOOR+0.01),2)}
    out = rank_video_matches(folded, REF_FLOOR, 10)
    assert [m.video_id for m in out] == [1,3]
    assert out[0].tier == "strong" and isinstance(out[0], VideoMatch) and out[0].face_count == 3
    assert len(rank_video_matches(folded, REF_FLOOR, 1)) == 1
    # exact boundaries: == threshold is inclusive for the higher tier
    assert rank_video_matches({9:(np.float32(REF_STRONG),1)}, REF_FLOOR, 5)[0].tier == "strong"
    assert rank_video_matches({9:(np.float32(REF_LIKELY),1)}, REF_FLOOR, 5)[0].tier == "likely"
    assert rank_video_matches({9:(np.float32(REF_FLOOR),1)}, REF_FLOOR, 5)[0].tier == "possible"
```

- [ ] **Step 2: Run to verify it fails** — ModuleNotFoundError.

- [ ] **Step 3: Implement** — `backend/framewise/faces/reference_search.py`:
```python
"""Pure (NumPy-only) scoring for library-wide reference search. Cosine == dot."""
from __future__ import annotations
from dataclasses import dataclass
import numpy as np
from framewise.faces.reference import tier_for_score

@dataclass
class VideoMatch:
    video_id: int; score: float; tier: str; face_count: int

def best_scores(query_vecs: np.ndarray, face_vecs: np.ndarray) -> np.ndarray:
    if face_vecs.size == 0:
        return np.zeros((0,), np.float32)
    return (face_vecs @ query_vecs.T).max(axis=1).astype(np.float32)

def fold_video_scores(video_ids: np.ndarray, scores: np.ndarray) -> dict[int, tuple[float, int]]:
    if video_ids.size == 0:
        return {}
    uniq, inv = np.unique(video_ids, return_inverse=True)
    maxes = np.full(uniq.shape, -np.inf, dtype=np.float32)
    np.maximum.at(maxes, inv, scores.astype(np.float32))
    counts = np.zeros(uniq.shape, dtype=np.int64)
    np.add.at(counts, inv, 1)
    return {int(v): (float(maxes[i]), int(counts[i])) for i, v in enumerate(uniq.tolist())}

def rank_video_matches(folded: dict[int, tuple[float, int]], floor: float, top_k: int) -> list[VideoMatch]:
    rows = [VideoMatch(vid, float(score), tier_for_score(float(score)), count)
            for vid, (score, count) in folded.items() if score >= floor]
    rows.sort(key=lambda m: (-m.score, m.video_id))
    return rows[:top_k]
```
> If `tier_for_score`'s boundaries are exclusive on the high side, adjust the boundary-test expectations to match the real function (read `reference.py:tier_for_score`) — do not change the function; the test must reflect its actual contract.

- [ ] **Step 4: Run test** — PASS.

- [ ] **Step 5: No ML leak** — `python -c "import framewise.faces.reference_search,sys; assert not {'cv2','onnxruntime','insightface'} & set(sys.modules); print('clean')"`.

- [ ] **Step 6: Lint + commit**
```bash
cd backend && uvx ruff check --select F framewise/faces/reference_search.py
git add backend/framewise/faces/reference_search.py backend/tests/faces/test_reference_search.py
git commit -m "feat(references): pure vectorized NumPy scoring for library-wide video matching"
```

---

## Task 4 (BE-4): MATCH_REFERENCE handler — commits progress, crash-safe, idempotent

**Files:** Create `backend/framewise/faces/reference_search_handler.py`; Modify the handler-registration import site (mirror how `reference_handler` is imported so `@register` runs); Modify `backend/framewise/faces/reference_match.py` (add multi-query ranker); Test `backend/tests/faces/test_reference_search_handler.py`.

**Interfaces — Consumes:** BE-3 fns; `load_candidates`; `rank_clusters_for_references` (new, Step 1); `unpack_embedding`; models; `REF_FLOOR`. **Produces:** registered `match_reference(payload, ctx)` that **commits** `status=running`+`total` before scanning, commits `scanned` per page, commits the final `ready`+`result`, and on any exception commits `status=failed`,`failure_reason="error"` then re-raises. `no_query` when zero usable references. Idempotent (re-run recomputes from scratch).

**Why independent sessions:** the worker loop commits only the jobs row; handler ORM writes need their own commit to (a) persist results and (b) be visible to the polling API mid-job. Using short-lived `Session(bind=engine)` per read-page and per write avoids holding a long read-lock on `ctx["conn"]` (which would block the committing writes on retired embedded database). The heavy reads page by keyset so no cursor is held across commits.

- [ ] **Step 1: Add the multi-query cluster ranker (DRY).** In `reference_match.py` add:
```python
def rank_clusters_for_references(ref_vecs: np.ndarray, candidates: list[ClusterCand], top_k: int) -> list[ClusterMatch]:
    out: list[ClusterMatch] = []
    for c in candidates:
        if c.medoid_vecs.size == 0:
            continue
        score = float((c.medoid_vecs @ ref_vecs.T).max())
        if score < REF_FLOOR:
            continue
        out.append(ClusterMatch(cluster_id=c.cluster_id, version=c.version, score=score,
                                tier=tier_for_score(score), size=c.size, hero_sha=c.hero_sha,
                                sample_crops=c.sample_crops, video_count=c.video_count))
    out.sort(key=lambda m: (-m.score, m.cluster_id))
    return out[:top_k]
```
Refactor `rank_clusters_for_reference(ref_vec, candidates, top_k)` to `return rank_clusters_for_references(ref_vec[None, :], candidates, top_k)`. Run `pytest tests/faces/test_reference_match.py -v` → green.

- [ ] **Step 2: Write the failing test** — `backend/tests/faces/test_reference_search_handler.py`. Build a tiny library in retired embedded database (read `tests/faces/test_reference_candidates.py` for exact ORM cols): 1 `Video`; 1 `FaceCluster` (`status="unreviewed"`, `medoid_face_ids`); 2 `Face` (one emb ≈ query → strong, one orthogonal; both `quality_flags=0`, `ignored=False`, `embedding` set, linked to video+cluster); 1 `PersonReference` (`status="ready"`, `embedding`=query); 1 `ReferenceSearch` referencing it. Then run `match_reference({"search_id": sid}, {"conn": conn})`. Contract:
```python
# Persistence across connection: reopen a fresh Session (or new engine connection) before asserting.
# - status == "ready", scanned == total == 2
# - result["videos"] contains the matching video, tier "strong"
# - result["clusters"] contains the unreviewed cluster, tier "strong"
# - result["references"] == {"usable": 1, "total": 1}
```
Add three more tests:
```python
# test_no_query_fails: ReferenceSearch refs a PersonReference whose embedding is NULL -> status=="failed", failure_reason=="no_query"
# test_zero_faces_library: no Face rows -> status=="ready", total==0, percent path safe, result["counts"]["videos"]==0
# test_exception_marks_failed: monkeypatch a dependency to raise mid-scan -> status=="failed", failure_reason=="error" (not stuck "running")
```

- [ ] **Step 3: Run to verify it fails** — module missing.

- [ ] **Step 4: Implement the handler** — `backend/framewise/faces/reference_search_handler.py`:
```python
"""MATCH_REFERENCE: score the whole library against a search's photos. Per-video
matches are library-wide (read-only display); per-cluster suggestions are
un-named clusters only (poisoning guard). Progress is COMMITTED as we page."""
from __future__ import annotations
import json
import numpy as np
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from framewise.contracts.embeddings import unpack_embedding
from framewise.contracts.enums import JobType
from framewise.db.models import Face, PersonReference, ReferenceSearch, Video
from framewise.faces.cluster_config import REF_FLOOR
from framewise.faces.reference_candidates import load_candidates
from framewise.faces.reference_match import rank_clusters_for_references
from framewise.faces.reference_search import best_scores, fold_video_scores, rank_video_matches
from framewise.worker.registry import register

_CHUNK = 2000
_VIDEO_TOP_K = 200
_CLUSTER_TOP_K = 100
_SCAN_FILTER = (Face.embedding.is_not(None), Face.quality_flags == 0, Face.ignored == False)  # noqa: E712


@register(JobType.MATCH_REFERENCE)
def match_reference(payload: dict, ctx: dict) -> None:
    engine = ctx["conn"].engine
    sid = payload["search_id"]

    def write(**vals):
        with Session(bind=engine) as s:
            s.execute(update(ReferenceSearch).where(ReferenceSearch.id == sid).values(**vals))
            s.commit()

    with Session(bind=engine) as s:
        search = s.get(ReferenceSearch, sid)
        if search is None:
            return
        ref_ids = json.loads(search.reference_ids)
        person_id = search.person_id

    try:
        write(status="running")
        query_vecs, usable = _load_query_vecs(engine, ref_ids)
        if query_vecs.size == 0:
            write(status="failed", failure_reason="no_query")
            return

        with Session(bind=engine) as s:
            total = s.scalar(select(func.count(Face.id)).where(*_SCAN_FILTER)) or 0
        write(total=int(total), scanned=0)

        folded: dict[int, tuple[float, int]] = {}
        scanned, last_id = 0, 0
        while True:
            with Session(bind=engine) as s:
                rows = s.execute(
                    select(Face.id, Face.video_id, Face.embedding)
                    .where(*_SCAN_FILTER, Face.id > last_id)
                    .order_by(Face.id).limit(_CHUNK)
                ).all()
            if not rows:
                break
            vecs = np.stack([unpack_embedding(r[2]) for r in rows]).astype(np.float32)
            vids = np.array([int(r[1]) for r in rows], dtype=np.int64)
            part = fold_video_scores(vids, best_scores(query_vecs, vecs))
            for vid, (sc, cnt) in part.items():
                prev = folded.get(vid)
                folded[vid] = (max(prev[0], sc), prev[1] + cnt) if prev else (sc, cnt)
            scanned += len(rows)
            last_id = rows[-1][0]
            write(scanned=scanned)

        video_matches = rank_video_matches(folded, REF_FLOOR, _VIDEO_TOP_K)
        with Session(bind=engine) as s:
            videos_json = _decorate_videos(s, video_matches)
            candidates = load_candidates(s, exclude_person_id=person_id)
        cluster_matches = rank_clusters_for_references(query_vecs, candidates, _CLUSTER_TOP_K)
        clusters_json = [
            {"cluster_id": m.cluster_id, "version": m.version, "score": m.score, "tier": m.tier,
             "size": m.size, "hero_sha": m.hero_sha, "sample_crops": m.sample_crops,
             "video_count": m.video_count} for m in cluster_matches
        ]
        counts = {
            "videos": len(videos_json),
            "strong": sum(v["tier"] == "strong" for v in videos_json),
            "likely": sum(v["tier"] == "likely" for v in videos_json),
            "possible": sum(v["tier"] == "possible" for v in videos_json),
            "videos_truncated": len(rank_video_matches(folded, REF_FLOOR, 10**9)) > _VIDEO_TOP_K,
            "clusters_truncated": len(candidates) > _CLUSTER_TOP_K and len(clusters_json) == _CLUSTER_TOP_K,
        }
        result = {"videos": videos_json, "clusters": clusters_json, "counts": counts,
                  "references": {"usable": usable, "total": len(ref_ids)}}
        write(status="ready", scanned=scanned, result=json.dumps(result), failure_reason=None)
    except Exception:
        write(status="failed", failure_reason="error")
        raise


def _load_query_vecs(engine, ref_ids: list[int]) -> tuple[np.ndarray, int]:
    vecs = []
    with Session(bind=engine) as s:
        for r in s.scalars(select(PersonReference).where(PersonReference.id.in_(ref_ids))):
            if r.status == "ready" and r.embedding is not None:
                vecs.append(unpack_embedding(r.embedding))
    if not vecs:
        return np.zeros((0, 512), np.float32), 0
    return np.stack(vecs).astype(np.float32), len(vecs)


def _decorate_videos(s: Session, matches: list) -> list[dict]:
    if not matches:
        return []
    meta = {r[0]: r for r in s.execute(
        select(Video.id, Video.filename, Video.thumbnail_sha, Video.duration)
        .where(Video.id.in_([m.video_id for m in matches])))}
    out = []
    for m in matches:
        r = meta.get(m.video_id)
        out.append({"video_id": m.video_id, "filename": r[1] if r else "",
                    "thumbnail_sha": r[2] if r else None, "duration": r[3] if r else None,
                    "score": m.score, "tier": m.tier, "face_count": m.face_count})
    return out
```
Register the module where other face handlers register (grep for how `reference_handler` is imported — e.g. a `launcher.py`/`__init__` bootstrap): add `from framewise.faces import reference_search_handler  # noqa: F401`.

- [ ] **Step 5: Run handler tests** — PASS (4 tests). The persistence test must reopen a session before asserting (proves commit, not flush).

- [ ] **Step 6: Faces suite** — `pytest tests/faces/ -v` → PASS (incl. refactored `test_reference_match.py`).

- [ ] **Step 7: Lint + commit**
```bash
cd backend && uvx ruff check --select F framewise/faces/reference_search_handler.py framewise/faces/reference_match.py
git add backend/framewise/faces/reference_search_handler.py backend/framewise/faces/reference_match.py backend/tests/faces/test_reference_search_handler.py
# also the registration import site you edited
git commit -m "feat(references): MATCH_REFERENCE handler — committed progress, crash-safe, idempotent library scan"
```

---

## Task 5 (BE-5): API — search endpoints (dedupe/caps) + extended reference detail

**Files:** Modify `backend/framewise/api/routers/people.py`; Tests `backend/tests/api/test_people_searches.py`, `backend/tests/api/test_people_references_detail_fields.py`.

**Interfaces — Consumes:** `ReferenceSearch`, `PersonReference`, `Person`, `enqueue`, `JobType.MATCH_REFERENCE`. **Produces:** `POST /people/searches` (validate/dedupe/caps), `GET /people/searches/{id}`, extended `GET /people/references/{id}`.

> **Router idiom:** this router has NO `get_session` dependency. Every handler uses `with make_session_factory(get_engine())() as s:` + explicit `s.commit()`, and returns `ok({...})` / `JSONResponse(error(code,msg), status_code=...)`. Mirror `create_person` exactly. `enqueue(...)` only flushes — the surrounding `s.commit()` makes job + row durable together.

- [ ] **Step 1: Write the failing tests** — `test_people_searches.py`: create-enqueues (assert a `match_reference` job exists), reject-not-ready (`409`), reject-empty (`400`), reject `len>MAX_SEARCH_REFERENCES` (`400`), reject unknown `person_id` (`400`), **dedupe** (POST same `reference_ids` twice while first is `pending` → same `search_id`, second `deduped: true`, only ONE job), `GET` progress (`running` scanned 5/total 10 → `percent==50`, `result is None`), `GET` 404. `test_people_references_detail_fields.py`: a `PersonReference` with `image_sha`/`bbox`/`image_w`/`image_h` → detail returns them. Use `make_client(monkeypatch, tmp_path)` + ORM `Session(eng)` to seed. Confirm the full-image column is `image_sha`.

- [ ] **Step 2: Run to verify they fail.**

- [ ] **Step 3: Implement.** (a) Extend `GET /people/references/{id}` data with `image_sha`, `bbox` (`json.loads(ref.bbox) if ref.bbox else None`), `image_w`, `image_h`. (b) Add:
```python
from pydantic import BaseModel
MAX_SEARCH_REFERENCES = 20
MATCH_REFERENCE_PRIORITY = 150

class CreateSearchBody(BaseModel):
    reference_ids: list[int]
    person_id: int | None = None

@router.post("/people/searches")
def create_search(body: CreateSearchBody):
    if not body.reference_ids:
        return JSONResponse(error("bad_request", "no reference_ids"), status_code=400)
    if len(body.reference_ids) > MAX_SEARCH_REFERENCES:
        return JSONResponse(error("bad_request", f"max {MAX_SEARCH_REFERENCES} photos"), status_code=400)
    with make_session_factory(get_engine())() as s:
        if body.person_id is not None and s.get(Person, body.person_id) is None:
            return JSONResponse(error("bad_request", "unknown person"), status_code=400)
        found = {r.id: r for r in s.scalars(
            select(PersonReference).where(PersonReference.id.in_(body.reference_ids)))}
        for rid in body.reference_ids:
            if rid not in found:
                return JSONResponse(error("bad_request", f"unknown reference {rid}"), status_code=400)
            if found[rid].status != "ready":
                return JSONResponse(error("not_ready", f"reference {rid} not ready"), status_code=409)
        key = json.dumps(sorted(body.reference_ids))
        existing = s.scalars(
            select(ReferenceSearch).where(
                ReferenceSearch.status.in_(["pending", "running"]),
                ReferenceSearch.reference_ids == key,
            )).all()
        for e in existing:
            if e.person_id == body.person_id:
                return ok({"search_id": e.id, "status": e.status, "deduped": True})
        search = ReferenceSearch(reference_ids=key, person_id=body.person_id,
                                 status="pending", scanned=0, total=0)
        s.add(search); s.flush()
        enqueue(s, JobType.MATCH_REFERENCE, {"search_id": search.id}, priority=MATCH_REFERENCE_PRIORITY)
        s.commit()
        return ok({"search_id": search.id, "status": "pending", "deduped": False})

@router.get("/people/searches/{search_id}")
def get_search(search_id: int):
    with make_session_factory(get_engine())() as s:
        search = s.get(ReferenceSearch, search_id)
        if search is None:
            return JSONResponse(error("not_found", "search not found"), status_code=404)
        percent = round(100 * search.scanned / search.total) if search.total else 0
        return ok({"status": search.status, "scanned": search.scanned, "total": search.total,
                   "percent": percent, "person_id": search.person_id,
                   "failure_reason": search.failure_reason,
                   "result": json.loads(search.result) if search.result else None})
```
> Storing `reference_ids` as `json.dumps(sorted(...))` makes the dedupe key exact — the handler's `json.loads` already tolerates this. Add missing imports (`Person`, `ReferenceSearch`, `enqueue`, `JobType`, `BaseModel`) and confirm `select`, `ok`, `error`, `JSONResponse`, `make_session_factory`, `get_engine`, `json` are present.

- [ ] **Step 4: Run the tests** — PASS.

- [ ] **Step 5: People/reference suite** — `pytest tests/api/ -k "people or reference" -v` → PASS.

- [ ] **Step 6: Lint + commit**
```bash
cd backend && uvx ruff check --select F framewise/api/routers/people.py
git add backend/framewise/api/routers/people.py backend/tests/api/test_people_searches.py backend/tests/api/test_people_references_detail_fields.py
git commit -m "feat(references): search endpoints (create/poll, dedupe, caps, person_id validation) + ref detail fields"
```

---

## Task 6 (BE-6): Confirm ops — reference_ids[], array attach route, array-aware undo

**Files:** Modify `backend/framewise/faces/review.py`; Modify `backend/framewise/api/routers/people.py`; Modify `backend/framewise/api/client`-side contracts only as needed; Test `backend/tests/faces/test_reference_confirm_multi.py`.

**Interfaces — Consumes:** existing `create_person_from_reference` / `attach_reference` + the undo path. **Produces:** both ops accept `reference_ids: list[int]` (attach all; cover = first); the undo SNAPSHOT stores `reference_ids: list[int]` and undo detaches all (back-compat: read legacy `reference_id`); new route `POST /people/{person_id}/attach-references`.

- [ ] **Step 1: Read `review.py`** to capture the exact current signatures, the snapshot keys (`reference_id`), and the undo branch that detaches by `snap.get("reference_id")` and deletes `created_person_id`. Then write the failing test `backend/tests/faces/test_reference_confirm_multi.py` (use `tests/api/test_people_references_confirm.py` as fixture template). Contract:
```python
# create_person_from_reference(s, name="X", reference_ids=[r1,r2], cluster_ids=[], versions=[], set_cover=True) -> token
#   -> person "X" exists; r1.person_id == r2.person_id == person.id; person.cover_crop_sha == r1.crop_sha
# undo(s, token) -> BOTH r1 and r2 have person_id is None; person row deleted (no FK violation with foreign_keys=ON)
```

- [ ] **Step 2: Run to verify it fails.**

- [ ] **Step 3: Implement.** Change `create_person_from_reference` / `attach_reference` to accept `reference_ids: list[int]` (back-compat shim if a caller passes `reference_id`): loop and set `ref.person_id` for each ready ref; `cover_crop_sha` from the first ready ref when `set_cover`. Change BOTH snapshots to store `"reference_ids": reference_ids`. Change the undo branch to:
```python
    ids = snap.get("reference_ids") or ([snap["reference_id"]] if snap.get("reference_id") is not None else [])
    for rid in ids:
        ref = session.get(PersonReference, rid)
        if ref is not None:
            ref.person_id = None
```
Preserve the version-guarded cluster assignment + undo unchanged.

- [ ] **Step 4: Run the multi-ref test** — PASS (incl. undo detaches both).

- [ ] **Step 5: Add the array attach route + run confirm/poisoning suites.** In `people.py` add `POST /people/{person_id}/attach-references` (body `reference_ids/cluster_ids/versions/set_cover`) calling `attach_reference(..., reference_ids=...)`; keep the legacy single-path route. Update the create endpoint body to accept `reference_ids` (wrap legacy `reference_id`). Run:
`pytest tests/api/test_people_references_confirm.py tests/faces/test_reference_poisoning_guard.py -v` → PASS (guard still green).

- [ ] **Step 6: Lint + commit**
```bash
cd backend && uvx ruff check --select F framewise/faces/review.py framewise/api/routers/people.py
git add backend/framewise/faces/review.py backend/framewise/api/routers/people.py backend/tests/faces/test_reference_confirm_multi.py
git commit -m "feat(references): multi-photo confirm (array attach route) with array-aware undo"
```

---

## Task 7 (BE-7): Reaper — prune old reference_searches + result JSON

**Files:** Modify the existing reaper module (`backend/framewise/faces/reference_reaper.py` or wherever `reap_unattached_references` lives) + its wiring in `worker/loop.py::run_forever`; Test `backend/tests/faces/test_reference_search_reaper.py`.

**Interfaces — Produces:** `reap_old_searches(session, ttl_days=SEARCH_RESULT_TTL_DAYS) -> int` deleting terminal (`ready|failed`) `reference_searches` older than the TTL; called alongside the existing reap in `run_forever`.

- [ ] **Step 1: Read the existing reaper + its call site, then write the failing test** — `backend/tests/faces/test_reference_search_reaper.py`: seed two `ReferenceSearch` rows (one `ready` with `created_at` 30 days ago, one `ready` now), call `reap_old_searches(s, ttl_days=7)` → returns `1`, the old row is gone, the recent one remains; a `running` row older than TTL is NOT deleted.
> `datetime.now(UTC)` is fine in app/test code (the no-`Date.now` rule is for Workflow scripts only). Seed the old `created_at` explicitly.

- [ ] **Step 2: Run to verify it fails.**

- [ ] **Step 3: Implement** `reap_old_searches` (mirror the existing reaper's query/delete style; filter `status IN ('ready','failed')` AND `created_at < now - ttl`). Wire it into `run_forever` next to the existing `reap_unattached_references` call.

- [ ] **Step 4: Run the test** — PASS.

- [ ] **Step 5: Lint + commit**
```bash
cd backend && uvx ruff check --select F <reaper_module> framewise/worker/loop.py
git add <reaper_module> backend/framewise/worker/loop.py backend/tests/faces/test_reference_search_reaper.py
git commit -m "feat(references): reap terminal reference_searches past TTL"
```

---

## Task 8 (FE-1): Frontend contracts — models, client, hooks, URL search state, context

**Files:** Modify `frontend/src/lib/api/models.ts`, `client.ts`, `hooks/queries/people.ts`; Create `frontend/src/state/useActiveSearch.ts`, `frontend/src/state/MatchReviewContext.tsx`; Tests `frontend/src/hooks/queries/__tests__/searchHooks.test.tsx`, `frontend/src/state/__tests__/useActiveSearch.test.tsx`, `frontend/src/state/__tests__/MatchReviewContext.test.tsx`.

**Interfaces — Produces:** the model types; client `createSearch`, `fetchSearch`, `attachReferences`, widened `fetchReference`; hooks `useCreateSearch`, `useSearch`, widened `useReference`, `searchKeys`, `SEARCH_POLL_MS`; `useActiveSearch` (URL `?search=`); `MatchReviewProvider`/`useMatchReview` (modalOpen + personId only).

- [ ] **Step 1: Write the failing tests.** `searchHooks.test.tsx`: `useSearch(3)` calls `fetchSearch(3)`; `useCreateSearch().mutateAsync({reference_ids:[1,2]})` calls `createSearch({reference_ids:[1,2]})`. `useActiveSearch.test.tsx`: render inside `MemoryRouter initialEntries={["/people?search=42"]}` → `searchId === 42`; `setSearchId(7)` updates the URL to `?search=7`; `setSearchId(null)` removes the param. `MatchReviewContext.test.tsx`: provider exposes `modalOpen` default false, `setModalOpen(true)` flips it, `personId` passes through.

- [ ] **Step 2: Run to verify they fail.**

- [ ] **Step 3: Models** — add the 5 interfaces from Contracts verbatim (reuse existing `ReferenceStatus` union).

- [ ] **Step 4: Client** — add:
```typescript
import type { ReferenceDetail, SearchStatus } from "./models";
export function createSearch(body: { reference_ids: number[]; person_id?: number }) {
  return apiPost<{ search_id: number; status: string; deduped: boolean }>("/people/searches", body);
}
export function fetchSearch(id: number) { return apiGet<SearchStatus>(`/people/searches/${id}`); }
export function attachReferences(personId: number, body: {
  reference_ids: number[]; cluster_ids: number[]; versions: number[]; set_cover: boolean;
}) { return apiPost<{ undo_token: string }>(`/people/${personId}/attach-references`, body); }
```
Widen `fetchReference` generic to `ReferenceDetail`.

- [ ] **Step 5: Hooks** — in `people.ts`:
```typescript
import { createSearch, fetchSearch } from "@/lib/api/client";
import type { SearchStatus } from "@/lib/api/models";
export const SEARCH_POLL_MS = 1500;
export const searchKeys = { detail: (id: number) => ["searches", id] as const };
export function useCreateSearch() { return useMutation({ mutationFn: createSearch }); }
export function useSearch(id: number | null, opts?: { enabled?: boolean }) {
  return useQuery<SearchStatus>({
    queryKey: searchKeys.detail(id ?? -1),       // -1 never fetched (enabled=false); keep the guard
    queryFn: () => fetchSearch(id as number),
    enabled: (opts?.enabled ?? true) && id != null && id > 0,
    refetchInterval: (q) => { const s = q.state.data?.status; return s === "ready" || s === "failed" ? false : SEARCH_POLL_MS; },
  });
}
```
Widen `useReference` generic to `ReferenceDetail`. Update `useAttachReference` (and add a sibling `useAttachReferences` using `attachReferences`) — the modal (FE-4) uses the array form; have its `onSuccess` ALSO `invalidateQueries(searchKeys.detail(...))` in addition to the existing people/review/videos invalidations. (If threading the search id is awkward, invalidate `["searches"]` broadly.)

- [ ] **Step 6: `useActiveSearch`** — `frontend/src/state/useActiveSearch.ts`:
```typescript
import { useSearchParams } from "react-router-dom";
import { useCallback } from "react";
export function useActiveSearch() {
  const [params, setParams] = useSearchParams();
  const raw = params.get("search");
  const searchId = raw && /^\d+$/.test(raw) ? Number(raw) : null;
  const setSearchId = useCallback((id: number | null) => {
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      if (id == null) next.delete("search"); else next.set("search", String(id));
      return next;
    }, { replace: true });
  }, [setParams]);
  return { searchId, setSearchId };
}
```

- [ ] **Step 7: Context** — `frontend/src/state/MatchReviewContext.tsx`:
```tsx
import { createContext, useContext, useMemo, useState } from "react";
interface MatchReviewValue { modalOpen: boolean; setModalOpen: (o: boolean) => void; personId?: number; }
const Ctx = createContext<MatchReviewValue | null>(null);
export const MatchReviewTestContext = Ctx; // @internal — test seam
export function MatchReviewProvider({ personId, children }: { personId?: number; children: React.ReactNode }) {
  const [modalOpen, setModalOpen] = useState(false);
  const value = useMemo(() => ({ modalOpen, setModalOpen, personId }), [modalOpen, personId]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
export function useMatchReview(): MatchReviewValue {
  const v = useContext(Ctx);
  if (!v) throw new Error("useMatchReview must be used within MatchReviewProvider");
  return v;
}
```

- [ ] **Step 8: Run all FE-1 tests** — PASS.

- [ ] **Step 9: Typecheck + lint + commit**
```bash
cd frontend && pnpm tsc --noEmit && pnpm biome check src/lib/api/models.ts src/lib/api/client.ts src/hooks/queries/people.ts src/state
git add frontend/src/lib/api/models.ts frontend/src/lib/api/client.ts frontend/src/hooks/queries/people.ts frontend/src/state frontend/src/hooks/queries/__tests__/searchHooks.test.tsx
git commit -m "feat(web): search types/client/hooks, URL-backed active search, MatchReview context"
```

---

## Task 9 (FE-2): PhotosPanel — multi-upload, boxed thumbnails, remove + start-over

**Files:** Create `frontend/src/components/photos/PhotoThumb.tsx`, `PhotoRow.tsx`, `PhotosPanel.tsx`, `frontend/src/lib/imageValidation.ts`; Tests `PhotoThumb.test.tsx`, `PhotosPanel.test.tsx`.

**Interfaces — Consumes:** `useUploadReference`, `useReference`, `useDeleteReference`, `useCreateSearch`, `useActiveSearch`, `useMatchReview`, `artifactUrl`, `ReferenceDetail`. **Produces:** `<PhotosPanel/>` (reads `personId` from context, sets `searchId` via `useActiveSearch`); `<PhotoThumb reference/>` with bbox overlay; `<PhotoRow id onReady onRemove/>`.

- [ ] **Step 1: Extract shared validation** — `frontend/src/lib/imageValidation.ts` exporting `ALLOWED_IMAGE_TYPES = ["image/jpeg","image/png"]`, `MAX_IMAGE_BYTES = 15*1024*1024`, and `validateImageFile(file): string | null` (returns an error message or null). Reuse the existing constants/messages from `ReferenceUploadDialog.tsx` so the guard isn't lost when that file is deleted in FE-5.

- [ ] **Step 2: Write the failing PhotoThumb test** (bbox math) — `PhotoThumb.test.tsx`: `bbox=[64,48,192,240]`, `image_w=640`, `image_h=480` → `face-box` style `left:10%`, `top:10%`, `width:20%`, `height:40%`; src `/api/artifacts/reference/<sha>`; no box when `bbox` null.

- [ ] **Step 3: Run to verify it fails.**

- [ ] **Step 4: Implement PhotoThumb** — `frontend/src/components/photos/PhotoThumb.tsx`:
```tsx
import { artifactUrl } from "@/lib/format";
import type { ReferenceDetail } from "@/lib/api/models";
export function PhotoThumb({ reference }: { reference: ReferenceDetail }) {
  const src = artifactUrl("reference", reference.image_sha);
  const box = reference.bbox && reference.image_w && reference.image_h ? {
    left: `${(reference.bbox[0] / reference.image_w) * 100}%`,
    top: `${(reference.bbox[1] / reference.image_h) * 100}%`,
    width: `${((reference.bbox[2] - reference.bbox[0]) / reference.image_w) * 100}%`,
    height: `${((reference.bbox[3] - reference.bbox[1]) / reference.image_h) * 100}%`,
  } : null;
  return (
    <div className="relative overflow-hidden rounded-lg border bg-muted">
      {src ? <img src={src} alt="Reference photo" className="block w-full object-contain" />
           : <div className="aspect-square w-full bg-muted" />}
      {box && <span data-testid="face-box" aria-hidden="true"
        className="pointer-events-none absolute rounded-sm border-2 border-primary"
        style={box} />}
    </div>
  );
}
```
> Box is decorative (`aria-hidden`). Use a plain border (no heavy 9999px scrim — reviewers found it reads as "disabled" at thumbnail scale).

- [ ] **Step 5: Run PhotoThumb test** — PASS.

- [ ] **Step 6: Write the failing PhotosPanel test** — `PhotosPanel.test.tsx` (render in `QueryClientProvider`+`MemoryRouter`+`MatchReviewProvider`): (a) selecting two files calls `uploadReference` twice (`Promise.allSettled` fan-out); (b) once refs are `ready`, "Find videos" enables and clicking it calls `createSearch({reference_ids:[...]})` then the URL gains `?search=`; (c) a `failed` ref shows a removable error tile; (d) clicking a tile's remove calls `useDeleteReference` and drops it from the set. Mock `uploadReference`, `fetchReference`, `createSearch`, `deleteReference`.

- [ ] **Step 7: Run to verify it fails.**

- [ ] **Step 8: Implement PhotoRow + PhotosPanel.** `PhotoRow.tsx` polls one ref and reports readiness via **effect** (never during render) and renders states + a remove button:
```tsx
import { useEffect } from "react";
import { X } from "lucide-react";
import { useReference } from "@/hooks/queries/people";
import { PhotoThumb } from "./PhotoThumb";
export function PhotoRow({ id, onReady, onRemove }: {
  id: number; onReady: (id: number, ready: boolean) => void; onRemove: (id: number) => void;
}) {
  const { data } = useReference(id, { enabled: id > 0 });
  useEffect(() => { onReady(id, data?.status === "ready"); }, [id, data?.status, onReady]);
  return (
    <div className="group relative">
      <button type="button" aria-label="Remove photo" onClick={() => onRemove(id)}
        className="absolute right-1 top-1 z-10 flex size-5 items-center justify-center rounded-md border bg-background/90 opacity-0 shadow-sm transition group-hover:opacity-100 focus-visible:opacity-100">
        <X className="size-3" />
      </button>
      {!data || data.status === "pending" ? <div className="aspect-square animate-pulse rounded-lg bg-muted" />
        : data.status === "failed" ? (
          <div className="flex aspect-square items-center justify-center rounded-lg border border-destructive/40 bg-destructive/10 p-1 text-center text-[10px] text-destructive">
            {data.failure_reason === "low_confidence" ? "Face too unclear — try a sharper photo"
              : data.failure_reason === "no_face" ? "No face found" : "Couldn't process"}
          </div>
        ) : <PhotoThumb reference={data} />}
    </div>
  );
}
```
`PhotosPanel.tsx` owns `entries: number[]` + a derived `readySet`, fan-out upload with validation + `allSettled`, "Find videos", and "Start over":
```tsx
import { useRef, useState, useCallback } from "react";
import { Button } from "@/components/ui/button";
import { toast } from "sonner";
import { useUploadReference, useCreateSearch, useDeleteReference } from "@/hooks/queries/people";
import { useActiveSearch } from "@/state/useActiveSearch";
import { useMatchReview } from "@/state/MatchReviewContext";
import { validateImageFile } from "@/lib/imageValidation";
import { PhotoRow } from "./PhotoRow";

export function PhotosPanel() {
  const inputRef = useRef<HTMLInputElement>(null);
  const [entries, setEntries] = useState<number[]>([]);
  const [readySet, setReadySet] = useState<Set<number>>(new Set());
  const upload = useUploadReference();
  const createSearch = useCreateSearch();
  const del = useDeleteReference();
  const { setSearchId } = useActiveSearch();
  const { personId } = useMatchReview();

  const onReady = useCallback((id: number, ready: boolean) =>
    setReadySet((s) => { const n = new Set(s); ready ? n.add(id) : n.delete(id); return n; }), []);

  async function onFiles(files: FileList | null) {
    if (!files?.length) return;
    const results = await Promise.allSettled(Array.from(files).map(async (file) => {
      const err = validateImageFile(file); if (err) throw new Error(err);
      const form = new FormData(); form.append("file", file);
      return (await upload.mutateAsync(form)).reference_id;
    }));
    const ids: number[] = [];
    for (const r of results) r.status === "fulfilled" ? ids.push(r.value)
      : toast.error(r.reason?.message ?? "Upload failed");
    if (ids.length) setEntries((prev) => [...prev, ...ids]);
  }

  function onRemove(id: number) {
    del.mutate(id);
    setEntries((p) => p.filter((x) => x !== id));
    setReadySet((s) => { const n = new Set(s); n.delete(id); return n; });
  }
  function onStartOver() { entries.forEach((id) => del.mutate(id)); setEntries([]); setReadySet(new Set()); setSearchId(null); }
  async function onFind() {
    const ids = entries.filter((id) => readySet.has(id)); if (!ids.length) return;
    const { search_id } = await createSearch.mutateAsync(personId != null ? { reference_ids: ids, person_id: personId } : { reference_ids: ids });
    setSearchId(search_id);
  }
  const hasUnready = entries.length > 0 && readySet.size === 0;
  return (
    <aside data-testid="photos-panel" className="flex w-72 shrink-0 flex-col gap-3 rounded-xl border bg-card p-3">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Photos</h2>
        <div className="flex gap-1">
          {entries.length > 0 && <Button size="sm" variant="ghost" onClick={onStartOver}>Start over</Button>}
          <Button size="sm" variant="secondary" onClick={() => inputRef.current?.click()}>Add photos</Button>
        </div>
      </div>
      <input ref={inputRef} data-testid="photos-input" type="file" accept="image/jpeg,image/png" multiple className="sr-only" onChange={(e) => onFiles(e.target.files)} />
      <div className="grid grid-cols-2 gap-2">
        {entries.map((id) => <PhotoRow key={id} id={id} onReady={onReady} onRemove={onRemove} />)}
      </div>
      {entries.length === 0 && <p className="text-xs text-muted-foreground">Add one or more clear photos of a person to find their videos.</p>}
      {hasUnready && <p className="text-xs text-muted-foreground">No usable photos yet — add a clearer, front-facing one.</p>}
      <Button data-testid="find-videos" disabled={readySet.size === 0 || createSearch.isPending} onClick={onFind}>Find videos</Button>
    </aside>
  );
}
```
> Verify `useDeleteReference` exists + its mutate arg shape (read `people.ts`); adapt the `del.mutate(id)` call accordingly.

- [ ] **Step 9: Run PhotosPanel test** — PASS.

- [ ] **Step 10: Typecheck + lint + commit**
```bash
cd frontend && pnpm tsc --noEmit && pnpm biome check src/components/photos src/lib/imageValidation.ts
git add frontend/src/components/photos frontend/src/lib/imageValidation.ts
git commit -m "feat(web): PhotosPanel — multi-upload, boxed thumbnails, remove + start-over"
```

---

## Task 10 (FE-3): MatchProgressBanner — progress → Review CTA, zero/failed states, aria-live

**Files:** Create `frontend/src/components/photos/MatchProgressBanner.tsx`, `frontend/src/components/photos/__tests__/harness.tsx`; Test `MatchProgressBanner.test.tsx`.

**Interfaces — Consumes:** `useActiveSearch`, `useSearch`, `useMatchReview` (`setModalOpen`, `personId`), `useCreatePersonFromReference`/`useCreateSearch`. **Produces:** `<MatchProgressBanner/>` — single surface: nothing when no active search; running → progress row with `role="progressbar"`; ready+matches → "Found N videos that may match — [Review N matches]" (the folded-in CTA, no popover); ready+zero → "No matches" + "Create this person anyway" (create-mode only); failed → message + retry. A visually-hidden `aria-live="polite"` region narrates lifecycle.

- [ ] **Step 1: Harness + failing test.** `harness.tsx`: a `MatchReviewContextTestHarness` that wraps children in `MatchReviewTestContext.Provider` with overridable `{modalOpen,setModalOpen,personId}`, plus a `MemoryRouter` with an optional `?search=` initial entry, plus a `QueryClient`. The banner reads search data via `useSearch(searchId)`, so the test mocks `client.fetchSearch` to control status. `MatchProgressBanner.test.tsx`: (a) no `?search=` → renders nothing; (b) `fetchSearch` → running 50% → shows progress + `role="progressbar"` `aria-valuenow=50`; (c) ready, counts.videos=4 → shows "4 videos" + a `review-cta` button that calls `setModalOpen(true)`; (d) ready, counts.videos=0 → shows a "create anyway" affordance (no review CTA); (e) failed → message.

- [ ] **Step 2: Run to verify it fails.**

- [ ] **Step 3: Implement** — `MatchProgressBanner.tsx`:
```tsx
import { Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useActiveSearch } from "@/state/useActiveSearch";
import { useSearch } from "@/hooks/queries/people";
import { useMatchReview } from "@/state/MatchReviewContext";

export function MatchProgressBanner() {
  const { searchId } = useActiveSearch();
  const { data: search } = useSearch(searchId, { enabled: searchId != null });
  const { setModalOpen, personId } = useMatchReview();
  if (!searchId || !search) return null;

  const live = (msg: string) => (
    <span className="sr-only" role="status" aria-live="polite">{msg}</span>
  );

  if (search.status === "pending" || search.status === "running") {
    return (
      <div data-testid="match-banner" className="flex items-center gap-3 rounded-lg border bg-card px-4 py-2 text-sm">
        <Loader2 className="size-4 animate-spin text-muted-foreground" />
        <span>Scanning your library for matches…</span>
        <span role="progressbar" aria-valuenow={search.percent} aria-valuemin={0} aria-valuemax={100}
          className="ml-auto tabular-nums text-muted-foreground">{search.percent}%</span>
        {live(`Scanning library, ${search.percent} percent`)}
      </div>
    );
  }
  if (search.status === "failed") {
    return <div data-testid="match-banner" className="rounded-lg border border-destructive/40 bg-destructive/10 px-4 py-2 text-sm text-destructive">
      Match search failed{search.failure_reason ? `: ${search.failure_reason}` : ""}. Try another photo.{live("Search failed")}
    </div>;
  }
  const n = search.result?.counts.videos ?? 0;
  if (n === 0) {
    return <div data-testid="match-banner" className="flex items-center gap-3 rounded-lg border bg-card px-4 py-2 text-sm text-muted-foreground">
      No matching videos found.
      {personId == null && <Button data-testid="create-anyway" size="sm" variant="secondary" className="ml-auto" onClick={() => setModalOpen(true)}>Create this person anyway</Button>}
      {live("No matching videos found")}
    </div>;
  }
  return <div data-testid="match-banner" className="flex items-center gap-3 rounded-lg border bg-card px-4 py-2 text-sm">
    Found <strong>{n} videos</strong> that may match.
    <Button data-testid="review-cta" size="sm" className="ml-auto" onClick={() => setModalOpen(true)}>Review {n} match{n === 1 ? "" : "es"}</Button>
    {live(`Found ${n} matching videos`)}
  </div>;
}
```

- [ ] **Step 4: Run test** — PASS.

- [ ] **Step 5: Typecheck + lint + commit**
```bash
cd frontend && pnpm tsc --noEmit && pnpm biome check src/components/photos/MatchProgressBanner.tsx
git add frontend/src/components/photos/MatchProgressBanner.tsx frontend/src/components/photos/__tests__/harness.tsx frontend/src/components/photos/__tests__/MatchProgressBanner.test.tsx
git commit -m "feat(web): single match banner — progress, Review CTA, zero/failed states, aria-live"
```

---

## Task 11 (FE-4): ReviewMatchesModal — widened faces (actionable) + videos (preview) + confirm

**Files:** Create `frontend/src/components/photos/ReviewMatchesModal.tsx`; Test `ReviewMatchesModal.test.tsx`.

**Interfaces — Consumes:** `useActiveSearch`, `useSearch`, `useMatchReview` (`modalOpen`, `setModalOpen`, `personId`), `useCreatePersonFromReference`, `useAttachReferences`, `CandidateTile`, `artifactUrl`, `SearchResult`, shadcn `Dialog`. **Produces:** `<ReviewMatchesModal/>` (`max-w-5xl`), two regions with **distinct weight**: LEFT (wider) "Detected faces" — un-named cluster matches grouped by tier as selectable `CandidateTile`s (the actionable surface, with text tier labels); RIGHT (narrower) "Videos where this person likely appears" — read-only `SearchVideoMatch` cards (`data-testid="match-video-card"`, thumbnail via `artifactUrl("thumbnails", v.thumbnail_sha)`, filename + text tier badge, framed "Preview — tagging the faces will link these"). Footer: name input (create) / person name (enrich), "Set as cover photo", a truncation note when `counts.*_truncated`, and a primary button. Confirm calls create (create mode) or `useAttachReferences` (enrich) with selected `{cluster_ids, versions}` + the search's reference_ids + `set_cover`; on success invalidates `searchKeys` + people/review/videos, closes the modal, and `setSearchId(null)`.

- [ ] **Step 1: Write the failing test** — `ReviewMatchesModal.test.tsx` (render with `QueryClient`+`MemoryRouter ?search=1`+harness `modalOpen:true`, mock `fetchSearch` to return the result doc with 1 cluster + 2 videos): (a) shows "Detected faces" + a videos region with exactly 2 `match-video-card`s; (b) create mode (`personId` undefined) → `confirm-match` disabled until a name is typed; (c) enrich mode (`personId=5`) → primary enabled, label includes the person flow; (d) tier rendered as text ("Strong"/"Likely"), not color-only.

- [ ] **Step 2: Run to verify it fails.**

- [ ] **Step 3: Implement.** Read `ReferenceUploadDialog.tsx` for the tier-grouping + `TIER_LABEL` + create/attach payload shapes, then build the modal. Layout: `DialogContent className="max-w-5xl"`; a grid `md:grid-cols-[2fr_1fr]` (faces wider). Faces: group `search.result.clusters` by tier, render selectable `CandidateTile` (`kind={c.hero_sha ? "hero_crops" : "crops"}`, `imgSha={c.hero_sha ?? c.sample_crops[0] ?? ""}`), track selected `{cluster_id, version}` in state; header "Select the face groups that are this person"; empty state when no clusters: "No new face groups to tag — we'll still link the videos." Videos: map `search.result.videos` to bespoke cards (do NOT reuse `VideoCard` — its props differ); helper text "Preview — tagging the face groups links these." Title/CTA copy: create → "Add person from these photos" / primary "Create {name}" (disabled until name); enrich → "Tag {personName}" / primary "Tag {personName}". Include "Set as cover photo" (default true) and the truncation note. On confirm success: invalidate + `setModalOpen(false)` + `setSearchId(null)`. Manage focus: name input (create) or first face / Confirm (enrich) on open; return focus to the banner CTA on close (rely on Radix `Dialog`'s default return-focus to the trigger; since the trigger is the banner button, this works).

- [ ] **Step 4: Run test** — PASS.

- [ ] **Step 5: Typecheck + lint + commit**
```bash
cd frontend && pnpm tsc --noEmit && pnpm biome check src/components/photos/ReviewMatchesModal.tsx
git add frontend/src/components/photos/ReviewMatchesModal.tsx frontend/src/components/photos/__tests__/ReviewMatchesModal.test.tsx
git commit -m "feat(web): widened ReviewMatchesModal — actionable faces + read-only video preview + confirm"
```

---

## Task 12 (FE-5): Wire into People & PersonDetail; retire old dialog; keep entry points

**Files:** Modify `frontend/src/app/People.tsx`, `frontend/src/app/PersonDetail.tsx`, and any `ReferenceUploadDialog` consumers (PersonCard); Delete `frontend/src/components/ReferenceUploadDialog.tsx` (+ its test) once no consumer remains; Update `People.entrypoints.test.tsx`, `PersonDetail.test.tsx`; Test `frontend/src/app/__tests__/People.matchflow.test.tsx`.

**Interfaces — Consumes:** `MatchReviewProvider`, `PhotosPanel`, `MatchProgressBanner`, `ReviewMatchesModal`, `useActiveSearch`.

- [ ] **Step 1: Affordance inventory (do this first).** Read `People.entrypoints.test.tsx` + `PersonDetail.test.tsx` and list every behavior the old dialog provided: (a) header "Add person from photo" (create), (b) card "Find more / set photo for {name}" (enrich, seeded `personId`), (c) "See in library" nav. Map each to its new owner: (a)+(b) → the `PhotosPanel` ("Add photos"; on a Person page the panel is enrich-seeded via `personId`); create-with-name happens in `ReviewMatchesModal`. (c) "See in library" → keep the existing nav link (do NOT drop it). Record this mapping in the task report.

- [ ] **Step 2: Write the failing integration test** — `People.matchflow.test.tsx`: render `People` in app providers (mock `usePeople` empty; spy `uploadReference`/`fetchReference`/`createSearch`/`fetchSearch`). Drive: select a file in the panel → "Find videos" → assert `match-banner` appears → `fetchSearch` resolves ready (counts.videos=3) → assert `review-cta` appears → click → assert the modal opens.

- [ ] **Step 3: Run to verify it fails.**

- [ ] **Step 4: Wire People.tsx.** Wrap the page body in `<MatchReviewProvider>`. Layout: a flex row — existing list/grid as the main column, `<PhotosPanel/>` as a right rail (`hidden lg:flex`); on `< lg`, the header keeps a visible "Add photos" button (reusing the existing add-from-photo slot) that reveals the panel as a stacked section above the grid (non-goal: a polished drawer). Above the grid render `<MatchProgressBanner/>`. Mount `<ReviewMatchesModal/>` once. Remove the old `ReferenceUploadDialog` usage. Keep the existing review-queue banner + "See in library" links intact.

- [ ] **Step 5: Wire PersonDetail.tsx.** Wrap in `<MatchReviewProvider personId={personId}>`. Add `<PhotosPanel/>` as a right rail + the `< lg` "Add photos" fallback. Render `<MatchProgressBanner/>` near the header. Mount `<ReviewMatchesModal/>`. Remove the old dialog usage; keep the delete-reference + videos sections.

- [ ] **Step 6: Delete the obsolete dialog.** `grep -rn "ReferenceUploadDialog" src`; when only its own files remain, delete `ReferenceUploadDialog.tsx` (+ its test). Keep `CandidateTile`. **Rewrite** (do not delete) `People.entrypoints.test.tsx` + `PersonDetail.test.tsx` to assert the NEW flow per the Step 1 mapping (add-photos entry present, enrich seeded on Person page, "See in library" still present).

- [ ] **Step 7: Run targeted + full FE suite** — `pnpm vitest run src/app/__tests__/People.matchflow.test.tsx && pnpm vitest run` → PASS.

- [ ] **Step 8: Typecheck + build + lint + commit**
```bash
cd frontend && pnpm tsc --noEmit && pnpm build && pnpm biome check src/app/People.tsx src/app/PersonDetail.tsx
git add -A frontend/src
git commit -m "feat(web): wire Photos panel + banner + matches modal into People & PersonDetail; retire upload dialog"
```

---

## Task 13: End-to-end smoke + docs

**Files:** Create `backend/tests/api/test_search_smoke.py`; Update/Create the v3 spec section.

- [ ] **Step 1: Backend smoke (create → handler → poll, no ML).** `test_search_smoke.py`: build a tiny library in the test DB (1 video, 1 unreviewed cluster, faces w/ embeddings, 1 ready PersonReference); `POST /people/searches`; run `match_reference` directly against the engine (as in Task 4); `GET /people/searches/{id}` → `status=="ready"`, `result.counts.videos >= 1`, `result.references.usable == 1`. Also assert a confirm via `POST /people` (create with `reference_ids`) then `GET` the search again is unaffected (frozen snapshot) — and the new person owns the selected cluster only.

- [ ] **Step 2: Full backend suite** — `cd backend && . .venv/bin/activate && pytest -q` → PASS.

- [ ] **Step 3: Spec doc** — append a v3 section to `docs/superpowers/specs/2026-06-20-people-reference-image-design.md` (or create `2026-06-21-photo-review-refinement-design.md`): async `reference_searches` + `MATCH_REFERENCE` (committed progress), the panel→banner→modal flow (popover removed), `ref_det_threshold` gate, whole-library video results vs un-named-only cluster suggestions (poisoning guard reaffirmed), dedupe/caps/priority, reaper/TTL, the new endpoints + result schema, and the non-goals.

- [ ] **Step 4: Commit**
```bash
git add docs/superpowers backend/tests/api/test_search_smoke.py
git commit -m "test(references): end-to-end search smoke; docs: v3 photo-review refinement"
```

---

## Self-Review (v2)

**Requirement coverage:**
1. Photos panel (full-image thumbs + bbox, multi-upload, remove/start-over) → FE-2 + BE-2 (bbox/dims) + BE-5 (detail fields). ✓
2. Higher detection threshold → BE-1 (setting) + BE-2 (gate `low_confidence`). ✓
3. Background matching + non-blocking progress banner → BE-1 (table/type/index) + BE-3 + BE-4 (committed progress) + BE-5 (create) + FE-3 (banner). ✓
4. FE↔BE polling + Review CTA when matches ready → BE-5 (`GET …/searches`) + FE-1 (`useSearch` poll, URL state) + FE-3 (CTA folded into banner; zero/failed paths). ✓
5. Review CTA opens widened modal (faces + videos), CTA on People/name pages → FE-4 (modal) + BE-6 (multi-ref confirm + array undo) + FE-5 (both pages, entry points preserved). ✓

**Review findings folded in:** commit-not-flush (BE-4) · scan index (BE-1) · array undo + array attach route (BE-6) · real router idiom + dedupe + caps + person_id validation + low priority (BE-5) · vectorized fold + created_at server_default + boundary/zero tests (BE-3/4) · popover removed → banner CTA + aria-live + progressbar (FE-3) · URL search state (FE-1) · useEffect/derived readiness + allSettled + shared validation + remove/start-over (FE-2) · modal IA/copy/empty-states/invalidate-on-confirm + truncation note (FE-4) · reaper/TTL (BE-7) · entry-point preservation, not deletion (FE-5) · non-goals + metrics (header).

**Type consistency:** `tier` union, `reference_ids: list[int]`, `percent`, `image_sha`/`bbox`/`image_w`/`image_h`, `searchKeys`/`SEARCH_POLL_MS`, `result` doc shape (incl. `counts.*_truncated`, `references`) all consistent across BE and FE tasks. No placeholders; the two "read current code first" anchors (BE-2 image-read idiom, BE-6 op signatures, BE-7 reaper style) carry pinned contract assertions.
