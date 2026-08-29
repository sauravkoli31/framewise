# Browse & Review UX — Design Spec

**Date:** 2026-06-07
**Status:** Approved (design) — pending spec review → implementation plan
**Origin:** Brainstormed from the user's UX take + the multi-persona UX review (`docs/ux-review.md`). Visual direction validated via the brainstorm companion (mockups in `.superpowers/brainstorm/`).

## 1. Goal

Make Framewise's core loop — **name faces → find videos by who's in them → watch** — fast, clear, and scalable. Five changes across Review, People, Library, and Home, plus the backend query/serializer work to support them.

## 2. Locked decisions (from brainstorm)

- **Delivery:** one combined spec (this doc).
- **Review faces:** *deselect-non-matching* model — faces default-selected; uncheck the ones that don't belong; they return to unsorted.
- **Library people chips:** a dedicated multi-select strip is the people filter (not a dropdown); multi-select = **AND** by default (video must contain all selected), with an **All/Any** toggle once 2+ are selected.
- **Search/filter breadth:** ship search **and** all filters (people via the strip; file type; size min/max; sort) together.
- **Review naming control:** the name field *is* the merge control — the primary button morphs **Name ⇄ Merge** depending on whether the typed name matches an existing person; a dropdown opens **above** the field showing fuzzy matches; no separate merge button.
- **Library top bar:** search on the left at a fixed max-width; **Type · Size · Sort** as plain dropdowns on the right.
- **Review face tiles:** smaller (denser grid).

## 3. Scope

**In scope (this feature):**
1. People ↔ Review separation, review-entry banner, nav count badge.
2. Review redesign: deselect-default selection, bulk select tools, skip + prev/next + skipped-revisit, Name⇄Merge morph button with dropdown-above + fuzzy search, "same as previous," and loading **all** faces of a cluster (fixes the silent 50-cap).
3. Library: title+person search, Type/Size/Sort dropdowns, multi-select people/groups strip (AND/Any).
4. Home: the same search; while searching, results replace the curated feed.
5. Backend: extended `/videos` query (search, file type, size, sort, cluster filter), card-serializer metadata (capture date, size), review-queue total, and an atomic "assign a subset of a cluster's faces" path.

**Out of scope (tracked in `docs/ux-review.md`, not this feature):** Continue-watching row & on-card progress bars; codec-unplayable fallback; privacy panel / person-delete; responsive/touch pass; scrub-thumbnail preview; visual-design-system token overhaul. Home keeps its existing feed; we only add the search box on top.

## 4. Feature specs

### F1 — People ↔ Review separation + discoverability

- People (`/people`) and Review (`/review`) remain distinct routes (already true). No merging.
- **Review entry banner** on the People page, above the grid: `"{N} face groups waiting to be named — Review now →"`, linking to `/review`. Hidden when `N == 0`.
- **Nav count badge** on the "Review" nav item in `Shell.tsx` when `N > 0` (small pill with the count).
- `N` = total unreviewed clusters (see §5 review-queue total).

### F2 — Review redesign

Single-cluster queue (`/review`), one group at a time. New behaviors:

**Selection model (deselect-non-matching):**
- All faces in the current cluster render **selected by default**.
- Clicking a face toggles it; deselected faces are visually dimmed with a "↩ unsorted" hint.
- **Bulk tools:** Select all · Deselect all · Invert, plus a live "`{selected} of {total} selected`" count.
- On confirm (Name/Merge/Same-as): the **selected** faces are assigned to the person; **deselected** faces are ejected back to unsorted — atomically, one undo token (see §5).

**Naming control (Name ⇄ Merge morph):**
- A single combobox is the hero (its own boxed row). Typing filters people.
- A dropdown opens **above** the field (the field sits low on screen) listing fuzzy matches: cover thumb + name + `"{face_count} faces · existing"`, plus a `+ Create new person "{query}"` row last.
- **Primary button morphs:**
  - Typed/highlighted name matches an existing person → **"Merge into {Name} →"** (distinct color) — assigns selected faces to that existing person.
  - New name (no match / Create row) → **"Name {selected} selected →"** — creates a new person.
- Keyboard: type (fuzzy) · ↑/↓ move highlight · Enter = name/merge highlighted · this is the same primitive the a11y review wanted (`aria-activedescendant`, roles, Enter/Esc).

**Fuzzy search (people combobox):** client-side over the in-memory people list. Ranking: exact > prefix > substring > subsequence/typo-tolerant; case-insensitive. ("Mo", "mmo", "moom" all surface "Mom".)

**Quick actions (secondary row):** `Same as "{lastNamed}"` (one-click assign selected faces to the last-named person; keyboard `P`), `Skip`, `Not a person`.

**Navigation:** `←` prev / `→` next group; **Skip** advances without acting; a **"Skipped ({k}) ▾"** menu lists skipped clusters to jump back to. Skip is client-side (a local skip set + ordered pointer over the loaded queue); it resets on reload (no backend snooze this round).

