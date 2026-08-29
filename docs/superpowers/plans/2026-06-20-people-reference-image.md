# Reference-Image Person Search & Tagging — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Upload a reference photo of a person to discover matching videos (grouped by cluster), confirm them onto a new or existing person, and keep the photo as the person's cover + a stored reference embedding.

**Architecture:** API streams + validates the upload and enqueues an `EMBED_REFERENCE` worker job (the API image is ml-free; only the worker has cv2/insightface). The worker decodes (with bomb/dimension caps), embeds via the existing inference seam, and stores artifacts + embedding. The frontend polls reference status, then ranks existing **unreviewed** clusters by medoid-max cosine into tiers; the user confirms whole clusters via new atomic, version-guarded, undoable review ops. References feed the *suggestion* path only — never auto-assign/auto-merge.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, numpy, OpenCV/InsightFace (worker only, `[ml]` extra), pytest. Frontend: React, React Query, TypeScript, shadcn/ui, Vite, vitest/RTL.

## Global Constraints

- **ml-free API boot:** never import cv2/insightface/onnxruntime/sklearn at module top-level in any module the API imports. Defer ML imports inside functions (pattern: `api/routers/faces.py:88`). The new `faces/reference.py` and `faces/reference_match.py` must be importable without ML deps where they sit on API paths; ML-using code lives in the worker handler.
- **Embeddings:** 512-d float32, L2-normalized. Always store via `contracts/embeddings.pack_embedding` (validates shape) after `l2_normalize`; read via `unpack_embedding`. Cosine == dot (all vecs unit).
- **Thresholds:** reference-specific constants `REF_STRONG=0.45`, `REF_LIKELY=0.38`, `REF_FLOOR=0.32` in `faces/cluster_config.py` (named separately from in-video `ASSIGN_COS`/`SUGGEST_*` so calibration can move them independently).
- **References never poison auto paths:** `assign_online` and `auto_merge` must NOT see reference embeddings. Only the suggestion ranking + the user-initiated reference search use them.
- **API envelope:** every endpoint returns `contracts.envelope.ok(...)` / `error(code, msg)`. Wrap all id lookups in `except (OverflowError, ValueError)` → `404` (pattern: `people.py:53`, `faces.py:155`). No stack traces / absolute paths in errors or logs; log SHA + counts only.
- **Version guard:** confirm ops take `versions[]` parallel to `cluster_ids[]`; reuse `review._check_version`. Conflict → `409 cluster_superseded`.
- **Commits:** small, frequent, conventional-commit style. NO `Co-Authored-By` / AI-attribution footers (per project rule).
- **Alembic head:** new migration `down_revision = 'a2b3c4d5e6f7'` (current single head).
- **Tests:** TDD — failing test first. Backend: `backend/.venv/bin/pytest`. Run from `backend/`. License-clean face fixtures only; never commit data/models/secrets.
- **Image limits:** `MAX_REFERENCE_BYTES = 15 * 1024 * 1024`; `MAX_REFERENCE_PIXELS = 50_000_000`; `MAX_REFERENCE_SIDE = 8192`. JPEG/PNG only (magic-byte sniff). Constants in `faces/reference.py`.

---

## Stage 1 — Data model, migration, artifact kind, purge wiring

### Task 1: `REFERENCE` artifact kind

**Files:**
- Modify: `backend/framewise/contracts/paths.py` (add enum member)
- Test: `backend/tests/test_paths.py` (add case; create if absent)

**Interfaces:**
- Produces: `ArtifactKind.REFERENCE` with value `"reference"`; `artifact_path(data_dir, ArtifactKind.REFERENCE, sha)` → `…/artifacts/reference/{sha}.jpg`.

- [ ] **Step 1: Failing test** — assert `ArtifactKind.REFERENCE.value == "reference"` and `artifact_path(tmp, ArtifactKind.REFERENCE, "ab"*32)` ends with `artifacts/reference/{sha}.jpg`; assert an invalid sha raises (reuse existing validator).
- [ ] **Step 2: Run** `backend/.venv/bin/pytest tests/test_paths.py -v` → FAIL (no REFERENCE).
- [ ] **Step 3: Implement** — add `REFERENCE = "reference"` to `ArtifactKind`.
- [ ] **Step 4: Run** → PASS. Also run `pytest tests/ -k paths` to confirm no enum-exhaustiveness test broke.
- [ ] **Step 5: Commit** `feat(artifacts): add REFERENCE artifact kind`.

### Task 2: `PersonReference` model + `Person.cover_crop_sha`

**Files:**
- Modify: `backend/framewise/db/models.py`
- Test: `backend/tests/test_models_person_reference.py`

**Interfaces:**
- Produces: `PersonReference` ORM model with columns from spec §5.1 (`id, person_id (nullable FK people.id), status, failure_reason, embedding (LargeBinary nullable), crop_sha, image_sha, det_score, quality_flags, faces_detected, created_at`); `Person.cover_crop_sha` (String nullable). Table name `person_references`.

