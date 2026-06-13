# Framewise UI Revamp — Design Spec

**Date:** 2026-06-13
**Status:** Approved direction, pending spec review

**Goal:** Re-skin the entire Framewise SPA into one cohesive "studio-minimal" design language with a user-toggleable light/dark theme, and add a faces-forward signature (continue-watching hero, library stats, per-card "who's in it" face-dots) that makes the app's face-aware identity its defining visual.

**Architecture:** A theme layer over the existing Tailwind v4 + shadcn token system (no framework change). Two themes as CSS-variable sets; a `ThemeProvider` resolves system preference + persistence; shadcn primitives and all 8 pages are restyled through tokens. Three small backend endpoints feed the signature.

**Tech stack:** React 19, Vite, TanStack Query v5, React Router v7, Tailwind v4 (CSS-config), shadcn/ui, lucide-react. Self-hosted fonts via `@fontsource`. Backend: FastAPI + SQLAlchemy (unchanged stack).

---

## 1. Design language

### 1.1 Direction
Studio-minimal premium (the "easyfast" Framer-template lane): big confident grotesque type, generous whitespace, hairline borders, near-zero-to-small radius, one restrained functional accent, subtle motion, faint film-grain texture. Two named themes:

- **Mono Noir** — dark (default for dark-preference systems)
- **Daylight** — light (default for light-preference systems)

The two themes share one design language; only the palette flips.

### 1.2 Color tokens (exact)

Defined as CSS custom properties on `:root[data-theme="dark"|"light"]`, then mapped onto the existing shadcn variables in `index.css`.

**Mono Noir (dark):**
```
--bg:#09090a  --surface:#141619  --surface2:#1b1d21
--fg:#f2f2f3  --dim:#9598a0
--hair:rgba(255,255,255,.10)  --hair2:rgba(255,255,255,.17)
--acc:#7dd3fc  --accfg:#06222e
--tile:#191b1f  --tile2:#23252a  --knob:#f2f2f3  --grain:.05
```

**Daylight (light):**
```
--bg:#f4f3ef  --surface:#fffdf9  --surface2:#eceae4
--fg:#141310  --dim:#6c695f
--hair:rgba(0,0,0,.11)  --hair2:rgba(0,0,0,.19)
--acc:#0e7490  --accfg:#ffffff
--tile:#e6e4dc  --tile2:#d9d6cd  --knob:#141310  --grain:.04
```

**Accent rule:** cyan is the *only* functional color, reserved for: active nav, selected/active states, the library "faces found" stat, progress/resume bars, the play affordance, the review badge, focus rings. It deepens from `#7dd3fc` (dark) to `#0e7490` (light) for contrast on near-white. Destructive stays red (`--destructive`), used only for destructive confirmations. No decorative color.

**shadcn token mapping (in `index.css`):** `--background←--bg`, `--card←--surface`, `--popover←--surface`, `--secondary/--muted/--accent←--surface2`, `--foreground/--card-foreground←--fg`, `--muted-foreground←--dim`, `--border/--input←--hair`, `--primary←--acc`, `--primary-foreground←--accfg`, `--ring←--acc`. The single legacy `--color-brand` becomes `--acc`.

### 1.3 Typography

**Two families only — no monospace.**
- **Display/headings:** Schibsted Grotesk (`--font-display`)
- **Everything else** (body, UI, labels, metadata): Hanken Grotesk (`--font-sans`)

Self-hosted (see §6). Numbers use `font-variant-numeric: tabular-nums` so metadata aligns without a mono font.

**Type scale (hard 13px floor):**

| Role | Family / treatment | Size |
|------|--------------------|------|
| Label / eyebrow | Hanken, **uppercase, weight 600, letter-spacing 1.2px**, color `--dim` | 13px |
| Metadata (counts, durations, sizes) | Hanken, weight 500, tabular-nums, `--dim` | 13px |
| Caption / nav / chips / search | Hanken | 14–15px |
| Body base | Hanken | 15–16px |
| Card title | Hanken, weight 500 | 16px |
| Section heading (h2) | Schibsted, weight 700, tracking −0.5px | 22–26px |
| Page title (h1) | Schibsted, weight 800, tracking −1px | 36–44px |
| Home hero title | Schibsted, weight 900, tracking −3px, line-height .92 | `clamp(46px, 6vw, 76px)` |

