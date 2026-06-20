# Reference-Image Person Search & Tagging — Design

**Date:** 2026-06-20
**Status:** Draft (pending multi-persona design review + user review)
**Branch:** `feat/people-reference-image`

## 1. Summary

Add the ability to **upload a reference photo of a person** and use it to (a) discover
which videos in the library contain that person, (b) confirm/tag those appearances onto a
person, and (c) keep the photo as both the person's **cover thumbnail** and a **stored
reference embedding** that improves future auto-matching.

The upload flow is **unified** across three intents, all served by the same pipeline:

1. **Search** — upload any photo, find matching videos/clusters (person may or may not exist yet).
2. **Enrich** — upload a clear photo for an *existing* tagged person to set their thumbnail and improve matching.
3. **Create** — upload a photo to create a *new* named person, then find + tag their videos.

Matches are always **suggested, never auto-applied** — the user confirms, reusing the
existing review/lock/undo machinery. Phase 1 ships **Approach A** (rank existing
face-clusters by similarity); a face-level "loose matches" sweep is deferred to Phase 2.

## 2. Goals / Non-Goals

### Goals
- Upload an image (PNG/JPEG) from the **People page** and a **Person detail view**.
- Embed the uploaded face through the existing inference seam (local or remote backend).
- Rank existing **unreviewed face-clusters** by cosine similarity to the uploaded face, bucketed into confidence tiers.
- Present ranked matches **grouped by cluster**; user confirms whole groups.
- On confirm, reuse existing `name_cluster` / `bulk-assign` ops so faces are locked, undoable, and feed auto-assign.
- Persist the uploaded photo as: an aligned **crop** (small cover), the **original image** (detail view), and a **reference embedding** folded into the person's representatives.
- Set the uploaded crop as the person's **cover thumbnail** (override of the in-video crop).

### Non-Goals (this phase)
- Face-level nearest-neighbor sweep over ungrouped/noise faces (Phase 2, "loose matches").
- Player right-side panel or a global "search by face" bar (not selected).
- Suggesting that an upload matches a *different already-confirmed person* (merge-people flow). Out of scope; revisit later.
- Multi-face disambiguation UI (if the upload has several faces we auto-pick the best; see §7).
- Re-running detection/embedding on already-processed videos.

## 3. Decisions (from brainstorming)

| Question | Decision |
|---|---|
| Primary goal | All three (search / enrich / create), unified, phased |
| Match handling | Suggest; user confirms (reuse review + lock + undo) |
| Reference photo | Keep **thumbnail + reference embedding** |
| Entry points | **People page** + **Person detail view** |
| Result granularity | **Grouped by cluster** |
| Approach | **A** (rank existing clusters); Phase 2 adds B-style loose-match sweep |

## 4. Architecture Overview

```
                      ┌─────────────────────────────────────────┐
  Upload image        │  POST /people/references (multipart)     │
  ───────────────────▶│  detect → align → embed (inference seam) │
                      │  pick best face → store crop+image+embed  │
                      │  → PersonReference(person_id=NULL)         │
                      └──────────────────┬──────────────────────┘
                                         │ reference_id
                                         ▼
                      ┌─────────────────────────────────────────┐
  Find matches        │  GET /people/references/{id}/matches      │
  ───────────────────▶│  cosine(ref.embedding, cluster.centroid)  │
                      │  → tier (strong/likely/possible) + samples │
                      └──────────────────┬──────────────────────┘
                                         │ ranked candidate clusters
                                         ▼
                      ┌─────────────────────────────────────────┐
  Confirm             │  New:   POST /people {name, ref_id, clusters[]}
  ───────────────────▶│  Exist: POST /people/{id}/references/{ref_id}/attach {clusters[], set_cover}
                      │  → attach ref (+cover), bulk-assign clusters (lock, undoable)
                      └─────────────────────────────────────────┘
```

The three steps are deliberately separate, persisted objects so each is independently
testable and the embedding is computed **once** (at upload) and reused at confirm time.

## 5. Data Model Changes

### 5.1 New table: `person_references`
A first-class record of an uploaded reference photo. May be **unattached** (`person_id`
NULL) between upload and confirm.

| Column | Type | Notes |
|---|---|---|
| `id` | int PK | |
| `person_id` | int FK → people.id, **nullable** | NULL = uploaded but not yet attached |
| `embedding` | LargeBinary | 512-d float32, L2-normalized (same format as `faces.embedding`) |
| `crop_sha` | str | SHA-256 of the aligned 112×112 crop artifact (CROP kind) — used for cover |
| `image_sha` | str, nullable | SHA-256 of the original uploaded image artifact (REFERENCE kind) |
| `det_score` | float | detector confidence on the chosen face |
| `quality_flags` | int | `QualityFlag` bitmask of the chosen face |
| `created_at` | datetime | for TTL cleanup of abandoned unattached refs |

Index: `(person_id)`. Reference embeddings are included in a person's representatives
(see §6.3), so an attached reference improves future auto-assign and suggestions.