- [ ] **Step 1: Failing test** — create a `Person`, a `PersonReference(person_id=None, status="pending")`, commit, reload; assert defaults (status persisted, nullable cols None). Assert `Person.cover_crop_sha` defaults None and is settable. Use the test DB fixture/session factory used by existing model tests (check `tests/conftest.py`).
- [ ] **Step 2: Run** → FAIL (model missing).
- [ ] **Step 3: Implement** model + column, mirroring style of existing models (timestamps via the same default used by `Face`/`Person`). `created_at` server/py default like existing.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(db): PersonReference model + Person.cover_crop_sha`.

### Task 3: Alembic migration

**Files:**
- Create: `backend/framewise/alembic/versions/<rev>_person_references.py`
- Test: `backend/tests/test_alembic_upgrade.py` (extend if it enumerates tables/columns)

**Interfaces:**
- Consumes: models from Task 2.
- Produces: migration `revision` (any new hex), `down_revision='a2b3c4d5e6f7'`; `upgrade()` creates `person_references` + adds `people.cover_crop_sha`; `downgrade()` reverses (use `op.batch_alter_table` for the retired embedded database `drop_column`).

- [ ] **Step 1: Failing test** — assert `alembic upgrade head` then `downgrade -1` round-trips with the new table present after upgrade. If the existing test already does a generic head round-trip, add an assertion that `person_references` exists post-upgrade and is gone post-downgrade.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest tests/test_alembic_upgrade.py -v` → FAIL.
- [ ] **Step 3: Implement** migration. `create_table('person_references', …)` with the FK to `people.id` and indexes `(person_id)`, `(status, created_at)`; `add_column('people', sa.Column('cover_crop_sha', sa.String(), nullable=True))`. `downgrade()` drops the column (batch) + table.
- [ ] **Step 4: Run** → PASS. Also `backend/.venv/bin/alembic heads` → single head = new rev.
- [ ] **Step 5: Commit** `feat(db): migration for person_references + cover_crop_sha`.

### Task 4: Purge wiring for REFERENCE artifacts

**Files:**
- Modify: `backend/framewise/sources/service.py` (`_purge` / `still_referenced` logic — read the file first)
- Test: `backend/tests/test_sources_purge_reference.py`

**Interfaces:**
- Consumes: `ArtifactKind.REFERENCE`, `PersonReference`.
- Produces: purge logic also unlinks REFERENCE/CROP artifacts owned solely by purged references; `still_referenced` accounts for `person_references.image_sha`/`crop_sha`.

- [ ] **Step 1: Failing test** — seed a `PersonReference` with `image_sha`; run the purge path for its owning content; assert the REFERENCE artifact is removed when no other row references the sha, and kept when another `PersonReference` shares it.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** — extend purge to include reference shas in the reference-count check before unlinking. Follow the existing `still_referenced` pattern exactly.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(sources): include reference artifacts in purge accounting`.

---

## Stage 2 — Pure cores (no ML import)

### Task 5: Reference thresholds + best-face selection

**Files:**
- Modify: `backend/framewise/faces/cluster_config.py` (add `REF_STRONG`, `REF_LIKELY`, `REF_FLOOR`, image caps optional here)
- Create: `backend/framewise/faces/reference.py`
- Test: `backend/tests/faces/test_reference.py`

**Interfaces:**
- Produces:
  - `cluster_config.REF_STRONG=0.45`, `REF_LIKELY=0.38`, `REF_FLOOR=0.32`.
  - `reference.MAX_REFERENCE_BYTES`, `MAX_REFERENCE_PIXELS`, `MAX_REFERENCE_SIDE`.
  - `reference.sniff_image_kind(head: bytes) -> str | None` → `"jpeg"`/`"png"`/None (magic bytes; JPEG `FF D8 FF`, PNG `89 50 4E 47 0D 0A 1A 0A`). Pure, no PIL.
  - `reference.pick_best_face(faces: list[FaceResult]) -> FaceResult | None` — prefer `quality_flags == 0`; within the chosen pool (or all faces if none pass) pick max bbox area, tie-break `det_score`. Returns None only for empty input. (Does NOT treat all-flagged as no-face.)
  - `reference.tier_for_score(score: float) -> str | None` → `"strong"/"likely"/"possible"/None`.

- [ ] **Step 1: Failing tests** — `sniff_image_kind` for jpeg/png/garbage; `pick_best_face` with: empty→None; one flagged face→that face; two passing faces→larger bbox; passing vs flagged→passing wins even if smaller; all flagged→largest still returned. `tier_for_score` at 0.50/0.45/0.40/0.38/0.33/0.32/0.31 boundaries. Use a tiny `FaceResult`-like fixture (construct real `FaceResult` from `faces.pipeline` with dummy arrays; `bbox` is `[x1,y1,x2,y2]`).
- [ ] **Step 2: Run** `backend/.venv/bin/pytest tests/faces/test_reference.py -v` → FAIL.
- [ ] **Step 3: Implement** `reference.py` (only stdlib + numpy + import of `FaceResult` type + `QualityFlag`). Add config constants.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(faces): reference thresholds + best-face/sniff helpers (pure)`.

