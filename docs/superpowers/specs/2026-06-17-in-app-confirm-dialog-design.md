# In-app Confirm Dialog (replace native window.confirm) — Design

**Date:** 2026-06-17
**Status:** Approved (brainstorming) → ready for implementation plan
**Owner:** Framewise (frontend)

## Problem

Source **Delete** and **Rebuild** in `Settings.tsx` gate their mutations behind `window.confirm(...)`. Native dialogs get silently suppressed — the browser's "Prevent this page from creating additional dialogs" option (which appears after a few native dialogs) and some embedded webviews make `window.confirm()` return `false` without showing anything. When that happens the mutation never fires: clicking Delete does nothing and no request reaches the backend (confirmed: the backend `delete_source`/`purge_source` are correct; the DELETE request is simply never sent).

## Goal

Replace the native `window.confirm` for **Delete** and **Rebuild** with an **in-app confirmation dialog** that doesn't depend on browser dialog behavior, so these destructive actions reliably prompt and fire.

## Non-goals

- Backend changes (`delete_source`/`rebuild`/`purge_source` work).
- The **Rescan** button (no confirm — it's incremental/non-destructive; leave as a direct mutate).
- A confirmation framework / other confirms elsewhere — just these two, via a reusable component we can adopt later.
- Visual redesign — match the existing shadcn styling.

## Design

### Component: `src/components/ConfirmDialog.tsx` (new)

A controlled confirmation modal built on the existing shadcn `components/ui/dialog.tsx` (radix Dialog) + `components/ui/button.tsx`.

Props:
```ts
{
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  confirmLabel?: string;      // default "Confirm"
  destructive?: boolean;      // confirm button uses the destructive button variant
  onConfirm: () => void;      // called on confirm, then the dialog closes
}
```
Renders `Dialog`/`DialogContent`/`DialogHeader`/`DialogTitle`/`DialogDescription` with a footer of **Cancel** (closes) and **Confirm** (calls `onConfirm`, closes). One clear responsibility; no data fetching; reusable.

### `Settings.tsx` wiring

Replace the two `window.confirm` call sites with a single `pending` state:
```ts
const [pending, setPending] = useState<{ kind: "delete" | "rebuild"; source: SourceItem } | null>(null);
```
- **Delete** button `onClick` → `setPending({ kind: "delete", source: s })` (no `window.confirm`).
- **Rebuild** button `onClick` → `setPending({ kind: "rebuild", source: s })`.
- Render one `<ConfirmDialog>` driven by `pending`: `open={pending !== null}`, title/description per `pending.kind` (reusing today's confirm wording), `destructive` for delete; `onConfirm` runs `del.mutate(pending.source.id)` or `rebuild.mutate(pending.source.id)` then `setPending(null)`; `onOpenChange(false)` clears `pending` (Cancel/escape/backdrop).
- `del`/`rebuild`/`rescan` mutations and the success/error toasts are unchanged. Rescan stays a direct `rescan.mutate(s.id)`.

## Testing

- Update `Settings.test.tsx`'s existing "delete source calls the API after confirm" and "rebuild after confirm" tests: instead of stubbing `window.confirm`, click the Delete/Rebuild button, then click the dialog's **Confirm** button, and assert the API was called.
- Add: clicking **Cancel** (or closing the dialog) does NOT call the API.
- Add a small `ConfirmDialog` unit test: renders `title`/`description`; Confirm fires `onConfirm`; Cancel fires `onOpenChange(false)` and not `onConfirm`.

## Risks & mitigations

- **Dialog a11y/focus** — the shadcn `Dialog` (radix) already handles focus trap/escape/aria; reusing it avoids reinventing that.
- **Both Delete and Rebuild share one dialog instance** — the `pending.kind` discriminates the title/description/action; only one is ever open at a time.