**Load all faces:** the cluster face grid must page through **all** faces via the existing cursor (infinite fetch), not just the first 50. Virtualize the grid for large clusters. The header count and the rendered set must agree.

**Density:** smaller face tiles (denser grid, ~12 per row on desktop).

### F3 — Library

**Top bar:** search input on the left at a fixed max-width (~340px); on the right, dropdowns: **Type**, **Size**, **Sort**. Each dropdown shows a count/active badge when set.
- **Search:** matches video **title (filename)** and **person name**; debounced; drives the same query as filters.
- **Type:** multi-select of container/extension (mp4, mov, mkv, avi, …) sourced from the library.
- **Size:** min/max (human units → bytes).
- **Sort:** Newest · Oldest · Longest · Recently watched · Largest file. Default Newest.

**People/groups strip** (below the bar): horizontal, scrollable.
- **Named people** first (solid): cover + name.
- **Unnamed groups** after (dimmed, dashed avatar): sample crop + "Group" label — signalling "not reviewed yet."
- **Multi-select:** clicking a chip toggles it; selected chips get an accent ring + order badge. The grid shows videos matching the selected entities; **All** (AND, default) vs **Any** (OR) toggle appears once 2+ are selected.
- Selections combine with search + Type/Size/Sort.

**Results grid:** existing virtualized grid; cards unchanged (per decision). Replace manual "Load more" friction is out of scope here (keep current paging behavior).

### F4 — Home