### Task 6: Cluster match ranking (medoid-max)

**Files:**
- Create: `backend/framewise/faces/reference_match.py`
- Test: `backend/tests/faces/test_reference_match.py`

**Interfaces:**
- Consumes: `reference.tier_for_score`, `similarity.cosine_to_refs`.
- Produces:
  - `@dataclass ClusterMatch: cluster_id:int; version:int; score:float; tier:str; size:int; hero_sha:str|None; sample_crops:list[str]; video_count:int`.
  - `rank_clusters_for_reference(ref_vec: np.ndarray, candidates: list[ClusterCand], top_k: int) -> list[ClusterMatch]` where `ClusterCand` is a small dataclass/namedtuple carrying `cluster_id, version, size, hero_sha, sample_crops, video_count, medoid_vecs: np.ndarray (M,512)`. Score = `max(medoid_vecs @ ref_vec)`. Drop scores `< REF_FLOOR`. Sort desc, take `top_k`. Tier via `tier_for_score`.

- [ ] **Step 1: Failing tests** — build 3 synthetic candidates with unit medoid vecs at known cosines to `ref_vec` (use orthogonal basis + scaled mixes; remember to re-normalize); assert ordering desc, sub-floor dropped, tiers correct, `top_k` truncation, empty input→[]. Test medoid-max picks the best of multiple medoids.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `reference_match.py` (numpy + similarity only; NO sklearn/cv2).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(faces): medoid-max cluster ranking for a reference vector`.

### Task 7: Candidate loader (DB → ClusterCand)

**Files:**
- Create: `backend/framewise/faces/reference_candidates.py` (DB glue, kept separate from pure ranking)
- Test: `backend/tests/faces/test_reference_candidates.py`

**Interfaces:**
- Consumes: `FaceCluster`, `Face`, `ClusterCand`.
- Produces: `load_candidates(session, exclude_person_id: int | None) -> list[ClusterCand]` — clusters `status=='unreviewed'`, excluding `exclude_person_id`'s clusters; for each, load medoid face embeddings (`json.loads(cluster.medoid_face_ids)` → faces with `quality_flags==0`, `embedding` not null), `size`, `hero_sha` (cluster.hero_sha if present else None), `sample_crops` (up to 4 medoid crop_shas), `video_count` (distinct video ids among cluster faces). Skip clusters with no usable medoid vectors. (No ML import — pure SQLAlchemy + numpy.)

- [ ] **Step 1: Failing test** — seed two unreviewed clusters (one belonging to a person to exclude), faces with embeddings + medoid_face_ids; assert excluded cluster absent, medoid_vecs shape correct, sample_crops ≤4, video_count distinct.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** loader.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(faces): load unreviewed clusters as reference-match candidates`.

---

## Stage 3 — Worker job (ML lives here)

### Task 8: `EMBED_REFERENCE` job type + payload

**Files:**
- Modify: `backend/framewise/contracts/enums.py` (`JobType.EMBED_REFERENCE = "embed_reference"`)
- Modify: `backend/framewise/contracts/payloads.py` (validator for the new type — read the file for the existing pattern)
- Test: `backend/tests/test_payloads.py`

**Interfaces:**
- Produces: `JobType.EMBED_REFERENCE`; `validate_payload(JobType.EMBED_REFERENCE, {"reference_id": int})` passes; missing/extra/wrong-type → raises like other types.