### 5.2 `people` table: cover override
Add `cover_crop_sha` (str, **nullable**). When set, it overrides the
`cover_face_id → faces.crop_sha` lookup. The `/people` response already exposes
`cover_crop_sha`, so the frontend needs no shape change — only the backend resolution
order changes: **`Person.cover_crop_sha` if set, else cover-face crop**.

> Rationale for not reusing `cover_face_id`: a `Face` row requires a real
> `video_id`/`frame_id`; an uploaded photo has neither. A direct SHA override is the
> smallest clean change.

### 5.3 New artifact kind: `REFERENCE`
Add `REFERENCE` to `ArtifactKind` (stored at `artifacts/reference/{sha}.jpg`). Holds the
**original uploaded image** for the detail view. The small aligned crop reuses the
existing `CROP` kind (so the existing `/api/artifacts/crops/{sha}` cover path works
unchanged). The `/artifacts/{kind}/{sha}` route validates against the enum, so it picks
up the new kind automatically.

### 5.4 Migration
One Alembic revision, `down_revision = 'a2b3c4d5e6f7'` (current head):
- `create_table('person_references', ...)`
- `add_column('people', cover_crop_sha)`

`upgrade()` and `downgrade()` both implemented; covered by `test_alembic_upgrade.py`
round-trip.

## 6. Backend Components

### 6.1 Reference embedding (`faces/reference.py` — new, pure-ish seam)
`embed_reference(image: np.ndarray, backend: InferenceBackend) -> ReferenceResult`
- Calls `backend.process_frames([image])` (reuses local/remote seam + factory in `faces/backends.py`).
- Picks the **best face**: prefer `quality_flags == 0`, then max `det_score`; tie-break larger bbox.
- Returns embedding (512-d), aligned crop bytes, det_score, quality_flags.
- Raises a typed error when **no face** is detected (→ 422) and reports **multiple faces** detected (chosen = best; surfaced to UI as info, not an error).

The crop/image bytes are written to the artifact store (content-addressed SHA) by the
router/service layer, not by this pure function.

### 6.2 Cluster ranking (`faces/reference_match.py` — new, pure)
`rank_clusters_for_reference(ref_vec, cluster_rows, top_k, floor) -> list[ClusterMatch]`
- For each candidate cluster, cosine = `dot(ref_vec, cluster.centroid)` (both L2-normalized) via existing `similarity.cosine_to_refs`.
- **Candidate set:** unreviewed clusters (`status == unreviewed`) — the same pool the review queue draws from. Excludes clusters already belonging to the target person (enrich case) and clusters marked not-a-person/noise.
- Tier from existing thresholds: `>= ASSIGN_COS (0.45)` → **strong**; `>= SUGGEST_LIKELY_COS (0.38)` → **likely**; `>= SUGGEST_COS (0.32)` → **possible**; below floor → dropped.
- Returns top-K sorted desc with `cluster_id`, `score`, `tier`, `size`, `hero_sha`, sample crop SHAs, and the distinct video count for that cluster.

> Centroid ranking (not per-medoid max) for Phase 1: cheap, symmetric with the existing
> person-suggestion logic, and good enough at cluster granularity. Documented as a tuning
> lever (medoid-max) if recall proves low.

### 6.3 Representatives integration
Extend the function that builds a person's representative vectors (the
`person_representatives()` path used by online auto-assign and cluster suggestions) to
**append attached reference embeddings** for that person. This is what makes the stored
reference "improve future auto-matching." Reference vectors are unit-norm already and join
the rep matrix directly (no KMeans needed for the handful of references).

### 6.4 API endpoints (`api/routers/people.py`, extended)
- `POST /people/references` — multipart image upload. Embeds, stores artifacts, creates unattached `PersonReference`. Returns `{reference_id, crop_sha, det_score, quality_flags, faces_detected}`. Errors: `422 no_face`.
- `GET /people/references/{ref_id}/matches?person_id=&top_k=` — ranked candidate clusters with tiers + samples. `person_id` (optional) excludes that person's existing clusters.
- `POST /people` — create a new person from a reference: `{name, reference_id, cluster_ids[], set_cover=true}`. Creates Person, attaches reference, optionally sets cover, bulk-assigns the chosen clusters (locks faces; returns undo token).
- `POST /people/{id}/references/{ref_id}/attach` — enrich existing person: `{cluster_ids[], set_cover}`. Attaches reference, optionally sets cover, bulk-assigns clusters.
- `GET /people/{id}` — person detail: name, cover, reference image SHAs, video count, and that person's videos (reuses existing per-person video query). Backs the Person detail view.

Confirm operations reuse the existing **bulk-assign** review op (one `action_log` entry,
undoable) rather than introducing a parallel locking path. Upload size/type limits and
validation per §9.

### 6.5 Cleanup
Unattached `PersonReference` rows (and their orphan artifacts) older than a TTL (e.g. 24h)
are eligible for cleanup. Phase 1: a small reaper invoked opportunistically (or a worker
job if one exists); if neither is cheap, leave a documented TODO and a manual prune — not
a blocker, since orphans are tiny and content-addressed.