- Add the **same search box** (and the Type/Size/Sort + would-be strip can be Library-only; Home gets search box + the shared filter dropdowns are optional — minimum: search box).
- **Empty query →** the existing curated feed renders unchanged.
- **Non-empty query →** the feed is replaced by the **shared results grid** (identical component/behaviour to Library's results), so searching feels the same on both pages.

## 5. Backend changes & API contracts

All endpoints keep the existing `{ ok, data | error }` envelope.

### 5.1 `GET /videos` — extend query params
Existing: `people`, `match`, `ids`, `cursor`. **Add:**
- `q` (string): case-insensitive search over `Video.filename` **and** associated `Person.name` (join via `Face`, non-ignored). Ranked: exact/prefix before substring. Baseline = SQL `LIKE` + ranking expression (trigram/fuzzy optional, noted not required).
- `clusters` (csv ints): filter by face **cluster_id** (for unnamed-group chips). Parsed/clamped like `people`.
- `match` now applies across the **union** of `people` + `clusters` selectors: `AND` ⇒ a video must match **all** selected selectors (count distinct matched selectors == number selected); `OR` ⇒ any.
- `filetype` (csv): match `Video.container` (and/or extension) ∈ set.
- `size_min`, `size_max` (ints, bytes): bound `Video.size`.
- `sort` (enum): `newest` (default) | `oldest` | `longest` | `recent_watch` | `largest`. Maps to order-by (`fs_created`/`added_at` desc/asc, `duration` desc, `WatchHistory.watched_at` desc, `size` desc). Cursor pagination must be stable per sort.

### 5.2 `GET /videos` card serializer — add fields
Add `size` and `fs_created` (capture date) to each card item (needed for Size filter display and date sort; also unblocks the date-as-title improvement later). No card UI change required now beyond what F3 needs.

### 5.3 People/groups strip data
No new endpoint required: compose client-side from
- `GET /people` (named: id, name, cover_crop_sha, face_count), and
- `GET /clusters/review` (unnamed groups: cluster_id, size, sample_crops[0] as cover).
If composition proves heavy, a future `GET /library/filters` can merge them — **not** in this round.

### 5.4 Review-queue total (for banner + badge)
Extend `GET /clusters/review` response with `total` (count of all unreviewed clusters), so People's banner and the nav badge show the real backlog, not the page length.

### 5.5 Atomic subset assignment (deselect model)
Extend `POST /clusters/{cid}/name` (and `bulk-assign`/`merge` where applicable) to accept an **optional** `face_ids` array:
- When provided, only those faces are assigned to the person (existing via `person_id`, or new via `name`); **all other faces in the cluster are ejected to unsorted in the same transaction**, with a **single** version bump and a **single** undo token.
- When omitted, behavior is unchanged (assign whole cluster).
- "Merge into existing" = `name` with `person_id` (+ optional `face_ids`). The standalone merge button is gone from the UI; the existing `/clusters/merge` and `/clusters/bulk-assign` endpoints remain for any multi-cluster flows but are not required by F2.

### 5.6 Cluster faces — already paginated
`GET /clusters/{cid}/faces?cursor=` already pages at 50 with `next_cursor`. No backend change; the frontend must consume the cursor to load all faces (§F2).

## 6. Frontend components & files

**New components (`frontend/src/components/`):**
- `SearchBar` — debounced input; shared by Library & Home.
- `FilterMenu` (generic dropdown) → `TypeFilter`, `SizeFilter`, `SortMenu` instances.
- `PeopleStrip` — multi-select named + unnamed chips, All/Any toggle.
- `VideoResults` — shared results grid (people/clusters/q/filters/sort) used by Library and Home-when-searching.
- Review: enhance `NameCombobox` into the Name⇄Merge combobox (dropdown-above, fuzzy, activedescendant); `ReviewToolbar` (bulk select), `ReviewNav` (prev/next/skipped). `FaceGrid` gains smaller tiles + virtualization + load-all.

**Modified:** `app/Review.tsx`, `app/Library.tsx`, `app/People.tsx`, `app/Home.tsx`, `app/Shell.tsx`, `components/NameCombobox.tsx`, `components/FaceGrid.tsx`, `lib/api/client.ts`, `lib/api/models.ts`, plus a small fuzzy-match util (`lib/fuzzy.ts`).

**API client (`client.ts`) additions/changes:**
- `fetchVideos` gains `q`, `clusters`, `filetype`, `size_min`, `size_max`, `sort`.
- `nameCluster` gains optional `face_ids`.
- `fetchReviewQueue` result gains `total`.
- People/groups strip composes from existing `fetchPeople` + `fetchReviewQueue` (no new endpoint).
- models updated for new card fields (`size`, `fs_created`) and review `total`.

## 7. Data flow / state

- **Library/Home filter state** lives in the URL (`useSearchParams`), extending today's `people`/`match` with `q`, `clusters`, `filetype`, `size_min`, `size_max`, `sort` — bookmarkable, shareable, survives refresh.
- **Review** keeps local state: the loaded queue (infinite), a pointer (prev/next), a skip set, the current cluster's faces (infinite, default-selected Set), the last-named person, and toast/undo. A single recent-undo is retained (full undo-stack is a stretch goal, not required).

## 8. Parallelization / work breakdown

Designed so independent agents don't collide on files. **Shared contracts are fixed by this spec**, so frontend tracks can code against them before the backend lands.

**Phase 0 (sequential, fast — do first):** `lib/api/client.ts` + `lib/api/models.ts` + `lib/fuzzy.ts` — the shared API surface and util. One agent. Everything else depends on these signatures (defined here), so land them first to avoid churn.

**Phase 1 (parallel after Phase 0):**
- **Track BE-1 — videos query:** `videos.py` — `q`, `clusters`, `filetype`, `size_min/max`, `sort`, union match, + card `size`/`fs_created`. (backend, isolated file)
- **Track BE-2 — clusters:** `faces.py` (or review module) — review-queue `total`; optional `face_ids` on `name` (atomic subset assign + eject). (backend, isolated file)
- **Track FE-Review:** `Review.tsx`, `NameCombobox.tsx`, `FaceGrid.tsx`, `ReviewToolbar`, `ReviewNav`. (F2)
- **Track FE-Library/Home:** `Library.tsx`, `Home.tsx`, `SearchBar`, `FilterMenu`/`TypeFilter`/`SizeFilter`/`SortMenu`, `PeopleStrip`, `VideoResults`. (F3, F4)
- **Track FE-People/Shell:** `People.tsx`, `Shell.tsx` — banner + nav badge. (F1; small)

File-overlap note: only Phase 0 touches `client.ts`/`models.ts`; Phase-1 tracks touch disjoint files. Run Phase-1 agents in **git worktrees** (isolation) to be safe, then integrate. BE and FE tracks are independent (FE codes to the spec'd contracts; integrate when BE lands).

**Phase 2:** integration + end-to-end check (filters↔strip↔search↔sort; deselect→name/merge→undo; banner/badge counts; load-all faces).

## 9. Testing

- **Backend (pytest):** `/videos` with each new param + combinations (q ranking, clusters filter, AND/OR union, filetype, size bounds, each sort); review `total`; `name` with `face_ids` (subset assigned, rest ejected, single version bump, undoable). Follow existing `tests/test_api_*` patterns.
- **Frontend (vitest + msw):** fuzzy util ranking; NameCombobox keyboard + morph (Name⇄Merge) + dropdown-above; FaceGrid default-selected/bulk/load-all; Review skip/prev/next/skipped + same-as-last + deselect→confirm; PeopleStrip multi-select All/Any; SearchBar debounce; Library/Home URL-state + results; People banner + Shell badge. Follow existing `__tests__` patterns.
- **DoD:** typecheck + lint + frontend tests + backend tests green; the golden flows above pass.

## 10. Open questions / assumptions

- **Fuzzy video search** baseline is `LIKE` + prefix ranking (retired embedded database); true typo-tolerance (trigram) is optional and not required for acceptance.
- **Skip** is session-local (no persisted snooze) this round.
- **Undo** keeps the current single-most-recent behavior; a multi-action undo stack is a stretch goal, not required.
- Home's filter dropdowns/strip are optional; the **required** Home change is the search box + results-replace-feed.
