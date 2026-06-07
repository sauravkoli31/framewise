# Framewise — UX/UI Exploratory Review

**Date:** 2026-06-07
**Method:** Multi-persona heuristic review. Senior UX/UI personas, each reading the actual frontend source (`frontend/src/`), producing grounded, file:line-cited critiques. Purely exploratory — no code changed.
**Scope:** React 19 + React Router + TanStack Query + Tailwind frontend of Framewise, a local-first, face-aware personal video library.

> Strongest signal = **convergence**: where independent personas flagged the same issue without coordinating. Those lead the synthesis.

---

## Executive synthesis

### 🔴 Convergent themes (multiple personas, independently)

**1. The face-naming combobox is broken for keyboard — and naming *is* the product.**
Flagged **Critical** by Accessibility and Power-user. In `NameCombobox.tsx:29-49`, options only fire on `onMouseDown`; no arrow-key nav, no `aria-activedescendant`, and **Enter only *creates a new* name** — it does nothing for an existing person. The most common action ("more Mom" → pick existing) is mouse-only; screen-reader users are hard-blocked from it.

**2. Review has no keyboard loop between clusters.**
Accessibility + Power-user. After each action, `Review.tsx:31-36` reloads the queue and the combobox unmounts — focus drops to `<body>`, nothing re-focuses. ~10 actions and two mouse trips per cluster; ~200 forced mouse reaches at 200 clusters. Defeats the point of a triage queue.

**3. Undo is a 6-second, single-slot race.**
Interaction + Accessibility + Power-user. Undo token lives only in the current toast (`Review.tsx:49`, `Toast.tsx:3-9`); each new action overwrites the previous token and it auto-dismisses in 6s. Name A → name B → A's undo is gone. No undo stack.

**4. Settings launches background ML jobs with zero acknowledgement.**
Interaction (4 findings) + Onboarding. Rescan/Rebuild/Delete in `Settings.tsx:18-32` discard return values, never reflect `isPending` (double-submit risk), and **errors render at the page bottom inside the unrelated "Add source" form** (`Settings.tsx:81`). The live job feed (`Activity.tsx`) exists but the screen that *starts* jobs has no link to it and no "started" confirmation.

**5. Empty states describe the next step but never link to it.**
Onboarding **Critical**. `EmptyState.tsx` has no action slot; no `useNavigate` or empty-state `Link` anywhere. Home says "Add a source in Settings" (`Home.tsx:16-17`) with no button. Add-Source itself is undefined ("Sources", "media roots"), relative-path against an invisible root, raw errors.

**6. `opacity-*` is doing the job of a color system → muddy + failing contrast.**
Visual + Accessibility. No gray ramp; secondary text is white at 40/50/60/70/80% used interchangeably (46 instances). Measured failures: white/30 = 2.71:1, opacity-40 = 3.81:1, both below 4.5:1 AA (`VideoCard.tsx:16`, `Library.tsx:50`).

**7. Active state & status conveyed by color alone, silently.**
Visual + Accessibility. Active nav is only `text-accent`, no `aria-current`, no underline (`Shell.tsx:4-5`). Status changes (jobs, loading) have no `aria-live` (`JobsIndicator.tsx:15-21`).

### Prioritized opportunities

