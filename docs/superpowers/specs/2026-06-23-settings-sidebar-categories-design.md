# Settings page — fixed category sidebar

**Date:** 2026-06-23
**Branch:** `feat/external-sources` (current)
**Status:** Design approved, awaiting spec review

## Problem

The settings page (`frontend/src/app/Settings.tsx`) is a single vertical scroll of five
stacked card sections. As settings grow this becomes hard to scan and navigate. We want a
fixed left sidebar that groups settings into categories, with each category as its own page.

## Goals

- A fixed (sticky) left sidebar listing settings categories.
- Clicking a category navigates to a deep-linkable sub-route showing only that category's
  content.
- Existing settings grouped into four categories.
- No change to any control's behavior, logic, query hooks, dialogs, or toasts — this is a
  structural reorganization only.

## Non-goals

- No restyling of the individual controls/panels themselves.
- No new settings, no backend changes.
- No collapsing/persisted sidebar state beyond active-route highlighting.

## Decisions (resolved during brainstorming)

1. **Navigation behavior:** sub-routes per category (each category = its own URL via React
   Router nested routes). Chosen over in-page tabs and scroll-spy for deep-linking and
   scalability.
2. **Grouping:** four categories.

   | Category    | Sidebar route          | Contents (from current `Settings.tsx`)                          |
   | ----------- | ---------------------- | --------------------------------------------------------------- |
   | Appearance  | `/settings/appearance` | Theme panel (`ThemeToggle`)                                     |
   | Sources     | `/settings/sources`    | "Video libraries" list panel + "Add a source" form panel       |
   | Processing  | `/settings/processing` | ML Processing (`MlProcessingPanel`, self-contained card)        |
   | System      | `/settings/system`     | Hardware panel (`HardwareStatus`)                               |

## Architecture

Two-column layout via a parent layout route that renders the sidebar plus `<Outlet />`.
Each category is a small focused component rendering the existing panels/sub-components.

### New file structure: `frontend/src/app/settings/`

- **`SettingsLayout.tsx`** — two-column shell.
  - Left: sticky sidebar (~200px fixed width). Header eyebrow "Configuration" + title
    "Settings" (relocated from the current page header at `Settings.tsx:82-87`). Below it,
    one `NavLink` per category with a `lucide-react` icon + label. Active state reuses the
    app's accent treatment (mirrors `Shell.tsx`'s `link` helper, adapted to vertical).
  - Right: `<Outlet />`, content constrained to `max-w-2xl` (same as today).
  - Sidebar is `sticky` and offset below the Shell's sticky header so it stays in view as
    content scrolls.
- **`Panel.tsx`** — extract the `Panel` wrapper currently local to `Settings.tsx:18-38`
  verbatim (same classes/markup) so category pages share it.
- **`AppearanceSettings.tsx`** — Theme `Panel` (lines 90-100).
- **`SourcesSettings.tsx`** — both Sources panels: "Video libraries" list (lines 103-160)
  and "Add a source" form (lines 163-201), plus the `ConfirmDialog` and all source query
  hooks/state (`useSources`, `useAddSource`, `useRescanSource`, `useRebuildSource`,
  `useDeleteSource`, the `pending`/`subPath`/`label`/`err` state). This is the only page
  carrying real state — moved wholesale from `Settings.tsx`.
- **`ProcessingSettings.tsx`** — renders `<MlProcessingPanel />` (self-contained card; it
  is NOT wrapped in `Panel`, matching current `Settings.tsx:204`).
- **`SystemSettings.tsx`** — Hardware `Panel` wrapping `<HardwareStatus />` (lines 207-209).
- Delete `frontend/src/app/Settings.tsx`.

### Routing change (`frontend/src/app/routes.tsx`)

Replace `{ path: "settings", element: <Settings /> }` (line 23) with:

```tsx
{
  path: "settings",
  element: <SettingsLayout />,
  children: [
    { index: true, element: <Navigate to="appearance" replace /> },
    { path: "appearance", element: <AppearanceSettings /> },
    { path: "sources", element: <SourcesSettings /> },
    { path: "processing", element: <ProcessingSettings /> },
    { path: "system", element: <SystemSettings /> },
  ],
},
```

`/settings` redirects to `/settings/appearance` so a sidebar item is always active.
`Navigate` imported from `react-router-dom`. The Shell's top-nav `NavLink to="/settings"`
keeps working (matches the prefix; it already lacks `end`).

## Sidebar component detail

- Width ~200px on `md+`; content column fills the rest within the Shell's existing
  `max-w-[1240px]` main.
- `NavLink` per category; icons (suggested): Appearance → `Palette`, Sources → `FolderOpen`,
  Processing → `Cpu`, System → `Activity`. Active = accent text/indicator; inactive =
  muted with hover, consistent with `Shell.tsx`.
- **Responsive:** below `md`, the sidebar collapses to a horizontal, scrollable nav row
  above the content (degrades cleanly instead of squeezing two columns).

## Data flow & behavior preservation

No logic changes. Each control, query hook, mutation, `ConfirmDialog`, and `toast` behaves
exactly as today; the code simply lives in the category component instead of one big page.
All source-related state stays colocated in `SourcesSettings.tsx`.

## Testing

- Update existing Settings tests for the split (the single page no longer renders all
  sections at once; tests should navigate to the relevant sub-route).
- Add `SettingsLayout` test: the four category `NavLink`s render with correct `to` targets.
- Add routing tests: `/settings` redirects to `/settings/appearance`; each sub-route
  renders its category's content (and only that content).
- Keep/relocate existing per-section assertions (theme toggle, add-source form, sources
  list actions, hardware) under their new routes.

## Risks / edge cases

- Active-link highlighting for the index redirect — covered by redirecting to an explicit
  `appearance` path rather than rendering content at the index.
- Any test or code that imports `Settings` from `./Settings` must be updated to the new
  structure (grep before deleting the old file).