Nothing renders below 13px. The label treatment is the approved "Grotesk caps" style (option A from review).

### 1.4 Shape, spacing, motion, texture
- **Radius:** cards/inputs 10px, pills/badges 999px, thumbnails 9–10px. (Down from the old generic 0.5rem-everywhere.)
- **Borders:** 1px hairline using `--hair`; hover/emphasis `--hair2`.
- **Spacing:** generous page gutters (≈40px desktop), a centered `max-width: 1240px` content container.
- **Motion:** (a) staggered `rise` (opacity + 12–14px translateY) on grid items on load via `animation-delay`; (b) smooth theme cross-fade (`background-color`/`color` 0.28s); (c) hover lift on cards (`translateY(-4px)`, border brighten). All motion gated behind `@media (prefers-reduced-motion: reduce)`.
- **Texture:** a fixed full-viewport **film-grain** overlay (inline SVG `feTurbulence`, opacity `--grain`) + a faint **accent radial glow** top-right. Both `pointer-events:none`, beneath content (z-index 0–1; content z-index 2).

### 1.5 Brandmark
Replace the `◢` ASCII placeholder with a small inline-SVG **focus-frame** mark (four corner brackets + center dot) in the accent color — references "frames," scales cleanly, recolors per theme. Wordmark: mark + "Framewise" in Schibsted Grotesk 800.

---

## 2. Theme system