**Tier 1 — core workflow (mostly frontend, high leverage):**
1. Make Review a true keyboard queue: autofocus combobox on cluster change + arrow/Enter to pick-existing-or-create + a "Skip" action (themes #1, #2 + skip).
2. Wire merge + bulk-assign — backend already exposes `/api/clusters/merge` and `/api/clusters/bulk-assign`.
3. Fix undo: recent-actions stack + persistent "Undo last"; don't auto-expire undoable toasts.

**Tier 2 — trust & feedback:**
4. Close the Settings → Activity loop: pending states, success toasts linking to Activity, row-scoped errors.
5. Actionable empty states + a real first-run path + a self-explanatory Add-Source form.

**Tier 3 — design system & a11y foundation:**
6. Replace the opacity pseudo-ramp with neutral text tokens; fix the <4.5:1 cases.
7. `aria-current` + non-color active state; `aria-live` for status; global `:focus-visible`.
8. One shared `<Button>`, one page container, bring the favicon mark into the header.

---

## 🆕 Wave 2 synthesis (5 fresh lenses: content, responsive, privacy, performance, media)

Wave 2 deliberately used non-overlapping lenses to find net-new issues. It surfaced **two correctness bugs** (not mere polish) and one dominant structural theme.

### ⚠️ Correctness bugs (beyond UX)
- **Review silently shows only the first 50 faces of any cluster.** `Review.tsx:25-29` calls `fetchClusterFaces(cid)` with no cursor; backend hard-caps at `PAGE=50` (`faces.py:14`). The header reports the *true* size (`Review.tsx:87`, e.g. "300 faces") but `FaceGrid` renders ≤50 with no "load more" and no indication the rest exist. Because clusters are sorted size-desc, the **largest** clusters — the first ones reviewed — are exactly where decisions are made on a hidden ~17% sample. Ejecting "bad" faces can't touch the 250 you can't see. *(Kenji, Critical.)*
- **Codec-unplayable videos fail silently.** `Player.tsx:43-48` has no `onError` and `VideoDetail.tsx:43` ignores the backend's `v.playable` flag, rendering `<Player>` unconditionally. Home videos are overwhelmingly HEVC/MOV/AVI — formats browsers often can't decode → the user gets a black box with no message. *(Nadia, Critical.)*

### 🔭 Dominant theme — the backend is consistently ahead of the UI
Multiple personas independently found **built, stored capabilities the UI never surfaces**:
- `/api/clusters/merge` + `/api/clusters/bulk-assign` exist, client wraps neither *(confirmed by Priya wave 1, Elena & Kenji wave 2)*.
- **15 preview frames per video** are generated and stored for "UI hover-scrub" (`frames.py:39`) — no endpoint, no UI *(Nadia)*.
- **`fs_created` (capture date)** — the single most important field for home videos — is in the model and used by an "On this day" builder, but never serialized to cards/detail; filenames (`IMG_4821.MOV`) are used as titles instead *(Nadia)*.
- **Watch progress / `completed`** is captured reliably and resume works — but there's no "Continue watching" row and no on-card progress bar *(Nadia)*.
- Backend ships **"Recently added", "On this day", "Unwatched"** row builders; Home renders rows generically, so new shelves are nearly free *(Nadia)*.
- **`v.playable` / "Preview only" status** computed but unused *(Nadia)*.
> Highest leverage in the whole review: a lot of user value is one thin serializer/endpoint/wire-up away.

### 🆕 New cross-cutting themes
1. **Privacy/trust story is untold, and there's no "forget this person."** A face-recognition product on family videos never states its on-device/local-first promise in-UI, never discloses it stores face crops + embeddings + watch history, and offers **no way to delete a person** (no backend endpoint) — only nuking the whole source. *(Elena — Critical.)*
2. **Responsive/touch is essentially unaddressed.** Viewport meta is present and `VirtualGrid` is width-aware (good), but the **nav bar has no wrap/hamburger** and collides with the jobs pill on phones, nav links + rename/save/✕ are **sub-44px touch targets**, and the app is **hover-driven** (Rescan-vs-Rebuild safety lives only in `title=` tooltips invisible on touch). *(Marcus — High.)*
3. **Scale gaps once you have hundreds of people.** People grid is **un-virtualized and covers lack `loading="lazy"`** (500 image requests on mount); FaceGrid un-virtualized; rapid naming triggers a **2-3 query invalidation storm** (incl. the unbounded people list) with no optimistic advance. *(Kenji — High.)*
4. **Copy leaks engineering internals.** Activity renders raw enums (`scan_source`, `detect_faces`, `embed_faces`) verbatim; "source" vs "Folder" conflict on one screen; "the configured media roots" jargon; "live/polling" transport terms; `group(s)`/`face(s)` parenthetical plurals; lowercase `save`/`rename` vs Title-case buttons. *(Sofia — High.)*
5. **Media-app table stakes missing.** No autoplay-next/"Up next", no playback-speed, no app-level keyboard shortcuts, silent resume (no "Resume from 12:34 / Start over"), no `poster` (black box during load). *(Nadia.)*

### Corroborations of wave 1 (raised confidence)
- Server-down handled only on Home → other tabs show misleading empties *(Sofia #12 ↔ Tomás #5)*.
- Inconsistent max-widths, and capped pages are **left-aligned with no `mx-auto`** (wasted right gutter on wide screens) *(Marcus #9 ↔ Aisha #6)*.
- Horizontal shelves lack scroll affordance/snap *(Marcus #7 ↔ Aisha #12)*.
- Rescan/Rebuild indistinguishable + destructive framing; Elena adds: **Rebuild never warns it erases all your naming labor** *(↔ Maya #5, Tomás #7)*.
- Generic/raw error messages *(Sofia #4 ↔ Tomás)*.

### Revised top opportunities (both waves)
1. **Fix the two correctness bugs** — Review 50-face truncation (paginate + virtualize FaceGrid) and codec-unplayable silent failure (gate on `playable`, add `onError`, poster).
2. **Surface what's already built** — wire merge/bulk-assign, add a "Continue watching" row + on-card progress, show capture date as title, expose preview-frame scrub. Mostly thin serializer/endpoint work.
3. **Make Review a true keyboard queue** (wave 1 Tier 1) — still the highest-frequency workflow win.
4. **Tell the privacy story + add "forget this person"** — converts strong architecture into felt trust.
5. **Responsive/touch pass** — wrap/collapse the nav, 44px targets, focus-visible parity for hover states.
6. **Humanize copy** — enum label map, terminology unification, real plurals.

---

# Wave 1 — detailed persona reports

## 1. Onboarding & Information Architecture — Dr. Maya Chen

**What works well**
- Empty states explain the causal chain (`People.tsx:53-54`) and name the next action (`Home.tsx:16-17`).
- The error empty state is diagnostic ("Is the Framewise server running?", `Home.tsx:11-12`).
- Review is well-scoped as a single-focus queue ("Who is this?" + progress, `Review.tsx:86-87`).
- Destructive actions carry plain-language consequence warnings ("your video files are NOT touched", `Settings.tsx:53,59`).
- Undo is wired through every Review mutation (`Review.tsx:49,54,59`).

**Findings**
1. **[Critical]** Every empty state describes the next step but never links to it — cold-start is a series of dead ends. `EmptyState.tsx` has no action slot; only internal Links are nav + `library?people=` + "Back to Library". → Add an `action: {label, to}` slot; Home zero-state gets a primary "Add your first source" CTA.
2. **[High]** No first-run/onboarding moment — index always lands on the discovery feed `Home.tsx` even at zero state. → Detect zero-source and route to a one-screen welcome with the value prop + "Add a folder."
3. **[High]** "Sources" is the load-bearing first concept and never defined; the "Folder" input is a trap (`Settings.tsx:73-75`, relative to invisible "media roots", raw server error). → Define a source, show the configured root inline, offer a picker, humanize errors.
4. **[High]** Adding a source gives no forward momentum (`Settings.tsx:12-17` only clears form + refetches). → Success toast "Indexing started — view in Activity," or auto-navigate.
5. **[Medium]** Rescan vs Rebuild distinguishable only via `title` tooltips (`Settings.tsx:47-57`). → Make Rescan primary, demote Rebuild, add a visible caption.
6. **[Medium]** Review has no on-ramp / no explanation of what a "group" is or how People/Review/Library relate (`Review.tsx:86`, `People.tsx:54`). → Subhead + cross-links + state the payoff once.
7. **[Medium]** Review undiscoverable — no nav badge despite known queue length (`Shell.tsx:16`). → Count badge on Review nav.
8. **[Low–Medium]** Naming (combobox, `Review.tsx:98-100`) vs renaming (bare input, `People.tsx:27-40`) are two paradigms with no merge path. → Unify on the combobox; enable merge.
9. **[Low]** Library's AND/OR control hidden until 2 people selected (`PeopleFilter.tsx:18`); filtering only reachable from People/VideoDetail. → Label the filter region; hint AND/OR earlier.

**Biggest opportunity:** Close the cold-start loop — turn inert empty-state sentences into a guided funnel (welcome at zero state, actionable empty states, self-explanatory Add-Source, forward momentum after adding). All data already exists; no backend work.

---

## 2. Interaction Feedback, System Status & Error Recovery — Tomás Rivera

**What works well**
- Review's undo loop is genuinely good (`Review.tsx:49,54,59`; `Toast.tsx:16-18`).
- `cluster_superseded` conflict handled deliberately with auto-reload (`Review.tsx:38-45`); version passed on every mutation.
- Activity is a strong status surface (live/polling badge, elapsed time, per-row errors, `Activity.tsx:26-58`).
- Graceful SSE→poll degradation (`useActivityStream.ts:48`).
- Add-source has real inline error + disabled-while-pending (`Settings.tsx:81-83`).

**Findings**
1. **[Critical]** Rescan/Rebuild/Delete give zero acknowledgement (`Settings.tsx:18-32,47-62`); return values discarded. → Toast "Rescan started — track in Activity"; transient row pill.
2. **[High]** Settings actions disconnected from the Activity feed (no link/navigate anywhere). → Make `JobsIndicator` a link; toast "View in Activity →".
3. **[High]** `isPending` tracked but never rendered for rescan/rebuild/delete — double-submit & double-destroy risk (`Settings.tsx:18-32,47-62`). → Disable buttons while pending; label "Rescanning…".
4. **[High]** Errors from rescan/rebuild/delete render in the wrong place — the Add form at page bottom (`Settings.tsx:21,26,31`→`:81`). → Per-action toasts or inline row errors.
5. **[Medium]** No global "server not running" handling — only Home degrades; Library/People/Settings silently show "No videos/people/sources" (misleading). → Shared "can't reach server" treatment; add `isError` branches.
6. **[Medium]** A new toast clobbers an undo opportunity; undo on a 6s fuse (`Review.tsx:18,49`; `Toast.tsx:3,7`). → Lengthen window; persist last undo independent of live toast.
7. **[Medium]** Delete (least recoverable) offers no undo while reversible Review actions do (`Settings.tsx:58-62`). → Soft-delete + undo or typed confirmation.
8. **[Medium]** No route-level error boundary — a render error blanks the whole app (`routes.tsx:10-24`). → Add `errorElement` with branded fallback.
9. **[Low]** Player `saveWatch` calls fail silently (`Player.tsx:21,32,36,40`). → Unobtrusive "progress not saving" indicator on repeated failure.

**Biggest opportunity:** Close the loop between Settings actions and the Activity feed — reflect `isPending`, success toast linking to Activity, row-scoped errors, make `JobsIndicator` a link. Mostly wiring; turns the most status-blind screen into a trustworthy one.

---

## 3. Visual / UI Design — Aisha Bello

**Design tokens, as found**
- Colors (`tailwind.config.js:7-11`): `bg #0b0d10`, `surface #15191f`, `accent #7dd3fc` (sky-300, light). Three values total.
- No semantic tokens; red is ad-hoc (`red-400/300/500`), amber once. No gray ramp — mid-tones faked with `opacity-40..100` (46 uses) + `white/5..30`.
- Type: `text-xl` h1, `text-lg`/`text-sm`/`text-xs`; no tokenized scale; no font-family set (system default).
- Radius: `rounded`(4px)×23, `rounded-lg`(8px)×3, `rounded-full`×3.
- Brand: polished violet→cyan favicon vs. plain sky-blue Unicode "◢" wordmark — mismatched.

**What works well**
- Restrained dark base; consistent card affordance with hover-ring; thoughtful empty/no-preview fallbacks; accent restraint in chrome; correct aspect-ratios.

**Findings**
1. **[High]** Accent `sky-300` too light to carry primary actions; forces `text-black`; no hover/active shade (`tailwind.config.js:10`; `Settings.tsx:83`). → Deepen to sky-400/500 or a 2-stop accent token with hover.
2. **[High]** `opacity-*` as neutral ramp — muddy + inconsistent (46 uses). → Replace with `text-secondary`/`text-muted` tokens; reserve opacity for disabled.
3. **[High]** Brand mismatch: gradient favicon vs. bare "◢" glyph (`index.html:5`, `Shell.tsx:11`). → Bring favicon SVG into header; align accent to brand blue.
4. **[High]** No shared Button — 5 hand-rolled treatments for 3 roles (`Settings.tsx:83`, `Review.tsx:101-108`, `Library.tsx:49-50`, `Shell.tsx:5`). → Extract `<Button variant size>`.
5. **[High]** Review primary CTA (naming) not visually primary (`Review.tsx:97-109`). → Make name field the hero; demote secondary actions.
6. **[Medium]** Inconsistent page max-widths, no shared container — content shifts per route (`Settings.tsx:36` 2xl, `Review.tsx:84` 4xl, `Activity.tsx:23` 5xl, Home/Library/People none). → One page container in `Shell.tsx`.
7. **[Medium]** Flat typographic hierarchy — section headings collapse to `text-sm` = body (`Activity.tsx:35/51/67`). → Real scale; consistent section heading.
8. **[Medium]** Unicode glyphs as icons (◢ ● ✓ ✕) — inconsistent metrics. → Adopt a lightweight icon set.
9. **[Medium]** Single semantic color — no success/warning; "live/processing" and links share accent (`Activity.tsx`, `JobsIndicator.tsx:17`). → Add success/warning/danger tokens.
10. **[Low]** Radius inconsistency 4px vs 8px mixed. → Tokenize.
11. **[Low]** Spacing rhythm varies per screen (`space-y-4/6/8`). → Standardize.
12. **[Low]** Home shelves lack scroll affordance; card body cramped (`Home.tsx:24`, `VideoCard.tsx:21`). → Edge fade; `p-3`.

**Top 3 perceived-quality jumps:** (1) neutral text tokens replacing opacity, (2) unify brand + deepen accent + header mark, (3) one Button + one page container.

---

## 4. Accessibility (WCAG 2.2 AA) — Liam O'Connor

**Done right:** PeopleFilter/FaceGrid use real `<button>` + `aria-pressed`; NameCombobox has combobox ARIA scaffolding; Player is native `<video controls>`; several controls labeled; images carry alt; accent contrast is 11.67:1.

**Findings**
1. **[Critical]** NameCombobox keyboard-incomplete — no arrow nav, no `aria-activedescendant`, options pick on `onMouseDown` only, Enter only creates-new (`NameCombobox.tsx:29,33-49`). WCAG 2.1.1, 4.1.2. → Roving activedescendant + Arrow/Enter/Escape + keyboard selection.
2. **[High]** Active nav by color alone, no `aria-current` (`Shell.tsx:4-5,13-18`). WCAG 1.4.1, 4.1.2.
3. **[High]** Low-opacity white text fails contrast: white/30 = 2.71:1, opacity-40 = 3.81:1 (`Library.tsx:50`, `VideoCard.tsx:16`, `People.tsx:24`, `Activity.tsx:75`). WCAG 1.4.3. → Min opacity-60 for normal text.
4. **[High]** Status/async updates not announced — no live regions for jobs/loading/activity (`JobsIndicator.tsx:15-21`, `Activity.tsx:26-31`, loading divs). WCAG 4.1.3, 1.3.1.
5. **[High]** Toast uses `role="status"` for undoable confirmations, auto-dismisses, focus never moves to Undo (`Toast.tsx:6-19`, `Review.tsx:49`). WCAG 4.1.3, 2.4.3, 2.2.1.
6. **[High]** Focus lost after Review actions and inline-rename submit/cancel; no cancel path in rename (`Review.tsx:31-36`, `People.tsx:14-17,28-40`). WCAG 2.4.3.
7. **[Medium]** `window.confirm` for destructive Rebuild/Delete — fragile AT, focus unmanaged (`Settings.tsx:53,59`). WCAG 4.1.2, 2.4.3.
8. **[Medium]** No guaranteed focus indicator — buttons style `hover:` only, no `:focus-visible` (global). WCAG 2.4.7, 2.4.11.
9. **[Medium]** No skip link; nav repeated before main (`Shell.tsx:8-24`). WCAG 2.4.1.
10. **[Medium]** Add-source error not programmatically associated (`Settings.tsx:10,74-81`). WCAG 3.3.1, 1.3.1, 4.1.3.
11. **[Low]** Uninformative alt `face {id}` (`FaceGrid.tsx:15`). WCAG 1.1.1.
12. **[Low]** `animate-pulse` ignores prefers-reduced-motion (`Activity.tsx:40`). WCAG 2.3.3.
- **Note:** Player has no `<track kind="captions">` pathway (1.2.2) — likely acceptable scope for a local library, but flagged.

**The one fix that unblocks the most users:** Make NameCombobox fully keyboard-operable — it's the central repeated task and currently hard-blocks AT/keyboard users from assigning to an existing person.

---

## 5. Power-User Workflows & Naming-at-Scale — Priya Nair

**What works well:** Optimistic-concurrency (`Review.tsx:38-45`); create-or-pick in one control with face counts; filter state in URL (`Library.tsx:14-32`); robust resume (`Player.tsx`); People↔Library one hop.

**Click/keystroke budget (naming one cluster today):** New person all-keyboard ≈ 8 actions but still requires a mouse to focus first; **existing person ≈ 10 actions with two mouse trips** (Enter does nothing for existing → must mouse-click the listbox row). At 200 clusters: ~1,600–2,000 actions and **200 forced mouse round-trips**.

**Findings**
1. **[Critical]** No autofocus / no keyboard loop between clusters — every cluster forces a mouse trip (`Review.tsx:90-100`, `NameCombobox.tsx:23-31`). → Autofocus combobox when `cid` changes.
2. **[Critical]** Enter doesn't select an existing person — keyboard dead-ends on the most common case (`NameCombobox.tsx:29`). → Roving activeIndex + Enter-commits-highlighted.
3. **[High]** No way to SKIP/defer an unsure cluster — forced to resolve `items[0]` to advance (`Review.tsx:97-109`). → Client-side skip-set + backend snooze.
4. **[High]** Backend has merge + bulk-assign — UI exposes NEITHER (`types.ts:170` `/api/clusters/merge`, `types.ts:221` `/api/clusters/bulk-assign`; client wraps only name/nap/eject/undo). → Wrap + surface multi-select merge and bulk assign. Pure frontend.
5. **[High]** Undo is a 6s race, only last action undoable (`Review.tsx:47-66`, `Toast.tsx:3`). → Recent-actions stack + persistent "Undo last" (Cmd/Ctrl-Z).
6. **[High]** Library has no filename search and no sort (`Library.tsx:14-54`; `fetchVideos` only people/match/ids/cursor). → Search box + sort dropdown (needs backend `q`/`sort`).
7. **[Medium]** "Remove wrong faces" is click-each-face — no select-all/range; cluster faces not paginated in UI (`Review.tsx:90-95,25-29`, `FaceGrid.tsx:12`). → Select-all/invert/shift-range + face pagination.
8. **[Medium]** Review shows misleading "groups left" (page length, not true backlog) + no nav badge (`Review.tsx:87`, `Shell.tsx:16`). → Real total + "n of N" + badge.
9. **[Medium]** No "same as previous" / quick-assign for consecutive same-person clusters (`Review.tsx`). → Track last-assigned + one-key "Same as <Name>".
10. **[Medium]** People management has no merge/delete; rename per-card only (`People.tsx:14-17,38-39`; only `renamePerson`). → Merge-people (backend) + multi-select.
11. **[Low]** Naming in Review can't jump to that person's videos though `person_id` is returned (`Review.tsx:49`). → "View N videos" link in success toast.

**Highest-leverage improvement:** Make Review a true keyboard-driven, never-blocked queue — fix Findings 1+2+3 together. Collapses ~10 actions + two mouse trips per cluster to ~5 keystrokes, zero mouse; deeper payoff (merge/bulk-assign) already sits unused in the backend.

---

# Wave 2 — detailed persona reports

## 6. Content & UX Writing — Sofia Marchetti

**What works well**
- Review has genuine voice ("Who is this?", "All caught up", `Review.tsx:86,72`).
- Destructive confirmations are specific and reassuring (`Settings.tsx:59`).
- Undo surfaced as plain copy ("Named.", "Marked not a person.").
- `formatDuration` is friendly and locale-neutral (`format.ts:10`).
- Placeholder examples teach by showing (`home/2024`, `Home videos`).

**Terminology audit highlights:** "source" (used everywhere but undefined) conflicts with "Folder" on the same screen; "group" (UI) vs "cluster" (code) handled well; "Rescan"/"Rebuild" indistinguishable; raw job `type`/`status`/`kind` enums leak in Activity; "live/polling" are transport internals.

**Findings**
1. **[High]** Raw engineering enums shown verbatim in Activity — `{j.type}`, `{j.status}`, `{l.kind}` render `scan_source`/`detect_faces`/`embed_faces`/`recluster` (`Activity.tsx:41,55,57,79`; test asserts literal "detect_faces"). → Label map: "Scanning folder", "Finding faces", "Analyzing faces", "Grouping faces"; keep raw only in the Raw-logs panel.
2. **[High]** "source" and "Folder" name the same thing on one screen (`Settings.tsx:38,71` vs `:73`; `Home.tsx:17`). → Pick one word ("folder"); align button + label.
3. **[High]** "the configured media roots" is engineering speak in the primary input label (`Settings.tsx:73`). → "Folder to add" + helper "A folder inside your media library (e.g. home/2024)"; show the real base path if known.
4. **[High]** Generic "Action failed." and raw server messages tell the user nothing (`Review.tsx:43`; `Settings.tsx:16,21,26,31`→`:81`). → Human, actionable copy; map known error codes; reserve raw strings for logs.
5. **[Medium]** "Rescan" vs "Rebuild" — two near-synonyms, difference only in tooltips; the destructive one looks identical to the safe one (`Settings.tsx:50,56`). → Labels that carry meaning + a destructive visual cue.
6. **[Medium]** Parenthetical plurals "N group(s) left", "Removed N face(s)" (`Review.tsx:87,59`; also `People.tsx:42`). → Real pluralization.
7. **[Medium]** "live"/"polling" expose transport internals (`Activity.tsx:27`). → "Live" / "Reconnecting…" or drop the chip.
8. **[Medium]** Casing inconsistent — `save`/`rename` lowercase (`People.tsx:33,39`) vs Title-case buttons elsewhere. → Sentence case everywhere.
9. **[Medium]** "cluster_superseded" → "This group changed — reloaded." is opaque about *why* (`Review.tsx:39-41`). → "This group was updated in the background, so we refreshed it. Please take another look before naming."
10. **[Low]** Empty-state voice drifts warm ("All caught up") vs terse ("Idle.", "No sources yet.") (`Review.tsx:72`, `Activity.tsx:36`, `Settings.tsx:66`). → One warm register; title+hint pattern everywhere.
11. **[Low]** Three different "missing" placeholders — "no face"/"no preview"/"—" (`People.tsx:24`, `VideoCard.tsx:16`, `Activity.tsx:42,56`). → Standardize ("No photo yet"/"No preview yet"/"Unknown file").
12. **[Low]** "Couldn't load your library" only on Home; other tabs show misleading empties on the same failure (`Home.tsx:11` vs `Library.tsx:40`). → Reuse the error pattern; distinguish "loaded, zero results" from "failed to load".

**Highest-impact wording change:** Route Activity's `type`/`status`/`kind` through a human label map (mirroring `StatusChip`). It's the one screen whose job is to explain what Framewise is doing to private videos, and it currently answers in DB identifiers.

---

## 7. Responsive / Cross-Device — Marcus Lindqvist

**Viewport & breakpoints:** Viewport meta present & correct (`index.html:6`). Stock Tailwind breakpoints; responsive variants used in only **two** places — `People.tsx:57` and `FaceGrid.tsx:8`. Every other screen relies on flex-wrap/overflow/VirtualGrid.

**What works well**
- `VirtualGrid` is genuinely width-responsive via `ResizeObserver` (`VirtualGrid.tsx:12-21`) — `columns={4}` is only the initial fallback, not a cap.
- People + FaceGrid reflow correctly (2/4/6 and 4/6/8).
- Player is fluid (`w-full max-h-[70vh]`, `Player.tsx:45`).
- Toast stays centered & on-screen (`Toast.tsx:13`).

**Findings**
1. **[High]** Nav bar has no wrap/hamburger — collides with JobsIndicator's `ml-auto` on narrow viewports (`Shell.tsx:10-21`, `JobsIndicator.tsx:15`); ≤480px forces page overflow or clips the jobs pill. → `flex-wrap` / `<md` drawer; `sm:ml-auto`.
2. **[High]** Nav links below 44px touch target — `px-2 py-1 text-sm` ≈ 28px tall, packed at `gap-1` (`Shell.tsx:5`). → `py-2`/`min-h-[44px]`, `gap-2`.
3. **[High]** "save"/"rename" (`People.tsx:33,39`) and Activity auto-scroll checkbox (`:69`) are tiny tap targets next to a Link. → Real hit areas; larger checkbox + label.
4. **[High]** Settings source row (label + path + 3 buttons) doesn't reflow; overflows at phone width (`Settings.tsx:41-63`). → `flex-col sm:flex-row`, `truncate min-w-0`, `py-2`.
5. **[Medium]** Toast "✕" is a ~14px glyph; toast can exceed viewport width (`Toast.tsx:13,19`). → `p-2 -m-2` hit area; `max-w-[calc(100vw-2rem)]`.
6. **[Medium]** Touch users lose all affordance — app is hover-driven (`hover:ring`, `group-hover:`, `title=` tooltips). Rescan-vs-Rebuild safety lives only in tooltips (`Settings.tsx:48,54`). → `focus-visible:` parity; visible helper text for destructive disambiguation.
7. **[Medium]** Horizontal shelves discoverable-by-luck — no fade/snap/arrows (`Home.tsx:24`, `VideoDetail.tsx:16`). → `snap-x snap-mandatory`, edge fade / peek.
8. **[Medium]** Library `height:"70vh"` cramps short laptops (nested double-scroll) / wastes tall monitors (`Library.tsx:43`). → `h-[calc(100vh-Xrem)]` or `flex-1 min-h-0`.
9. **[Low]** Capped pages are left-aligned, no `mx-auto` → big empty right gutter on wide screens; each caps at a different width (`Shell.tsx:22`; `Settings/Review/Activity/VideoDetail`). → `mx-auto` + one consistent max-width.
10. **[Low]** PeopleFilter chips + AND/OR toggle sub-44px on touch (`PeopleFilter.tsx:22,30`; `Review.tsx:101-108`). → `py-2`, larger gap.

**Biggest responsive risk:** The nav bar (Finding 1 + 2). It's on every screen and is the least responsive part of the app — a broken, untappable nav makes the whole app feel unusable on tablet/narrow regardless of how well individual screens behave.

---

## 8. Privacy, Trust & Data Stewardship — Dr. Elena Vasquez

**Promise vs. reality:** `idea.md` is emphatic about on-device/"nothing leaves the machine", but **no in-UI string** states it (grep across `frontend/src` found none). Biometric processing (face crops + embeddings + clustering) happens invisibly; "control" is mostly architectural — backend has no person-delete, no watch-history delete, no per-video opt-out. Promised merge/compare tools exist in the API but aren't wired up.

**What builds trust today**
- Delete copy "(your video files are NOT touched)" (`Settings.tsx:59`).
- Rebuild confirm honestly labeled destructive (`Settings.tsx:53`).
- Reversible Review corrections with undo tokens (`Review.tsx:49-66`).
- Genuinely local transport (dev proxy → `127.0.0.1`, same-origin artifacts).

**Findings**
1. **[Critical]** No "forget this person" / person-delete anywhere — no UI and no backend endpoint (`types.ts:272-304` has only GET + rename). Only escape is nuking the whole source. Acute for ex-partners/estranged family. → `DELETE /api/people/{id}` with "forget identity" vs "delete all face data"; surface on PersonCard, confirm-gated.
2. **[High]** The local-first/on-device promise is never stated in-UI (`Shell.tsx` + all screens; promise only in `idea.md`). → Persistent "On-device · nothing leaves your machine" line + reassurance at folder-add.
3. **[High]** No transparency surface for what's derived/stored (crops, embeddings, watch history) — inferable only from `models.ts`. → A "Privacy & data" panel listing artifact classes in plain language + where they live + delete paths.
4. **[Medium]** Watch position tracked silently, no disclosure, no clear-history (`Player.tsx:30-41`; no DELETE on watch). → Disclose + "Clear watch history".
5. **[Medium]** Correction actions don't explain consequences for stored biometric data — does "Remove"/"Not a person" delete crops/embeddings or just unlink? (`Review.tsx:101-108`). → Microcopy clarifying re-organize vs erase; a true "delete these faces" path.
6. **[Medium]** Promised merge/compare tools absent from UI despite existing (`/api/clusters/merge`, `/api/clusters/bulk-assign` unreferenced). → Wire into People/Review.
7. **[Medium]** Face crops served as unauthenticated, content-addressed, cacheable URLs (`format.ts:1-3`, `types.ts:357-373`). Low blast radius on localhost, but risky if ever exposed beyond loopback (the planned remote-streaming feature). → `Cache-Control: private, no-store`; enforce + document loopback-only; gate before any remote access.
8. **[Medium]** Rebuild silently destroys the user's naming labor without warning (`Settings.tsx:52-57`). → "Rebuild also erases all the names and corrections you've made"; consider preserving names across rebuilds.
9. **[Low]** Local-first reassurance inconsistent — on Delete but not Rebuild (`Settings.tsx:53` vs `:59`). → One consistent always-present clause.
10. **[Low]** Activity raw logs surface filenames/paths/identity-adjacent detail with no framing (`Activity.tsx:54-83`). → Label as local diagnostic; avoid embedding person *names*; offer clear-logs.

**Most important trust investment:** Build "forget this person" and make it the centerpiece of a visible data-stewardship story (Findings 1+2+3). For face-recognition on family videos, the defining question is "if I want this person gone, can I?" Today the honest answer is "only by destroying your whole library."

---

## 9. Perceived Performance & Scale — Kenji Tanaka

**Query/caching config (`lib/query.ts:3-7`):** `staleTime: 5_000`, `retry: 1`, `refetchOnWindowFocus: false`; `gcTime` unset (5min default).

**What's done well**
- Library properly virtualized with responsive columns + overscan (`VirtualGrid.tsx:12-27`).
- Watch saves throttled to ~1 POST/5s (`Player.tsx:32`).
- Thumbnails & face crops use `loading="lazy"` (`VideoCard.tsx:14`, `FaceGrid.tsx:15`) — *but People covers do not*.
- Stable, structured query keys; people list fetched once and shared.
- Activity log buffer capped at 500 lines; `refetchOnWindowFocus:false` avoids alt-tab thrash.

**Findings**
1. **[Critical]** Review silently shows only the first 50 faces of any cluster — `fetchClusterFaces(cid)` passes no cursor; backend `PAGE=50` (`Review.tsx:25-29`, `faces.py:14`). Header shows true size, grid shows ≤50, no "load more". Decisions made on a hidden sample (largest clusters first). → Paginate + virtualize, or at minimum "showing 50 of N — load more".
2. **[High]** People loads ALL covers at once, un-virtualized, no lazy loading (`People.tsx:48-60,23`; `/people` unbounded). >150-200 people → ~500 image requests on mount, empty boxes popping in. → Add `loading="lazy"` (one-line win), then virtualize, then paginate.
3. **[High]** FaceGrid never virtualized — large clusters mount hundreds of image buttons (`FaceGrid.tsx:7-22`). Bites once Finding 1 is fixed. → Virtualize via `VirtualGrid`.
4. **[Medium]** Bare "Loading…" text everywhere → jarring pop-in + layout shift (`Home/Library/People/Review/VideoDetail`). Fires often (5s staleTime). → Skeletons shaped like the target layout (People/Home worst).
5. **[Medium]** VideoDetail RelatedStrip fires id-list queries with near-zero cache reuse + ~48 thumbnails on open (`VideoDetail.tsx:8-21,71-72`). → Gate behind IntersectionObserver (below the fold).
6. **[Medium]** Review fires a 2-3 query invalidation storm per naming action, incl. unbounded people list (`Review.tsx:31-36`). → Lazy-invalidate people or `setQueryData` optimistic drop.
7. **[Medium]** Naming has a visible network gap — no optimistic advance; 2 serial round-trips per cluster (`Review.tsx:47-66,22,25-29`). → Optimistic dequeue + prefetch next cluster's faces.
8. **[Low]** Manual "Load more" instead of infinite scroll, and it sits outside the `70vh` scroll container (`Library.tsx:48-53,43`). → IntersectionObserver sentinel.
9. **[Low]** VirtualGrid fixed `height:70vh`, uniform-row assumption (`Library.tsx:43`, `VirtualGrid.tsx:24-27`). → `flex-1 min-h-0`.
10. **[Low]** Every SSE event re-renders the whole Activity page + re-runs autoscroll (`useActivityStream.ts:31-36`, `Activity.tsx:18-20`). → Memoize log panel; coalesce updates (~250ms).
11. **[Low]** 5s staleTime refetches on routine navigation, incl. unbounded people payload (`query.ts:5`). → Raise to ~60s for slow-changing reads; invalidate on mutations.

**Biggest scale risk:** Review is structurally blind above 50 faces — the product's core data-correctness loop makes confident-looking decisions on hidden data. Fixing it exposes the next problem (un-virtualized FaceGrid + People, missing lazy-load), so it needs a coordinated pass to actually behave at "hundreds of people, thousands of videos".

---

## 10. Media & Playback Experience — Nadia Haddad

**Player capability matrix (`Player.tsx`, bare native `<video controls>`):** Resume ✅, throttled save ✅, mark-completed ✅; Fullscreen/Volume/PiP native-only; Playback speed ❌, ±10s skip ❌, app keyboard shortcuts ❌, autoplay-next/"Up next" ❌, scrub-thumbnail preview ❌ (data exists, unwired), codec-error fallback ❌.

**Metadata available but not shown to the viewer:** `fs_created` (capture date — not serialized), `watch_position_s`/`completed` (only used to seek, not on cards), `added_at`, `size` (returned, not rendered), `fps`, `audio_codec`, and **15 preview frames/video** (stored for hover-scrub, no endpoint).

**What works well**
- Resume is robust (seeds `lastSaved`, reads live position at unmount, won't downgrade a completed watch) (`Player.tsx:14-29`).
- Sensible throttled saves; correct HTTP range streaming (`stream.py:28-29`).
- Clean `formatDuration`; backend discovery builders ("Recently added", "On this day", "Unwatched") self-hide when empty and Home renders rows generically — new shelves are cheap.

**Findings**
1. **[Critical]** Codec-unplayable videos fail silently — no `onError`, `v.playable` ignored (`Player.tsx:43-48`, `VideoDetail.tsx:43`). HEVC/MOV common → black box. → Gate on `playable`; explanatory card + poster; add `onError`; (longer term) transcode.
2. **[Critical]** No "Continue watching" row — in-progress videos unfindable (`rows.py:53-66` has `unwatched` but not started-not-finished). → Add `continue_watching` builder, place first. Backend-only.
3. **[High]** Cards show no watch progress or watched state (`VideoCard.tsx:12-24`; serializers omit watch data). → Add progress/`completed` to card model; progress bar overlay + watched badge.
4. **[High]** Nothing happens when a video ends — no autoplay-next/"Up next" (`Player.tsx:38-41`). → "Up next" overlay seeded from `same_folder[0]` with countdown.
5. **[High]** Filename used as title — ugly for home videos (`VideoCard.tsx:22`, `VideoDetail.tsx:45`); `fs_created` sits unused. → Lead with capture date; filename secondary.
6. **[Medium]** Scrubbing preview frames generated but never exposed (`handlers.py:118-119`, `frames.py:37-39`; no endpoint). → `GET /videos/{id}/preview-frames` + hover preview (implies custom scrub bar).
7. **[Medium]** Detail metadata is a technical dump, missing capture date/size (`VideoDetail.tsx:46-49`). → Promote date + human file size; demote codec/container to a "Details" disclosure.
8. **[Medium]** No date/event/length shelves; discovery is recency + person-filter only (`rows.py:53-66`, `Library.tsx` ordered by id). → Date-driven shelves + folder/event browse + date sort.
9. **[Medium]** Native controls only — no shortcuts/speed/skip/volume memory (`Player.tsx:44`). → Custom control overlay (also hosts Findings 4 & 6).
10. **[Medium]** Resume is silent — no "Resume from 12:34 / Start over" (`Player.tsx:24-29`). → Small resume prompt on load.
11. **[Low]** No `poster` — black box during load (`VideoDetail.tsx:43`, `Player.tsx:44`). → `poster={artifactUrl("thumbnails", v.thumb_sha)}`.
12. **[Low]** StatusChip mixes pipeline states with viewer label; "Ready" is noise; no watched state (`StatusChip.tsx:1-7`, `VideoCard.tsx:23`). → Suppress "Ready"; reallocate to watched/progress.

**Highest-impact viewing improvement:** Close the resume loop — "Continue watching" row + on-card progress + a "Resuming from 12:34 / Start over" prompt (Findings 2+3+10). The hard half (capturing/storing position, working resume) is already done and nearly invisible; surfacing it is the best payoff-to-cost ratio in the watch experience.

---

## Appendix — methodology

- **Wave 1 (5 personas):** Onboarding/IA (Maya Chen), Interaction feedback (Tomás Rivera), Visual design (Aisha Bello), Accessibility (Liam O'Connor), Power-user workflows (Priya Nair).
- **Wave 2 (5 personas):** Content/UX writing (Sofia Marchetti), Responsive/cross-device (Marcus Lindqvist), Privacy/trust (Elena Vasquez), Performance/scale (Kenji Tanaka), Media/playback (Nadia Haddad).
- Each persona ran read-only against `frontend/src/` (and, in wave 2, relevant `backend/` for capability checks), citing file:line. No code was modified. Severity is each persona's own rating within their lens.