- [ ] **Step 1: Failing test** — valid payload passes; `{}` raises; `{"reference_id":"x"}` raises.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** enum + validator entry.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(jobs): EMBED_REFERENCE job type + payload validation`.

### Task 9: Reference embed handler

**Files:**
- Create: `backend/framewise/worker/handlers/embed_reference.py` (match existing handler module layout — check `worker/handlers/` or wherever `@register(JobType.EMBED_FACES)` lives)
- Modify: handler import/registration aggregator (so `@register` runs at worker import)
- Create: `backend/framewise/media/reference_store.py` (pending-temp read/write + artifact save) OR fold into handler if small
- Test: `backend/tests/worker/test_embed_reference.py`

**Interfaces:**
- Consumes: `reference.pick_best_face`, image caps, `backends.resolve_inference_backend` (find the factory that returns the configured Local/RemoteBackend — used by `detect_faces`), `contracts/embeddings`, `ArtifactKind`, `media/artifacts.save_image_bytes`.
- Produces: handler `embed_reference(payload, ctx)` registered for `JobType.EMBED_REFERENCE`. Reads pending temp bytes for `reference_id`, decodes with cv2 (lazy import) enforcing pixel caps, runs `backend.process_frames([img])`, picks best face. On success: writes REFERENCE (re-encoded jpeg of the decoded original) + CROP (aligned crop) artifacts, sets row `embedding/crop_sha/image_sha/det_score/quality_flags/faces_detected/status='ready'`, deletes temp. No face → `status='failed', failure_reason='no_face'`. Decode/oversize → `failed` with reason. `RemoteUnavailable` propagates (loop releases).

- [ ] **Step 1: Failing test** — using a license-clean fixture face image written to a pending temp path + a `PersonReference(status='pending')`, run the handler with a **fake backend** injected (returns a known `FaceResult` with a unit embedding) so the test needs no real ML; assert row becomes `ready`, embedding round-trips unit-norm via `unpack_embedding`, crop_sha+image_sha set, temp deleted. Second test: backend returns `[]` faces → `failed/no_face`. Third: oversize synthetic dims (monkeypatch decode to return a huge-shape array, or a tiny `MAX_REFERENCE_PIXELS` override) → `failed/too_large_pixels`. Inject the backend via a handler parameter or a module-level seam you can monkeypatch (mirror how `detect_faces` tests inject/patch the backend).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** handler + store helper. cv2 import deferred inside the function. Use `PIL.Image.MAX_IMAGE_PIXELS` guard too if PIL is used anywhere.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(worker): EMBED_REFERENCE handler (decode caps, best-face, artifacts)`.

### Task 10: No-network import guard for `faces.reference`

**Files:**
- Test: `backend/tests/test_reference_no_network_import.py`

**Interfaces:** none (invariant test).

- [ ] **Step 1: Failing/located test** — assert importing `framewise.faces.reference`, `faces.reference_match`, `faces.reference_candidates` does not import `httpx`/`cv2`/`onnxruntime`/`insightface` (check `sys.modules` before/after in a subprocess, mirroring the existing egress/ml-free import test — find it via `grep -rl "sys.modules" backend/tests`).
- [ ] **Step 2: Run** → should PASS if cores are clean; if FAIL, fix the offending import.
- [ ] **Step 3: Commit** `test(faces): assert reference cores import no ML/network deps`.

### Task 11: Reaper (prune-on-write + periodic)

**Files:**
- Create: `backend/framewise/faces/reference_reaper.py`
- Modify: `backend/framewise/worker/loop.py` (call reaper in `run_forever` alongside `reclaim_orphans`)
- Test: `backend/tests/faces/test_reference_reaper.py`

**Interfaces:**
- Produces: `reap_unattached_references(session, ttl_hours=24, now=None) -> int` — deletes `PersonReference` rows with `person_id IS NULL AND created_at < now-ttl`, removes their pending temp files + artifacts (unlink only if no other row references the sha), returns count. `now` injectable for tests.

- [ ] **Step 1: Failing test** — seed one old unattached (deleted) + one recent unattached (kept) + one old attached (kept); pass a fixed `now`; assert only the old-unattached is removed and its artifacts unlinked when unreferenced.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** reaper; wire a periodic call into `run_forever` (guarded by the same interval timer; open a short-lived `Session`).
- [ ] **Step 4: Run** → PASS. Run `pytest tests/worker -k loop` if loop tests exist to confirm no regression.
- [ ] **Step 5: Commit** `feat(faces): unattached-reference reaper (prune-on-write + periodic)`.

---

## Stage 4 — Review ops + undo

### Task 12: `create_person_from_reference` + `attach_reference`

**Files:**
- Modify: `backend/framewise/faces/review.py`
- Test: `backend/tests/faces/test_review_reference_ops.py`

**Interfaces:**
- Consumes: `PersonReference`, `Person`, `Face`, `FaceCluster`, `_check_version`, `_snapshot_faces`, `_snapshot_clusters`, `_log`.
- Produces:
  - `create_person_from_reference(session, name, reference_id, cluster_ids, versions, set_cover=True) -> {"undo_token", "person_id"}` — one txn: create `Person(name)`, attach reference (`person_id`), if `set_cover` set `person.cover_crop_sha = ref.crop_sha`, for each (cid,ver) `_check_version` then assign+lock all its faces + mark `named`+bump version+point `cluster.person_id`. Snapshot includes `created_person_id`, `reference_id`, `prev_cover_crop_sha=None`, `cover_changed=set_cover`, `faces`, `clusters`. One `_log(session, "create_from_reference", snap)`. Validates: ref exists, ref.status=='ready', `len(cluster_ids)==len(versions)`, `cluster_ids` length cap (e.g. ≤500).
  - `attach_reference(session, person_id, reference_id, cluster_ids, versions, set_cover) -> {"undo_token"}` — person must exist; attach ref; snapshot `prev_cover_crop_sha` then optionally overwrite; bulk-assign+lock version-checked clusters; one `_log(session,"attach_reference",snap)`. `cluster_ids` may be empty (just attach + cover).

