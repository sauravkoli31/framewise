# Reference-Image Person Search & Tagging — Design (v2)

**Date:** 2026-06-20
**Status:** Draft v2 — revised after multi-persona senior design review (ML/CV, backend/API, frontend/UX, security/privacy). Pending user review.
**Branch:** `feat/people-reference-image`
**Supersedes:** v1 (commit 99f4627). v1's synchronous-embed + reuse-bulk-assign design was unsafe; see §3.

## 1. Summary

Upload a reference photo of a person to (a) discover which videos contain that person, (b)
confirm/tag those appearances onto a person, and (c) keep the photo as the person's **cover
thumbnail** plus a **stored reference embedding**. Unified across three intents — **search**,
**enrich** an existing person, **create** a new person — all served by one pipeline. Matches
are always **suggested, never auto-applied**; the user confirms, reusing the existing
review/lock/undo machinery. Phase 1 ships Approach A (rank existing face-clusters by
similarity); a face-level "loose matches" sweep is Phase 2.

## 2. Decisions (from brainstorming)

| Question | Decision |
|---|---|
| Primary goal | All three (search / enrich / create), unified, phased |
| Match handling | Suggest; user confirms (reuse review + lock + undo) |
| Reference photo | Keep thumbnail + reference embedding |
| Entry points | People page + Person detail view |
| Result granularity | Grouped by cluster |
| Approach | A (rank existing clusters); Phase 2 adds loose-match sweep |

## 3. What changed from v1 (design-review blockers)

The review found v1 **incorrect as written**. v2 resolves every blocker:

1. **ml-free API boot invariant.** The API/Docker image ships *without* cv2/insightface/onnxruntime
   (they live in the `[ml]` extra; deferred imports keep the API bootable ml-free — see
   `api/routers/faces.py:88`). v1 embedded synchronously in the request handler → impossible in
   local-ML mode. **v2: embedding runs as a worker job** (`EMBED_REFERENCE`); the API only
   streams bytes + enqueues; the client polls reference status.
2. **Atomic confirm + correct undo.** v1 "reuse `bulk_assign`" left orphan Person/reference/cover
   on undo (`bulk_assign` never sets `created_person_id`; `name_cluster` does — `review.py:80`).
   **v2: two new single-transaction review ops** modeled on `name_cluster`, with the undo snapshot
   extended for reference + prior-cover.
3. **Version guard.** Confirm payloads now carry `versions[]` parallel to `cluster_ids[]`, so the
   existing `_check_version` stale-recluster guard (`review.py:13`) actually fires.
4. **No reference-embedding poisoning.** References are **excluded from the auto paths**
   (`assign_online` and `auto_merge`, both `max`-operator with no support gate). In Phase 1 they
   feed only the user-initiated reference search and the **suggestion** ranking (user still
   confirms). Auto-assign integration is deferred to Phase 2 behind a ≥2-reference gate +
   calibration.
5. **Untrusted-image safety.** Streamed byte cap + magic-byte sniff at the API; decode +
   decompression-bomb/pixel-dimension caps in the worker (where cv2 is). JPEG/PNG only for Phase 1
   (drop WebP — extra native-decoder CVE surface).
6. **Biometric erase path.** A reference's bytes + embedding are biometric PII; v2 ships
   `DELETE …/references/{id}` that removes the row, embedding, artifacts (content-addressed unlink
   only if unreferenced), and clears the cover if it pointed there. (Full person-delete is a
   pre-existing gap noted in `docs/ux-review.md`; tracked as a follow-up, §13.)
7. **Ranking quality.** Rank against **medoid-max** (per-cluster medoid faces, already stored in
   `FaceCluster.medoid_face_ids`), not the diluted centroid; use **reference-specific thresholds**
   (conservative defaults now; calibration task via `benchmarks/`, §13).