- **`ThemeProvider`** (`src/theme/ThemeProvider.tsx`) + **`useTheme`** hook: holds `theme: "dark"|"light"`, exposes `toggle()` and `setTheme()`. On mount, reads `localStorage["fw-theme"]`; if absent, falls back to `matchMedia("(prefers-color-scheme: dark)")`. Writes `data-theme` on `document.documentElement` and persists on change.
- **No flash of wrong theme:** a tiny inline script in `index.html` sets `data-theme` on `<html>` **before** React mounts (reads the same localStorage key + system query). Also set `<html lang="en">`, fix `<title>` from "frontend" → "Framewise", and remove the hardcoded `class="dark"` / `color-scheme:dark`.
- **`ThemeToggle`** (`src/components/ThemeToggle.tsx`): the sun/moon pill switch from the mock (knob slides, icons cross-fade), `aria-label="Toggle light or dark theme"`, keyboard-operable (it's a `<button>`). Lives at the right of the top nav.
- `color-scheme` is set per theme so native form controls/scrollbars match.

---

## 3. Faces-forward signature

The signature is the app's differentiator. Backend data reality (verified) and the three focused additions:

### 3.1 Continue-watching hero card (`ContinueCard`)
- **Data exists:** `WatchHistory(video_id unique, position_s, completed, watched_at)` (`db/models.py:160`); `GET /api/videos?sort=recent_watch` already joins/orders by `watched_at`.
- **Add:** `GET /api/library/continue?limit=1` → most-recent `WatchHistory.completed = false` joined to a ready, non-deleted Video, returning the video card fields + `position_s` + `duration` (resume %). New router `library.py`.
- **UI:** wide 16:10 featured card in the **Home hero only** (Library stays focused on the full grid) — still + play affordance (accent), title, the people detected in that clip (overlapping avatars + "Ana, Ravi, Mara +N in frame"), and a cyan resume bar at `position_s/duration`. If no in-progress video, fall back to the newest video or hide.

### 3.2 Per-card "who's in it" face-dots (`FaceDots`)
- **Data partially exists:** the per-video people query already runs in `GET /api/videos/{id}` detail (Face→Person, `Face.ignored=false`, confirmed via `confirmed_person_ids_subq()`, `identity.py:17`). The **list** endpoint (`GET /api/videos`) does **not** include people.
- **Add:** an optional `?include_people=true` on `GET /api/videos`; when set, each card item gains `people: [{id, name, hero_sha}]` — top ~3 confirmed, non-ignored people in that video by face count. Modify `_card()`/`list_videos` in `routers/videos.py`.
- **UI:** small overlapping circular face-dots (hero/cover crop) bottom-left on each video thumbnail; "+N" when more. Avatars use the existing artifact route for `hero_sha`/cover crop.

### 3.3 Library stat row (`LibraryStats`)
- **Missing:** no aggregate endpoint.
- **Add:** `GET /api/library/stats` → `{ videos, faces, people }` in `library.py`:
  - `videos = COUNT(Video where deleted=false AND status="ready")`
  - `faces = COUNT(Face where ignored=false)`
  - `people = COUNT(DISTINCT Face.person_id where person_id IS NOT NULL AND ignored=false AND locked=true)`
- **UI:** three big Schibsted numbers with Hanken caps labels; "faces found" rendered in the accent. Sits in the Home hero left column.

All three new responses use the standard `ok(...)` envelope. `library.py` imports only ORM/SQLAlchemy (no ML) so the API still boots ml-free for docker-smoke/egress.

---

## 4. Shell & navigation
Refined top nav (sticky, blurred, hairline bottom border): **brandmark + wordmark** · minimal nav links with the cyan active-underline · right cluster = **Review badge** (cyan, count) · **Scan** pill · **ThemeToggle**. Content full-width within the 1240px container. The current `Shell.tsx` top-nav structure is kept; only restyled + toggle/brandmark added.

---

## 5. Per-page application (all 8)

Each page keeps its current behavior and data; it gets the new language plus the signature pieces where relevant.

1. **Home** — the hero: left = eyebrow + big hero title + `LibraryStats`; right = `ContinueCard`. Below: "All videos" section heading + the poster grid (with `FaceDots`) + People strip. Existing Home search folds into the hero/toolbar.
2. **Library** — section heading + count, refined search/filter/sort chips, the poster-card grid with `FaceDots` + duration chips + hover lift, the People strip. (Reskin existing `Library.tsx`, `VideoCard.tsx`, `SearchBar`, `FilterMenu`, `SortMenu`, `SizeFilter`, `TypeFilter`, `PeopleStrip`, `PeopleFilter`, `VideoResults`, `VirtualGrid`.)
3. **People** — spacious circular-avatar grid, big heading + person counts, reskinned `ClusteringQualityCard`. (`People.tsx`, `FaceGrid`, `ImageSizeSlider`.)
4. **Review** — hero-face landing + combobox + group grid + toolbar in the minimal style. (`Review.tsx`, `HeroCard`, `HeroFilmstrip`, `ReviewGroupGrid`, `ReviewNav`, `ReviewToolbar`, `NameCombobox`.)
5. **VideoDetail** — player + metadata in the type system; people-in-video as avatars; face grid. (`VideoDetail.tsx`, `Player`.)
6. **Activity** — hairline event rows, caps labels, tabular timestamps, reskinned `StatusChip`. (`Activity.tsx`.)
7. **Processing** — progress cards reskinned to the card language, cyan steppers/bars, spacious grid. (`Processing.tsx`, `VideoProgressCard`, `SourceProgressCard`.)
8. **Settings** — `HardwareStatus` panel, the **theme toggle** also surfaced here, model selection as clean form sections. (`Settings.tsx`.)

Shared bits: `JobsIndicator`, `EmptyState`, `Toast`/`sonner`, `StatusChip` reskinned once, used everywhere.

---

## 6. Fonts (self-hosted, local-first)
Framewise is local-first and must work offline, so fonts are **bundled, not CDN-loaded**:
- Add deps `@fontsource-variable/schibsted-grotesk`, `@fontsource-variable/hanken-grotesk`; `import` them in `main.tsx`. Remove any Google-Fonts/JetBrains-Mono usage. Vite bundles the woff2 into the build; no runtime network dependency.

---

## 7. shadcn primitive reskin
Restyle `src/components/ui/*` (button, badge, card, input, dialog, dropdown-menu, select, popover, command, tooltip, separator, skeleton, slider, sonner) primarily through the new tokens, with small class tweaks for the sharper, type-forward feel (tighter radius, hairline borders, accent focus rings, Hanken/ Schibsted fonts). No API changes to the primitives — consumers untouched.

---

## 8. Units / file structure

**New (frontend):**
- `src/theme/ThemeProvider.tsx`, `src/theme/useTheme.ts`
- `src/components/ThemeToggle.tsx`, `src/components/Brandmark.tsx`
- `src/components/ContinueCard.tsx`, `src/components/LibraryStats.tsx`, `src/components/FaceDots.tsx`
- `src/hooks/queries/library.ts` (`useLibraryStats`, `useContinueWatching`)

**Modified (frontend):**
- `src/index.css` (the design-system source of truth: tokens × 2 themes, type scale, fonts, radius/spacing, motion utils, grain/glow), `index.html` (no-FOUC script, title, lang), `src/main.tsx` (font imports, wrap app in `ThemeProvider`), `src/app/Shell.tsx`, all 8 `src/app/*.tsx`, the listed components, `src/components/ui/*`, `src/lib/client.ts` (+ `fetchLibraryStats`, `fetchContinue`; `include_people` param on the videos query).

**New (backend):**
- `backend/framewise/api/routers/library.py` — `GET /api/library/stats`, `GET /api/library/continue`; registered in the API app.

**Modified (backend):**
- `backend/framewise/api/routers/videos.py` — `?include_people=true` on the list endpoint + `_card()` people enrichment.

`index.css` is the single source of truth for the visual system; keep it focused (tokens + scale + a few utilities), not a dumping ground.

---

## 9. Testing & gates
- **Backend:** unit tests for `/api/library/stats` (counts respect deleted/ignored/locked filters), `/api/library/continue` (only incomplete, most-recent), and `?include_people` (top-N confirmed, excludes ignored/provisional). Verify the API still boots ml-free.
- **Frontend:** new tests for `ThemeProvider` (system fallback, localStorage persistence, toggle flips `data-theme`), `ThemeToggle`, `FaceDots`, `LibraryStats`, `ContinueCard`. Update existing page/component tests for new markup. Mock fonts/`matchMedia` in jsdom.
- **Gate:** `make phase0` (test-backend, test-frontend, test-e2e, docker-smoke, egress) stays green. No-FOUC script and exact pixels are verified manually.

---

## 10. Non-goals
- No ML/clustering/worker changes; no new models or migrations.
- No routing/IA changes (same 8 pages, same top-nav); no behavior changes to existing flows beyond the three additive signature endpoints.
- No framework swaps (stays Tailwind v4 + shadcn + TanStack Query).
- Not a redesign of *what* each page does — a re-skin + the faces-forward signature.

## 11. Risks
- **Test churn:** restyling touches markup broadly; many component tests assert text/roles (not pixels) so most survive, but expect to update selectors/snapshots. Budget for it.
- **`include_people` cost:** per-card people enrichment adds a query per page of videos; implement as a single grouped query over the page's video ids (not N+1), and keep it opt-in via the flag.
- **Light-mode cyan contrast:** verify `#0e7490` meets contrast on `--surface`/`--tile` for small text/active states; adjust shade if needed.
- **Grain performance:** a single fixed SVG overlay is cheap; keep opacity low and avoid re-paint on theme toggle (static layer).

---

## 12. Implementation phasing (for the plan)
1. **Foundation** — fonts, `index.css` tokens (both themes) + type scale + motion/texture utilities, `ThemeProvider`/`useTheme`/no-FOUC script, `ThemeToggle`, `Brandmark`, refined `Shell`, shadcn primitive reskin.
2. **Signature backend** — `library.py` (stats + continue), `videos.py` `include_people`, tests.
3. **Apply across pages** — Home (hero + stats + continue + grid), Library (+ face-dots + toolbar), then People, Review, VideoDetail, Activity, Processing, Settings; update tests as each lands.