- [ ] **Step 1: Failing tests** — (a) create flow: seed ready reference + 2 unreviewed clusters w/ faces; call; assert person created, faces locked to it, clusters named+version bumped, `person.cover_crop_sha==ref.crop_sha`, ref.person_id set, single ActionLog row. (b) version mismatch → `ReviewError` `cluster_superseded`. (c) attach flow on existing person sets cover + locks; prev cover snapshotted. (d) ref not ready → ReviewError.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** both ops.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(faces): atomic create-from-reference + attach-reference review ops`.

### Task 13: Extend `undo()` for reference + cover

**Files:**
- Modify: `backend/framewise/faces/review.py` (`undo`)
- Test: `backend/tests/faces/test_review_reference_ops.py` (extend)

**Interfaces:**
- Consumes: snapshots from Task 12.
- Produces: `undo(token)` additionally: if `reference_id` in snap → set that reference's `person_id=NULL`; if `cover_changed` → restore `person.cover_crop_sha = prev_cover_crop_sha` (skip if person is being deleted via `created_person_id`). Existing `created_person_id` deletion already removes a created person.

- [ ] **Step 1: Failing tests** — undo of create flow: person deleted, faces restored (unlocked, prior cluster/person), reference detached (`person_id None`). Undo of attach flow: cover restored to prior, faces restored, reference detached, person kept.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the two snapshot branches in `undo`.
- [ ] **Step 4: Run** → PASS. Re-run full `pytest tests/faces/test_review*.py` to confirm existing undo behavior intact.
- [ ] **Step 5: Commit** `feat(faces): undo restores reference detach + prior cover`.

---

## Stage 5 — Representatives (suggestion-only) + poisoning guard

### Task 14: `include_references` in `person_representatives`

**Files:**
- Modify: `backend/framewise/faces/medoids.py`
- Test: `backend/tests/faces/test_medoids_references.py`

**Interfaces:**
- Produces: `person_representatives(session, k=…, min_support=…, person_ids=None, include_references=False)` — when True, append each `PersonReference` (`person_id` not null, `status=='ready'`, `embedding` not null) unit vector to that person's rep matrix (after the KMeans medoids; references bypass min_support deliberately but ONLY enter when explicitly requested).

- [ ] **Step 1: Failing tests** — person with 2 quality faces + 1 ready reference: `include_references=True` rep matrix contains the reference vec; `False` (default) does not. Reference with `status!='ready'` never included.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the optional append path.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(faces): optional reference embeddings in person_representatives`.

### Task 15: Suggestion path uses references; auto paths do not (guard test)

**Files:**
- Modify: the suggestion ranking call site (`faces/suggest.py` — find where `person_representatives` is called for cluster→person suggestions) to pass `include_references=True`.
- Test: `backend/tests/faces/test_reference_poisoning_guard.py`

**Interfaces:**
- Consumes: Task 14.
- Produces: suggestion ranking includes references; `assign_online` (`faces/cluster.py`) and `auto_merge` (`faces/merge.py`) call sites remain `include_references=False` (default).

- [ ] **Step 1: Failing/guard tests** — (a) suggestion ranking: a ready reference for person P makes an unreviewed cluster near that reference rank P higher (construct vecs). (b) **Guard:** monkeypatch/inspect that `assign_online` and `auto_merge` invoke `person_representatives` without `include_references=True` (assert via a spy/patch capturing kwargs, or assert a reference-only person yields no auto-assign for a matching new face). Pick the strongest assertable form.
- [ ] **Step 2: Run** → FAIL on (a) until call site updated; (b) should pass once asserted correctly.
- [ ] **Step 3: Implement** — set `include_references=True` only at the suggestion call site.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(faces): references improve suggestions only; guarded out of auto-assign/merge`.

---

## Stage 6 — API endpoints

> Read `api/routers/people.py`, `faces.py` (for `_run`/`_err` id-guard helpers + envelope), `stream.py` (artifact headers), `api/deps.py` first. Reuse helpers; do not reinvent. Add a multipart-capable upload route.

### Task 16: Upload endpoint `POST /people/references`

**Files:**
- Modify: `backend/framewise/api/routers/people.py`
- Create: `backend/framewise/api/upload_limits.py` (streamed size-cap reader) if no helper exists
- Test: `backend/tests/api/test_people_references_upload.py`

**Interfaces:**
- Consumes: `reference.sniff_image_kind`, `MAX_REFERENCE_BYTES`, `reference_store` (write pending temp), `enqueue(JobType.EMBED_REFERENCE)`, `reference_reaper.reap_unattached_references` (prune-on-write).
- Produces: `POST /people/references` (multipart `file`): reaps stale refs; streams the upload rejecting at `MAX_REFERENCE_BYTES` → `413 too_large`; sniffs first bytes → non-jpeg/png `415 bad_type`; writes pending temp; creates `PersonReference(status='pending')`; enqueues job. Returns `ok({"reference_id", "status":"pending"})`. Errors via envelope.

- [ ] **Step 1: Failing tests** (FastAPI `TestClient`, multipart) — happy: posts a small jpeg → 200, reference row pending, a queued `embed_reference` job exists. `415`: posts `text/plain` bytes. `413`: posts > cap (use a small monkeypatched cap or assemble >15MB; prefer overriding the constant for the test). Assert no stack trace in body.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** route + streamed cap reader (read in chunks, abort past cap; early-reject if `Content-Length` already exceeds).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(api): POST /people/references upload (stream cap, sniff, enqueue)`.