8. **Frontend gaps.** Add a multipart client helper (none exists); model the async-embed state
   machine with polling; `ReferenceMatch` carries `version`; extract a shared `CandidateTile`
   (don't fork the review tile); **no pre-selection** of matches (opt-in + "select all strong").

## 4. Architecture (async, three persisted objects)

```
 Upload (multipart)         POST /people/references
 ────────────────────────▶  • stream bytes, cap at MAX_REFERENCE_BYTES (→413)
                            • magic-byte sniff JPEG/PNG (→415)        [no cv2 needed]
                            • write raw bytes to pending temp (data_dir/pending_refs/{id})
                            • PersonReference(status='pending', person_id=NULL)
                            • enqueue EMBED_REFERENCE                  → {reference_id, status}

 Embed (worker, has [ml])   EMBED_REFERENCE handler
 ────────────────────────▶  • read temp, decode, reject >MAX_PIXELS / >MAX_SIDE (bomb guard)
                            • backend.process_frames([img])  (local or remote seam, reused)
                            • pick best face; if none → status='failed', reason='no_face'
                            • re-encode original→REFERENCE artifact; aligned crop→CROP artifact
                            • store embedding (l2_normalized, pack_embedding), det_score, flags
                            • status='ready'; delete temp

 Poll                       GET /people/references/{id}
 ────────────────────────▶  {status, crop_sha?, det_score?, quality_flags?, faces_detected?, reason?}

 Match                      GET /people/references/{id}/matches?person_id=&top_k=
 ────────────────────────▶  medoid-max cosine vs unreviewed clusters → tiers → top-K
                            {items:[{cluster_id, version, score, tier, size, hero_sha, sample_crops, video_count}]}

 Confirm                    New:    POST /people {name, reference_id, cluster_ids[], versions[], set_cover}
 ────────────────────────▶  Enrich: POST /people/{id}/references/{ref_id}/attach {cluster_ids[], versions[], set_cover}
                            → one txn, one action_log entry, version-guarded, undoable

 Delete                     DELETE /people/{id}/references/{ref_id}
 ────────────────────────▶  detach + delete embedding + unlink artifacts (if unreferenced) + clear cover
```

Three separate persisted objects (reference → matches → confirm) so the embedding is computed
once and each step is independently testable.

## 5. Data Model Changes

### 5.1 New table `person_references`
| Column | Type | Notes |
|---|---|---|
| `id` | int PK | |
| `person_id` | int FK→people.id, **nullable** | NULL = uploaded, not yet attached |
| `status` | str | `pending` / `ready` / `failed` |
| `failure_reason` | str, nullable | e.g. `no_face`, `decode_failed`, `too_large_pixels` |
| `embedding` | LargeBinary, nullable | 512-d float32, L2-normalized via `pack_embedding`; NULL until ready |
| `crop_sha` | str, nullable | aligned 112×112 crop (CROP artifact) — cover + detected-face preview |
| `image_sha` | str, nullable | re-encoded original (REFERENCE artifact) — detail-view display |
| `det_score` | float, nullable | |
| `quality_flags` | int, nullable | `QualityFlag` bitmask of chosen face |
| `faces_detected` | int, nullable | how many faces were in the upload (UI "N faces found") |
| `created_at` | datetime | TTL reaping of abandoned unattached refs |

Indexes: `(person_id)`, `(status, created_at)` (reaper scan).

### 5.2 `people.cover_crop_sha` (str, nullable)
Cover override. Resolution order in the people API: **`Person.cover_crop_sha` if set, else
`cover_face_id → faces.crop_sha`**. The `/people` response already exposes `cover_crop_sha`, so
the frontend shape is unchanged. Implemented as a **batched** read (no N+1): select the column on
the Person row; only batch-lookup face crops for rows where the override is NULL.

### 5.3 New artifact kind `REFERENCE = "reference"`
Add to `ArtifactKind` (`contracts/paths.py`). Stored at `artifacts/reference/{sha}.jpg`, JPEG
re-encoded by the worker (original transparency not preserved — acceptable for photos). The
aligned crop reuses the existing `CROP` kind so the cover path (`/api/artifacts/crops/{sha}`)
works unchanged. The `/artifacts/{kind}/{sha}` route validates against the enum, so it picks up the
new kind. Add `REFERENCE` to the source-purge `_purge`/`still_referenced` tables
(`sources/service.py`) so library purges unlink reference originals.

### 5.4 Migration
One Alembic revision, `down_revision = 'a2b3c4d5e6f7'` (current single head):
`create_table('person_references')` + `add_column('people','cover_crop_sha')`. `downgrade()` uses
batch-alter for the retired embedded database `drop_column`. Covered by `test_alembic_upgrade.py` round-trip.

## 6. Backend Components

### 6.1 `EMBED_REFERENCE` job (`worker/handlers/…` + register in registry)
- Add `JobType.EMBED_REFERENCE = "embed_reference"`; payload `{reference_id}` validated in
  `contracts/payloads.py`.
- Handler reads the pending temp file, decodes (cv2/PIL) with **pixel caps**
  (`MAX_REFERENCE_PIXELS` e.g. 50 MP, `MAX_REFERENCE_SIDE` e.g. 8192) → `failed/too_large_pixels`
  if exceeded; `failed/decode_failed` on undecodable.
- Embeds via the existing inference seam `backend.process_frames([img])` (reuses local/remote
  factory in `faces/backends.py`; remote re-encodes to JPEG, never forwards raw bytes).
- Best-face selection (`faces/reference.py`, pure): prefer `quality_flags == 0`; among those (or,
  if none pass, among all) pick **largest bbox area** then `det_score` (a reference photo is
  *of* a subject → area is the stronger prior — per review m7/m2). No face → `failed/no_face`.
- Writes REFERENCE + CROP artifacts (content-addressed); updates the row to `ready` with embedding
  (`l2_normalize`+`pack_embedding`), shas, det_score, flags, faces_detected; deletes temp.
- `RemoteUnavailable` propagates (existing loop releases the job unpenalized).
- Logs **SHA + counts only** — never image bytes, embeddings, or absolute paths.

### 6.2 Reference match ranking (`faces/reference_match.py`, pure)
`rank_clusters_for_reference(ref_vec, clusters_with_medoid_vecs, top_k, thresholds) -> list[Match]`
- Per candidate cluster: cosine = **max over the cluster's medoid face vectors** (`dot`, all unit)
  — robust to centroid dilution and the studio-vs-video domain gap.
- Candidate set: clusters with `status == 'unreviewed'`, excluding the target person's clusters
  (enrich) and `ignored`/`named`. (Note `recluster` gives every cluster a provisional `person_id`;
  exclusion filters on the *target* id only.)
- Tiers from reference-specific thresholds (`cluster_config.py`): `REF_STRONG` / `REF_LIKELY` /
  `REF_FLOOR`. **Conservative initial values** (start at the existing 0.45 / 0.38 / 0.32 but named
  separately so calibration can move them without touching the in-video paths). Below floor →
  dropped.
- Returns top-K desc: `cluster_id`, `version`, `score`, `tier`, `size`, `hero_sha`, `sample_crops`
  (from quality-passing faces), `video_count`. `top_k` is **server-capped**.

### 6.3 New review ops (`faces/review.py`) — atomic, version-guarded, undoable
- `create_person_from_reference(session, name, reference_id, cluster_ids, versions, set_cover)` —
  modeled on `name_cluster`/`merge_clusters`: in **one transaction**, creates the Person (records
  `created_person_id` in the snapshot), attaches the reference (`person_id` set), sets
  `cover_crop_sha` from the reference crop when `set_cover`, assigns+locks every face of each
  version-checked cluster, marks clusters `named` + bumps versions, writes **one** action_log
  entry, returns `undo_token`.
- `attach_reference(session, person_id, reference_id, cluster_ids, versions, set_cover)` — enrich:
  attaches the reference, snapshots prior `cover_crop_sha` and optionally overwrites it,
  bulk-assigns+locks the version-checked clusters, one action_log entry.
- **`undo()` extension** (`review.py:258`): the snapshot gains `reference_id` (→ on undo set its
  `person_id=NULL`, status stays `ready`) and `prev_cover_crop_sha` + `cover_changed` (→ restore
  the prior cover). The existing `created_person_id` path already deletes the person on undo of the
  create flow. `cluster_ids[]` length is capped to bound the op.

### 6.4 Representatives policy (`faces/medoids.py`)
- `person_representatives(...)` gains `include_references: bool = False`. When True, it appends each
  attached reference embedding (`person_id IS NOT NULL`, `status='ready'`) to that person's rep
  matrix.
- **Suggestion** path (cluster→person ranking in the review queue) calls with
  `include_references=True` — references improve future suggestions (user still confirms).
- **`assign_online` (auto-lock) and `auto_merge` keep `include_references=False`** — references
  never trigger irreversible auto-tagging or person merges in Phase 1. This is the poisoning
  guard. A dedicated test asserts references are absent from the auto paths.

### 6.5 API endpoints (`api/routers/people.py`, extended; envelope `ok`/`error`)
All id lookups wrapped in the existing `(OverflowError, ValueError) → 404` discipline; no
stack-trace/path leaks; `cluster_ids[]` length-capped.
- `POST /people/references` — multipart; stream-cap (`413 too_large`), magic-byte sniff
  (`415 bad_type`), write temp, create pending row, enqueue. → `{reference_id, status:"pending"}`.
- `GET /people/references/{id}` — poll status (+ ready fields / failure reason).
- `GET /people/references/{id}/matches?person_id=&top_k=` — ranked candidates; `409`/empty if not
  ready; lazy ML import (deferred, like `faces.py:88`); `top_k` capped.
- `POST /people` — create-from-reference (calls `create_person_from_reference`). Returns
  `{id, name, undo_token}`.
- `POST /people/{id}/references/{ref_id}/attach` — enrich (calls `attach_reference`).
- `DELETE /people/{id}/references/{ref_id}` — biometric erase (§3.6).
- `GET /people/{id}` — person detail **metadata only**: name, cover, reference SHAs, video_count.
  The detail view's video grid reuses the existing paginated `videos?people={id}` path — no
  bundled, un-paginated video list.
- `RemoteUnavailable` on matches → `503`.

### 6.6 Reaper (non-optional)
- **Prune-on-write**: each upload first deletes `person_references WHERE person_id IS NULL AND
  created_at < now-TTL` (e.g. 24h) + their pending temp files + orphan artifacts (unlink only if
  no other row references the SHA). Self-limiting growth without a scheduler.
- **Periodic**: also reaped in `worker/loop.py:run_forever` alongside `reclaim_orphans` (every
  `reclaim_interval`). Originals can be up to ~15 MB, so this is not optional.

## 7. Security / Privacy (see §3.5–3.6)
- Streamed byte cap (don't trust `Content-Length`; reject early if it already exceeds, abort past
  the limit while reading) → `413`. Magic-byte sniff (not content-type, which is spoofable) → `415`.
- Decompression-bomb / pixel-dimension caps at decode, in **both** the worker and the `mlservice`
  boundary (the GPU box must not trust the orchestrator). Set `PIL.Image.MAX_IMAGE_PIXELS`.
- Artifacts content-addressed (SHA-256), served by the validated route (path-traversal safe).
  Add `Cache-Control: private, no-store` to artifact responses (esp. REFERENCE — a full-res
  biometric original). Add REFERENCE to purge logic.
- Egress unchanged: reference embedding goes through the **existing** `process_frames` seam (lazy
  `httpx` import preserves the phase-0 `--network none` invariant); a test asserts
  `import framewise.faces.reference` pulls in no network module. Remote sends a **re-encoded JPEG**,
  never raw upload bytes.
- Trust model unchanged (local-first, loopback, Host/Origin anti-rebinding guard — *not* authn).
  README documents: safe only bound to 127.0.0.1; reference photos are biometric data in the local
  data dir; deletion path provided.

## 8. Frontend (React + React Query + shadcn)
- **API client**: add `apiUpload(path, formData)` (FormData, no explicit content-type; reuse the
  envelope/`ApiError` unwrap). Extend `artifactUrl` kind union with `"reference"`.
- **Models**: `ReferenceStatus`, `ReferenceMatch` (incl. `version`), `PersonDetail`.
- **Hooks** (`hooks/queries/people.ts`, with a `referenceKeys` factory): `useUploadReference`,
  `useReference(id)` **polling** via `refetchInterval` while `status==="pending"` (copy the
  `jobs.ts` adaptive-interval pattern), `useReferenceMatches(id,{personId,enabled})` gated on
  `ready`, `useCreatePersonFromReference`, `useAttachReference`, `useDeleteReference`,
  `usePerson(id)`. Invalidate on confirm: `people`, review `queue`+`summary`, `videos`/library,
  and `personKeys.detail(id)`. No optimistic updates — invalidate-on-success + toast-with-undo
  (matches `useBulkAssign`).
- **`ReferenceUploadDialog`** — shared, with an explicit state machine:
  `idle → uploading → embedding(poll) → candidates → confirming → done|error`. Client-side
  pre-validation (type/size) + object-URL preview (`revokeObjectURL` on cleanup). Skeletons during
  embed; `EmptyState` for no-face / no-matches. Candidate clusters in **tier sections**
  (strong/likely/possible), **none pre-selected**, with a "Select all strong" button. Wider layout
  (`max-w-3xl`) with an internal scroll region for the candidate list. Full a11y: keyboard file
  input + visible browse button, focus management across the async content swap, `aria-live` for
  embed/result status, real alt text on the detected-face preview, selected-count live region.
- **`CandidateTile`** — small presentational tile (image + count + selectable check) **extracted**
  so both the review grid and the dialog compose it (don't fork `ReviewGroupTile`).
- **People page** — header **"Add person from photo"** (create) + per-card **"Find more / set
  photo"** (enrich), both mounting the dialog. PersonCard primary click re-points to `/people/:id`;
  keep a secondary **"See in library"** → `/library?people=` (don't drop existing nav).
- **Person detail view** (`/people/:id`, new route) — reference photo + cover, the person's videos
  grid (reuse `VideoResults`/`useVideosPage({people:[id]})`), upload/find-more button, delete-
  reference control. Three-state empty handling.

## 9. Edge Cases
| Case | Behavior |
|---|---|
| No face in upload | job → `failed/no_face`; dialog: "No face found — try a clearer, front-facing photo." |
| Multiple faces | best-face auto-pick; dialog notes "N faces found, using the clearest." |
| Low-quality chosen face (flags≠0) | usable; dialog warns it may match poorly; suggest a better photo. |
| Oversize bytes / pixels / bad type | `413` / job-`failed/too_large_pixels` / `415` with clear messages. |
| No clusters above floor | "No matches found yet." Person can still be created from the reference alone (cover + future suggestions). |
| Stale cluster at confirm | version guard → `409 cluster_superseded` (existing conflict response). |
| Remote ML down during embed | job released unpenalized; reference stays `pending`; UI keeps polling. |
| Abandoned unattached reference | reaped after TTL (prune-on-write + periodic). |
| Delete a reference used as cover | cover cleared (falls back to face crop). |

## 10. Testing (TDD)
- **Pure** (`reference.py`, `reference_match.py`): best-face selection (incl. all-flagged →
  not-treated-as-no-face), medoid-max scoring, tier boundaries, candidate exclusion (own
  person/ignored/named), top-K order, empty inputs. License-clean fixtures only.
- **Representatives**: references appear in suggestion reps; **absent** from auto-assign/auto-merge
  reps (explicit poisoning-guard test).
- **Worker job**: decode caps (bomb/oversize), no-face → failed, happy path writes artifacts +
  ready, temp cleanup, remote-unavailable handling. No-network import test for `faces.reference`.
- **Review ops**: create + attach atomicity, version guard (`409`), undo restores
  faces/cluster/cover and deletes created person + detaches reference.
- **Migration**: `test_alembic_upgrade.py` round-trip.
- **API**: upload (happy/too-large/bad-type via stream cap + sniff), poll, matches (tiering, person
  exclusion, top_k cap, not-ready), create, attach (cover + lock + undo token), delete-reference
  (artifact unlink only if unreferenced), person-detail, id-guard 404s.
- **Cover resolution**: `/people` returns override else face crop, batched.
- **Frontend**: dialog state machine (upload→poll→candidates→confirm), no-face/no-match states,
  client validation, detail route + video-grid reuse, a11y (focus/aria-live/keyboard upload).

## 11. Implementation Phasing (build order)
1. Migration + models + REFERENCE kind + purge wiring.
2. Pure cores: `faces/reference.py` (best-face), `faces/reference_match.py` (medoid-max + tiers) + thresholds in `cluster_config.py`.
3. `EMBED_REFERENCE` job (payload, handler, registry) + image validation + reaper hook.
4. Review ops (`create_person_from_reference`, `attach_reference`) + `undo()` extension.
5. Representatives `include_references` (suggestion-only) + poisoning-guard test.
6. API endpoints (upload/poll/matches/create/attach/delete/detail) + envelope/id-guards + `no-store`.
7. Frontend client+models+hooks → `CandidateTile` → `ReferenceUploadDialog` → People entry points → Person detail route.
8. Docs (README trust-model + privacy note).

Each step is TDD (failing test → implement → green) and small enough to review independently.

## 12. Non-Goals (Phase 1)
Face-level loose-match sweep over ungrouped/noise faces; references feeding the auto-assign-lock
path; multi-face manual disambiguation; cross-person "might be the same as X" suggestions;
Player-panel and global face-search entry points.

## 13. Follow-ups (tracked, not blocking Phase 1)
- **Threshold calibration** via `benchmarks/` (`verification.py`/`diagnostics.py`): score
  reference-vs-medoid genuine/impostor pairs, set `REF_*` thresholds from data.
- **Phase 2 auto-assign integration** of references behind a ≥2-reference, mutually-consistent gate.
- **Full person-delete** endpoint (pre-existing gap per `docs/ux-review.md`) — broader than this
  feature; `DELETE …/references` covers the new biometric data now.
- **Loose-match sweep** (Approach B) as a secondary "loose matches" section.

## 14. Open Assumptions (defaulted for the autonomous build; flagged for user review)
1. Multiple references per person supported (additive); the latest explicit upload becomes cover.
2. Candidate pool = unreviewed clusters only (conservative; loose-match is Phase 2).
3. Explicit upload sets cover unless the user unticks `set_cover`.
4. JPEG/PNG only in Phase 1 (WebP dropped for decoder-surface reasons).
5. References improve **suggestions** now; auto-assign integration deferred (safety).
6. `DELETE …/references` ships now; full person-delete tracked as a follow-up.

---

## v3 — Async Multi-Photo Search + Panel/Modal Refinement

**Date:** 2026-06-21
**Branch:** `feat/photo-review-refinement`
**Status:** Built and merged.

### v3 Summary

v2 landed synchronous, single-reference cluster ranking via `GET /references/{id}/matches`.
v3 replaces it with an **asynchronous whole-library scan** that accepts multiple reference photos,
scans every face in the DB in paginated chunks (COMMITTED progress after each chunk), and stores
a frozen result document. The UI pivots from a popover to a persistent photos panel, a non-blocking
progress banner, and a widened modal for the full results.

### v3 Data Model — `reference_searches`

New table (one Alembic revision):

| Column | Type | Notes |
|---|---|---|
| `id` | int PK | |
| `person_id` | int FK→people.id, nullable | scoped search (enrich) or NULL (create) |
| `reference_ids` | Text (JSON) | sorted list of int — deduplication key |
| `status` | str | `pending` / `running` / `ready` / `failed` |
| `scanned` | int | faces processed so far (committed per chunk) |
| `total` | int | total scannable faces at scan start |
| `result` | Text (JSON), nullable | frozen result doc (written once at completion) |
| `failure_reason` | str, nullable | `no_query` / `error` |
| `created_at` | datetime | TTL / reaper |

Index on `(status, reference_ids)` for deduplication query.
Index on `(created_at)` for reaper scan.

### v3 `MATCH_REFERENCE` Worker Job

- **Payload:** `{search_id: int}` (low priority = 150 so it yields to encode/cluster jobs).
- **Flow:**
  1. Read `ReferenceSearch`; load query vecs from the referenced `PersonReference` rows
     (only `status="ready"` + non-NULL embedding → `usable` count).
  2. If zero usable vecs → `write(status="failed", failure_reason="no_query")` + return.
  3. Count scannable faces (`quality_flags == 0`, `ignored == False`, embedding IS NOT NULL`);
     COMMIT `total=N, scanned=0`.
  4. Page through faces in `id`-order chunks (2 000/chunk).  Each chunk: vectorised cosine
     via `best_scores(query_vecs, chunk_vecs)`, fold into per-video accumulators, COMMIT
     `scanned += chunk_size` (so a fresh Session sees real progress while the scan runs).
  5. `rank_video_matches(folded, REF_FLOOR, 200)` → top-200 videos with tier + metadata.
  6. `load_candidates(s, exclude_person_id=person_id)` → un-named clusters only;
     `rank_clusters_for_references(query_vecs, candidates, 100)` — poisoning guard: the
     cluster suggestion list is restricted to unreviewed (un-named) clusters; the video
     result list is library-wide (read-only display).
  7. Build result doc; COMMIT `status="ready"`.
  8. On any exception: COMMIT `status="failed", failure_reason="error"`; re-raise.

- **Committed progress** (not flush): every `write()` call opens a fresh `Session`, executes an
  `UPDATE`, and calls `session.commit()` before closing.  A polling `GET` always observes the
  latest persisted value regardless of isolation level.

### v3 Result Document Schema

```jsonc
{
  "videos": [                       // library-wide, up to 200
    {"video_id": 1, "filename": "…", "thumbnail_sha": "…", "duration": 12.3,
     "score": 0.91, "tier": "strong", "face_count": 4}
  ],
  "clusters": [                     // un-named only (poisoning guard), up to 100
    {"cluster_id": 7, "version": 3, "score": 0.88, "tier": "strong",
     "size": 12, "hero_sha": "…", "sample_crops": ["…"], "video_count": 2}
  ],
  "counts": {
    "videos": 5, "strong": 2, "likely": 2, "possible": 1,
    "videos_truncated": false, "clusters_truncated": false
  },
  "references": {"usable": 2, "total": 3}   // usable = ready + non-NULL embedding
}
```

The document is **frozen at write time** (a single JSON blob in `ReferenceSearch.result`).
Subsequent confirms do not mutate it; `GET /people/searches/{id}` always returns the same stored
snapshot.

### v3 API Endpoints

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/people/searches` | Create or dedupe a search; enqueue `MATCH_REFERENCE` |
| `GET` | `/api/people/searches/{id}` | Poll status, progress (`scanned`/`total`/`percent`), and result |

**`POST /api/people/searches`** body: `{reference_ids: [int], person_id?: int}`.
- Validates all refs exist and are `status="ready"`.
- Caps at `MAX_SEARCH_REFERENCES = 20` (→ 400 `bad_request`).
- Deduplication: if a `pending`/`running` search with the same sorted `reference_ids` and
  same `person_id` exists, returns it (`deduped: true`) without creating a new job.
- Enqueues `MATCH_REFERENCE` at priority 150.
- Response: `{search_id, status, deduped}`.

**`GET /api/people/searches/{search_id}`**:
- Response: `{status, scanned, total, percent, person_id, failure_reason, result}`.
- `result` is `null` while running; the full result doc once `status == "ready"`.
- `percent = round(100 * scanned / total)` (0 when total == 0).

**Deduplication key:** `json.dumps(sorted(reference_ids))` + `person_id` (both must match for a
dedupe hit).  A completed (`ready`/`failed`) search is never deduped — the client may re-trigger.

### v3 Detection Threshold Gate — `ref_det_threshold = 0.80`

`PersonReference` rows with `det_score < 0.80` are marked `low_confidence` in the quality flags
at embed time.  The `POST /people/searches` endpoint rejects any reference in the `low_confidence`
state with `409 not_ready` — the UI must prompt the user to try a clearer photo.  (The threshold
is a named config constant so it can be tightened from benchmark results without a schema change.)

### v3 UI Flow — Panel → Banner → Modal (no popover)

The v2 popover-on-hover is removed.  The new flow:

1. **Photos panel** (persistent drawer in the review sidebar): shows uploaded reference thumbnails
   with detected-face bboxes, multi-upload via drag-drop or file picker, per-photo remove/undo,
   and a "Search library" CTA.  Source-of-truth gating: photos below `ref_det_threshold` show a
   warning badge and are excluded from searches.
2. **Progress banner** (non-blocking): once a search is running, a slim top-of-screen banner shows
   `{scanned}/{total}` with a `<progress>` element (`aria-live="polite"`).  The UI remains fully
   interactive (no spinner gate).  When `status == "ready"` the banner transitions to a folded
   **"Review X matches"** CTA chip.
3. **Review modal** (widened, `max-w-4xl`): opened by the CTA; shows the full `result.videos` and
   `result.clusters` lists in tier sections (strong / likely / possible).  User selects clusters to
   confirm.  Confirm calls `POST /api/people` (create) or `POST /api/people/{id}/attach-references`
   (enrich).  On success: invalidate `people`, `queue`, `videos`, `personKeys.detail`.  Empty-state
   paths for zero matches and failed searches.

URL state (`?search=<id>`) persists across page refreshes so a user can navigate away and return to
an in-progress search.

### v3 Dedupe + Caps + Priority

| Setting | Value | Rationale |
|---|---|---|
| `MAX_SEARCH_REFERENCES` | 20 | bounds query-vector matrix; covers realistic multi-photo use |
| `MATCH_REFERENCE_PRIORITY` | 150 | yields to scan (100) + embed (120) + cluster (130) jobs |
| Dedupe window | `pending` or `running` status | prevents duplicate scans from impatient double-submit |
| `_VIDEO_TOP_K` | 200 | display cap; `videos_truncated` flag surfaced in result doc |
| `_CLUSTER_TOP_K` | 100 | suggestion cap; `clusters_truncated` flag |
| `_CHUNK` | 2 000 faces | progress granularity vs. transaction overhead |

### v3 Reaper / TTL

`ReferenceSearch` rows are expired after **7 days** (`created_at < now - 7d`).  The reaper runs
in the worker loop alongside `reclaim_orphans` (periodic, every `reclaim_interval`).  Rows in
`pending`/`running` states are excluded from the reaper to avoid expiring an in-flight scan.
The result document (JSON blob in `result`) is the only payload; there are no artifact files to
clean up — only the DB row is deleted.

### v3 Non-Goals

- **Mobile drawer** — the panel layout is desktop-first; a responsive drawer is a follow-up.
- **Manual face re-selection** — the user selects clusters, not individual faces; face-level
  disambiguation is a Phase 2 feature.
- **Immediate biometric erase on upload cancel / remove** — unattached references (`person_id IS
  NULL`) are reaped by the existing 7-day TTL reaper (prune-on-write + periodic worker loop).
  Instant deletion is not guaranteed; the privacy note in the README documents this.
- **`assign_online` / `auto_merge` integration** — references never feed the auto-lock or
  auto-merge paths in Phase 1 (poisoning guard, §6.4 of v2).  They remain suggestion-only.
- **Real-time push** — progress is poll-based (`GET /people/searches/{id}`); WebSocket/SSE are
  not added in this phase.