## 7. Edge Cases & Error Handling

| Case | Behavior |
|---|---|
| No detectable face in upload | `422 no_face`; UI shows "No face found — try a clearer, front-facing photo." |
| Multiple faces in upload | Auto-pick best (quality→det_score→bbox); UI notes "N faces found, using the clearest." Manual pick = Phase 2. |
| Low-quality chosen face (flags ≠ 0) | Still usable; UI warns it may match poorly. Not blocked. |
| No clusters above floor | "No matches found yet." Person can still be created with just the reference (cover + future matching). |
| Upload too large / wrong type | `413` / `415` with clear message; enforce max bytes + content-type allowlist. |
| Reference for an existing person already has cover | `set_cover` defaults true on explicit upload; user can keep existing cover by unticking. |
| Remote ML backend unavailable | Surface `503`-style "matching service unavailable, try again" (maps `RemoteUnavailable`). |
| Confirming a cluster that was reclustered (stale version) | Reuse existing version-guard in the review op; return the same conflict response the review queue uses. |

## 8. Frontend Components (React + React Query + shadcn)

- **`ReferenceUploadDialog`** — shared dialog: drag/drop or file-pick, preview, calls `POST /people/references`, shows detected-face crop + tier-bucketed candidate clusters (reusing the existing review tile/sample-crop components), lets the user select clusters and (for new) enter a name, then confirms. Strong matches pre-selected; likely/possible unchecked by default.
- **People page** — add two actions: a header **"Add person from photo"** (create flow) and a per-card **"Find more / set photo"** affordance (enrich flow) opening the same dialog seeded with the person.
- **Person detail view** (`/people/:id`, new route) — shows reference photo + cover, that person's videos grid (reuses library tile), and an **"Upload reference / find more videos"** button. Replaces today's "card links straight to `/library?people=`" with a real detail page (the library-filter link stays available as "see in library").
- **Hooks** (`hooks/queries/people.ts`) — `useUploadReference`, `useReferenceMatches`, `useCreatePersonFromReference`, `useAttachReference`, `usePerson(id)`. Invalidate `people`, `review`, and person-detail queries on confirm.

The dialog is the single source of truth for the match-review UX; both entry points mount it.

## 9. Security / Privacy / Limits

- **Local-first**: uploaded images never leave the box except, in remote-ML mode, the
  same JPEG-over-HTTPS path already used for frames (bearer-token guarded). No new
  external egress.
- **Upload validation**: content-type allowlist (`image/jpeg`, `image/png`, `image/webp`),
  max size (e.g. 15 MB), decode with the existing image stack; reject undecodable input.
- **Artifacts are content-addressed** (SHA-256) and served by the existing validated route
  (kind enum + hex SHA), so the new REFERENCE kind inherits path-traversal safety.
- **PII note**: a reference photo is biometric data; it stays in the local artifact store
  under the user's data dir, same trust boundary as existing crops. Document in README.

## 10. Testing Strategy (TDD)

- **Pure functions** (`reference.py`, `reference_match.py`): unit tests with synthetic
  embeddings — best-face selection, tier bucketing at threshold boundaries, exclusion of
  noise/own-person clusters, top-K ordering, empty/edge inputs. License-clean fixtures
  only (per project constraint).
- **Representatives**: test that an attached reference vector participates in auto-assign /
  suggestion ranking.
- **Migration**: `test_alembic_upgrade.py` round-trip (upgrade + downgrade).
- **API**: FastAPI TestClient — upload (happy/no-face/too-large/bad-type), matches
  (tiering, person exclusion), create-from-reference, attach-to-existing (cover + lock +
  undo token), person-detail.
- **Cover resolution**: `/people` returns the override SHA when set, falls back otherwise.
- **Frontend**: component tests for the dialog (upload → candidates → select → confirm),
  no-face and no-matches states, and the detail view route.

## 11. Phasing

- **Phase 1 (this spec):** everything above — Approach A, cluster-grouped suggestions,
  reference storage + cover + representatives, People-page + detail-view entry points.
- **Phase 2 (deferred):** face-level "loose matches" sweep over ungrouped/noise faces;
  multi-face manual disambiguation; "this might be the same as person X" cross-person
  suggestions; Player-panel and global face-search entry points.

## 12. Open Questions / Assumptions (defaulted for autonomous build)

1. **Multiple references per person** — supported (additive list). Latest explicitly-set
   upload becomes cover; all attached references feed representatives. *Assumption.*
2. **Candidate pool = unreviewed clusters only** for Phase 1 (not other people's clusters).
   *Assumption; documented as the conservative choice.*
3. **Cover default** — explicit upload sets cover unless the user unticks. *Assumption.*
4. **Unattached-reference cleanup** — TTL reaper if cheap, else documented TODO + manual
   prune. *Assumption.*

These are defaulted so the overnight build can proceed; all are called out for the user's
spec review and easy to revisit.