### Task 17: Poll endpoint `GET /people/references/{id}`

**Files:**
- Modify: `people.py`
- Test: `backend/tests/api/test_people_references_status.py`

**Interfaces:**
- Produces: `GET /people/references/{id}` → `ok({status, crop_sha?, det_score?, quality_flags?, faces_detected?, failure_reason?})`. Unknown/overflow id → `404` via the id-guard.

- [ ] **Step 1: Failing tests** — pending row → status pending; ready row → includes crop_sha/det_score; unknown id → 404; huge id → 404 (OverflowError path).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(api): GET reference status`.

### Task 18: Matches endpoint `GET /people/references/{id}/matches`

**Files:**
- Modify: `people.py`
- Test: `backend/tests/api/test_people_references_matches.py`

**Interfaces:**
- Consumes: `reference_candidates.load_candidates`, `reference_match.rank_clusters_for_reference`, `unpack_embedding`.
- Produces: `GET /people/references/{id}/matches?person_id=&top_k=` → ranks; `ok({items:[ClusterMatch…]})`. Not ready → `409 not_ready` (or empty items + status; choose `409` for clarity). `top_k` server-capped (e.g. ≤100). Lazy-imports nothing ML (cores are pure). `RemoteUnavailable` N/A here.

- [ ] **Step 1: Failing tests** — seed ready reference + unreviewed clusters with embeddings; assert items ordered by score with tiers; `person_id` exclusion drops that person's clusters; `top_k` cap respected; not-ready ref → 409; bad ids → 404.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(api): GET reference matches (medoid-max, tiers, exclusion)`.

### Task 19: Confirm endpoints (create + attach) + delete

**Files:**
- Modify: `people.py`
- Test: `backend/tests/api/test_people_references_confirm.py`

**Interfaces:**
- Consumes: `review.create_person_from_reference`, `review.attach_reference`, deletion helper.
- Produces:
  - `POST /people` body `{name, reference_id, cluster_ids[], versions[], set_cover}` → `ok({id, name, undo_token})`; `409` on version conflict; `400` on validation (blank name, length mismatch, oversize list); `404` bad ids.
  - `POST /people/{id}/references/{ref_id}/attach` body `{cluster_ids[], versions[], set_cover}` → `ok({undo_token})`.
  - `DELETE /people/{id}/references/{ref_id}` → detaches/deletes the reference row, deletes embedding, unlinks REFERENCE+CROP artifacts if unreferenced, clears `cover_crop_sha` if it equals the ref crop. `ok({deleted:true})`.

- [ ] **Step 1: Failing tests** — create: persists person + locks + returns token, then `POST /actions/undo` reverses (reuse existing undo route); attach: cover set + token; version conflict → 409; delete: row gone, cover cleared, artifact unlinked when unreferenced (kept when shared). Bad ids → 404.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** routes (transaction per request; map `ReviewError` `cluster_superseded` → 409, others → 400).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(api): create-from-reference, attach, delete reference endpoints`.

### Task 20: Person detail `GET /people/{id}` + cover-override resolution

**Files:**
- Modify: `people.py` (add detail route; update `/people` cover resolution to honor `cover_crop_sha`)
- Test: `backend/tests/api/test_people_detail_and_cover.py`

**Interfaces:**
- Produces: `GET /people/{id}` → `ok({id, name, cover_crop_sha, references:[{id, crop_sha, image_sha, status}], video_count})` (metadata only — no bundled video list). `/people` list cover resolution: `cover_crop_sha` if set else `cover_face_id→crop` (batched, no N+1). `404` bad id.

- [ ] **Step 1: Failing tests** — detail returns metadata incl. reference list + video_count; `/people` list uses override sha when set, falls back otherwise; assert a single batched crop query path (assert correctness of values for a mixed set: one person with override, one without).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(api): person detail endpoint + cover_crop_sha resolution`.

### Task 21: Artifact `Cache-Control: private, no-store`

**Files:**
- Modify: `backend/framewise/api/routers/stream.py`
- Test: `backend/tests/api/test_artifacts_cache_headers.py`

**Interfaces:**
- Produces: artifact responses set `Cache-Control: private, no-store` (esp. REFERENCE).

- [ ] **Step 1: Failing test** — GET an existing artifact → header present.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** (add header to the FileResponse/Response).
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(api): no-store cache header on artifact responses`.

### Task 22: mlservice decode caps (defense in depth)

**Files:**
- Modify: `backend/framewise/mlservice/app.py` (cap pixel dims before decode/embed)
- Test: `backend/tests/mlservice/test_decode_caps.py` (or extend existing mlservice tests)

**Interfaces:**
- Produces: `process-frames` rejects/limits frames exceeding `MAX_REFERENCE_PIXELS`/`MAX_REFERENCE_SIDE` (return 413/400). Shares the constants.

- [ ] **Step 1: Failing test** — post an oversize-dim frame (monkeypatch decode or small cap) → rejected, not OOM.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** dimension check post-decode, before embed.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(mlservice): cap frame dimensions (decompression-bomb guard)`.

---

## Stage 7 — Frontend

> Read `frontend/src/lib/api/client.ts`, `models.ts`, `hooks/queries/{people,review,jobs}.ts`, `lib/format.ts`, `app/People.tsx`, `app/routes.tsx`, `components/{ReviewGroupGrid,VideoResults,EmptyState,Skeleton}.tsx`, `components/ui/dialog.tsx` first. Mirror existing query-key factories, envelope unwrap, toast+undo.

### Task 23: Multipart client helper + `artifactUrl` + models

**Files:**
- Modify: `frontend/src/lib/api/client.ts` (add `apiUpload`), `lib/format.ts` (kind union +`"reference"`), `lib/api/models.ts` (`ReferenceStatus`, `ReferenceMatch`, `PersonDetail`)
- Test: `frontend/src/lib/api/__tests__/client.upload.test.ts` (mirror existing client tests)

**Interfaces:**
- Produces: `apiUpload<T>(path, form: FormData): Promise<T>` — no explicit content-type; reuses envelope unwrap + `ApiError`. `artifactUrl(kind:"thumbnails"|"crops"|"hero_crops"|"reference", sha)`. Types: `ReferenceMatch {cluster_id; version; score; tier; size; hero_sha; sample_crops; video_count}` etc.

- [ ] **Step 1: Failing test** — mock fetch; `apiUpload` sends FormData (no JSON content-type), unwraps `{ok:true,data}`; on `{ok:false}` throws `ApiError` with code/status.
- [ ] **Step 2: Run** `cd frontend && <test runner> client.upload` → FAIL.
- [ ] **Step 3: Implement** helper + types + union.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(web): multipart apiUpload + reference models + artifactUrl kind`.

### Task 24: Reference hooks

**Files:**
- Modify: `frontend/src/hooks/queries/people.ts`
- Test: `frontend/src/hooks/queries/__tests__/references.test.tsx`

**Interfaces:**
- Produces (under a `referenceKeys` factory): `useUploadReference()`, `useReference(id, {enabled})` polling via `refetchInterval` while `status==='pending'` (copy `jobs.ts` cadence), `useReferenceMatches(id,{personId, enabled})` gated on ready, `useCreatePersonFromReference()`, `useAttachReference()`, `useDeleteReference()`, `usePerson(id)`. Confirm mutations invalidate `peopleKeys.list`, review `queue`+`summary`, `videoKeys`, `personKeys.detail(id)`; toast+undo on confirm (reuse the existing undo toast util).

- [ ] **Step 1: Failing tests** — `useReference` stops polling when status flips to ready (mock fetch sequence); confirm mutation calls the right invalidations (spy on queryClient). Keep to the patterns in existing hook tests; if hook tests are thin, test at least upload + poll-stop + invalidation set.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** hooks + key factories.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(web): reference query hooks (upload, poll, matches, confirm, delete)`.

### Task 25: `CandidateTile` (extract shared tile)

**Files:**
- Create: `frontend/src/components/CandidateTile.tsx`
- Refactor: `frontend/src/components/ReviewGroupGrid.tsx` to compose `CandidateTile` for the shared image+count+select check (keep its suggestion badge in the review grid only)
- Test: `frontend/src/components/__tests__/CandidateTile.test.tsx`

**Interfaces:**
- Produces: `<CandidateTile imgSha, count, selected, onToggle, label?/>` presentational; no business logic. Review grid still renders its own suggestion badge around it.

- [ ] **Step 1: Failing test** — renders image (artifactUrl crops), count, toggles `onToggle`, reflects `selected` (aria-pressed). Lazy `loading="lazy"` on img.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** + refactor review grid to use it (run existing review-grid tests to confirm no regression).
- [ ] **Step 4: Run** → PASS (new + existing review tests).
- [ ] **Step 5: Commit** `refactor(web): extract CandidateTile shared by review grid + dialog`.

### Task 26: `ReferenceUploadDialog`

**Files:**
- Create: `frontend/src/components/ReferenceUploadDialog.tsx`
- Test: `frontend/src/components/__tests__/ReferenceUploadDialog.test.tsx`

**Interfaces:**
- Consumes: hooks (Task 24), `CandidateTile`, `EmptyState`, `Skeleton`, shadcn `Dialog`.
- Produces: `<ReferenceUploadDialog open, onOpenChange, personId?, personName?/>`. State machine `idle→uploading→embedding(poll)→candidates→confirming→done|error`. Client-side type/size pre-validation + object-URL preview (revoke on cleanup). Tier sections (strong/likely/possible), **none pre-selected**, "Select all strong" button. New-person mode shows a name input. Confirm calls create or attach. `max-w-3xl`, scrollable candidate region. a11y: visible browse button wired to hidden file input, focus management across content swap, `aria-live` status, selected-count live region, real alt on detected-face preview.

- [ ] **Step 1: Failing tests (RTL)** — upload→shows embedding skeleton→on ready shows tier sections (mock hooks); no tiles pre-selected; "Select all strong" selects strong only; confirm (create) calls `useCreatePersonFromReference` with selected cluster ids+versions; no-face state shows the message; client rejects a too-large/wrong-type file before upload; `aria-live` region present.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** dialog.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(web): ReferenceUploadDialog (async embed, tiers, no pre-select, a11y)`.

### Task 27: People page entry points

**Files:**
- Modify: `frontend/src/app/People.tsx`
- Test: `frontend/src/app/__tests__/People.entrypoints.test.tsx`

**Interfaces:**
- Produces: header "Add person from photo" button (opens dialog in create mode); per-`PersonCard` "Find more / set photo" action (opens dialog seeded with person). PersonCard primary click → `/people/:id`; secondary "See in library" → `/library?people=:id` retained.

- [ ] **Step 1: Failing tests** — header button opens dialog; card action opens dialog with personId; card links to `/people/:id`; "see in library" link still present.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement**.
- [ ] **Step 4: Run** → PASS (and existing People tests).
- [ ] **Step 5: Commit** `feat(web): People page upload entry points + detail nav`.

### Task 28: Person detail route `/people/:id`

**Files:**
- Create: `frontend/src/app/PersonDetail.tsx`
- Modify: `frontend/src/app/routes.tsx`
- Test: `frontend/src/app/__tests__/PersonDetail.test.tsx`

**Interfaces:**
- Consumes: `usePerson(id)`, `useVideosPage({people:[id]})` (reuse `VideoResults`), `ReferenceUploadDialog`, `useDeleteReference`.
- Produces: route renders cover/reference photo, name, "Upload reference / find more" button, videos grid (reused, paginated), delete-reference control; three empty states (no reference / no matches / no videos).

- [ ] **Step 1: Failing tests** — route renders person name + reference image; videos grid reuses the shared component (mock hooks); upload button opens dialog; delete-reference calls hook; empty states render.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** + register route.
- [ ] **Step 4: Run** → PASS.
- [ ] **Step 5: Commit** `feat(web): Person detail view at /people/:id`.

---

## Stage 8 — Docs

### Task 29: README trust-model + privacy note

**Files:**
- Modify: `backend/README.md` (or root README — match where the trust model is documented)
- Test: none (docs)

- [ ] **Step 1:** Document: reference photos are biometric data stored in the local data dir; feature is safe only bound to 127.0.0.1; Host/Origin guard is anti-rebinding, not auth; deletion via `DELETE …/references`; JPEG/PNG only; size/pixel caps.
- [ ] **Step 2: Commit** `docs: reference-image feature trust model + privacy note`.

---

## Final verification (before handoff)

- [ ] `cd backend && .venv/bin/pytest -q` → all green; note counts.
- [ ] `cd backend && .venv/bin/ruff check` (or the project linter) → clean.
- [ ] `cd backend && .venv/bin/alembic upgrade head && .venv/bin/alembic downgrade -1 && .venv/bin/alembic upgrade head` → clean round-trip.
- [ ] `cd frontend && <pkg> run lint && <pkg> run test` → green; `<pkg> run build` → succeeds.
- [ ] Re-run the egress/ml-free import invariant tests.
- [ ] Multi-persona senior code review (ML, backend, frontend, security); address findings.
- [ ] Do NOT merge — hand off to user with summary.

## Spec coverage self-check
- §5 data model → Tasks 1–3; purge → 4. §6.1 job → 8–9; reaper §6.6 → 11; no-network §7 → 10. §6.2 ranking → 5–7,18. §6.3 review ops + undo → 12–13. §6.4 representatives → 14–15. §6.5 endpoints → 16–21; mlservice §7 → 22. §8 frontend → 23–28. §7 security headers → 21; docs → 29. Thresholds/limits → Global Constraints + Task 5.
- Open items deferred per spec §12/§13 (loose-match sweep, auto-assign integration, full person-delete, calibration) — intentionally not tasks.
