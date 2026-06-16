# In-app Confirm Dialog Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Replace the native `window.confirm` for source **Delete** and **Rebuild** in `Settings.tsx` with a reusable in-app confirmation dialog, so these actions reliably prompt and fire (native dialogs get silently suppressed by browsers/webviews).

**Architecture:** A controlled `ConfirmDialog` component built on the existing shadcn `Dialog` + `Button`. `Settings` drives it with a small `pending` state (`{kind, id, label} | null`); the Delete/Rebuild buttons set `pending`, the dialog confirms run the existing mutations. No native dialogs.

**Tech Stack:** React 18, TypeScript, shadcn/radix Dialog, vitest + React Testing Library + MSW.

**Spec:** `docs/superpowers/specs/2026-06-17-in-app-confirm-dialog-design.md`.

---

## Conventions

- Frontend lives in `frontend/`. Run a test file: `cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml/frontend && npx vitest run <path>`. Build the SPA: `npm run build` (output to `dist/`, served by the backend).
- Commits PLAIN — no co-author / AI-attribution footer.
- shadcn Dialog exports (from `@/components/ui/dialog`): `Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter`. Button variants (from `@/components/ui/button`): `default`, `destructive`, `outline`.
- **Name collision to avoid:** the source-list buttons are labeled "Delete"/"Rebuild". The dialog's confirm button must use DISTINCT labels ("Delete source"/"Rebuild source") so tests (and users) can tell them apart.

---

## File Structure

- `frontend/src/components/ConfirmDialog.tsx` (new) — reusable confirm modal.
- `frontend/src/components/__tests__/ConfirmDialog.test.tsx` (new) — unit test.
- `frontend/src/app/Settings.tsx` (modify) — replace the two `window.confirm` calls with `pending` state + `ConfirmDialog`.
- `frontend/src/app/__tests__/Settings.test.tsx` (modify) — update the delete/rebuild/cancel tests to drive the in-app dialog.

---

## Task 1: `ConfirmDialog` component

**Files:**
- Create: `frontend/src/components/ConfirmDialog.tsx`
- Test: `frontend/src/components/__tests__/ConfirmDialog.test.tsx`

- [ ] **Step 1: Write the failing test**

Create `frontend/src/components/__tests__/ConfirmDialog.test.tsx`:
```tsx
import { render, screen, fireEvent } from "@testing-library/react";
import { vi } from "vitest";
import { ConfirmDialog } from "../ConfirmDialog";

test("renders title + description and Confirm fires onConfirm then closes", () => {
  const onConfirm = vi.fn();
  const onOpenChange = vi.fn();
  render(<ConfirmDialog open onOpenChange={onOpenChange} title="Delete X?"
    description="This removes data." confirmLabel="Delete source" destructive onConfirm={onConfirm} />);
  expect(screen.getByText("Delete X?")).toBeInTheDocument();
  expect(screen.getByText("This removes data.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Delete source" }));
  expect(onConfirm).toHaveBeenCalledTimes(1);
  expect(onOpenChange).toHaveBeenCalledWith(false);
});

test("Cancel closes without confirming", () => {
  const onConfirm = vi.fn();
  const onOpenChange = vi.fn();
  render(<ConfirmDialog open onOpenChange={onOpenChange} title="t" description="d" onConfirm={onConfirm} />);
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(onConfirm).not.toHaveBeenCalled();
  expect(onOpenChange).toHaveBeenCalledWith(false);
});
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd frontend && npx vitest run src/components/__tests__/ConfirmDialog.test.tsx`
Expected: FAIL — `Failed to resolve import "../ConfirmDialog"`.

- [ ] **Step 3: Create the component**

Create `frontend/src/components/ConfirmDialog.tsx`:
```tsx
import { Button } from "@/components/ui/button";
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";

export function ConfirmDialog({
  open, onOpenChange, title, description, confirmLabel = "Confirm", destructive = false, onConfirm,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: string;
  confirmLabel?: string;
  destructive?: boolean;
  onConfirm: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>{description}</DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="button" variant={destructive ? "destructive" : "default"}
            onClick={() => { onConfirm(); onOpenChange(false); }}>
            {confirmLabel}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd frontend && npx vitest run src/components/__tests__/ConfirmDialog.test.tsx`
Expected: PASS (2 tests). If the dialog content doesn't render under jsdom, check `frontend` for an existing vitest setup file that polyfills radix needs (`Element.prototype.hasPointerCapture`, `scrollIntoView`, `ResizeObserver`, `matchMedia`) — the existing `Dialog` user (`VideoPeopleStrip`) and its tests already run, so the setup should suffice; reuse the same setup, don't add new polyfills unless a test proves one is missing.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/ConfirmDialog.tsx frontend/src/components/__tests__/ConfirmDialog.test.tsx
git commit -m "feat(web): reusable ConfirmDialog (in-app confirmation modal)"
```

---

## Task 2: Wire Settings Delete + Rebuild to `ConfirmDialog`

**Files:**
- Modify: `frontend/src/app/Settings.tsx`
- Test: `frontend/src/app/__tests__/Settings.test.tsx`

- [ ] **Step 1: Update the Settings tests to drive the in-app dialog**

In `frontend/src/app/__tests__/Settings.test.tsx`, replace the three confirm-related tests (`delete source calls the API after confirm`, `rebuild source calls the API after confirm`, `delete is a no-op when not confirmed`) with:
```tsx
test("delete source calls the API after in-app confirm", async () => {
  let deleted = false;
  server.use(http.delete("/api/sources/1", () => { deleted = true;
    return HttpResponse.json({ ok: true, data: { deleted: true } }); }));
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));        // list button -> opens dialog
  fireEvent.click(await screen.findByRole("button", { name: "Delete source" })); // dialog confirm
  await waitFor(() => expect(deleted).toBe(true));
});

test("rebuild source calls the API after in-app confirm", async () => {
  let rebuilt = false;
  server.use(http.post("/api/sources/1/rebuild", () => { rebuilt = true;
    return HttpResponse.json({ ok: true, data: { rebuilt: true } }); }));
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Rebuild" }));         // list button
  fireEvent.click(await screen.findByRole("button", { name: "Rebuild source" }));  // dialog confirm
  await waitFor(() => expect(rebuilt).toBe(true));
});

test("delete is a no-op when the dialog is cancelled", async () => {
  let deleted = false;
  server.use(http.delete("/api/sources/1", () => { deleted = true;
    return HttpResponse.json({ ok: true, data: { deleted: true } }); }));
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
  await new Promise((r) => setTimeout(r, 30));
  expect(deleted).toBe(false);
});
```
(Leave the other tests — list/add, rescan-no-confirm, theme toggle — unchanged. Remove any now-unused `vi` import only if nothing else uses it.)

- [ ] **Step 2: Run to verify the delete/rebuild tests now fail**

Run: `cd frontend && npx vitest run src/app/__tests__/Settings.test.tsx`
Expected: FAIL — there is no "Delete source"/"Rebuild source" dialog button yet (the old code uses `window.confirm`).

- [ ] **Step 3: Wire Settings to ConfirmDialog**

In `frontend/src/app/Settings.tsx`:

(a) Add the import (with the other `../components/...` imports):
```tsx
import { ConfirmDialog } from "../components/ConfirmDialog";
```

(b) Add `pending` state inside `Settings`, after the `del` mutation block (after line ~44):
```tsx
  const [pending, setPending] = useState<{ kind: "delete" | "rebuild"; id: number; label: string } | null>(null);
```

(c) Replace the Rebuild button `onClick` (the `window.confirm` one) with:
```tsx
                  onClick={() => setPending({ kind: "rebuild", id: s.id, label: s.label })}
```

(d) Replace the Delete button `onClick` (the `window.confirm` one) with:
```tsx
                  onClick={() => setPending({ kind: "delete", id: s.id, label: s.label })}
```

(e) Render the dialog once — add it just before the final closing `</div>` of the component (after the Hardware `</Panel>`):
```tsx
      <ConfirmDialog
        open={pending !== null}
        onOpenChange={(o) => { if (!o) setPending(null); }}
        destructive={pending?.kind === "delete"}
        title={pending?.kind === "delete" ? `Delete "${pending.label}"?` : `Rebuild "${pending?.label ?? ""}"?`}
        description={pending?.kind === "delete"
          ? "This removes all indexed data for the source. Your video files are NOT touched."
          : "This purges all of the source's indexed data and re-processes every file from scratch."}
        confirmLabel={pending?.kind === "delete" ? "Delete source" : "Rebuild source"}
        onConfirm={() => {
          if (pending?.kind === "delete") del.mutate(pending.id);
          else if (pending?.kind === "rebuild") rebuild.mutate(pending.id);
        }}
      />
```
Leave the `rescan` button as a direct `rescan.mutate(s.id)` (no confirm). Leave the mutations + toasts unchanged.

- [ ] **Step 4: Run the Settings tests**

Run: `cd frontend && npx vitest run src/app/__tests__/Settings.test.tsx`
Expected: PASS (all tests, including the rewritten delete/rebuild/cancel).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/app/Settings.tsx frontend/src/app/__tests__/Settings.test.tsx
git commit -m "fix(web): use in-app ConfirmDialog for source Delete/Rebuild (drop window.confirm)"
```

---

## Task 3: Full frontend test run + build the SPA

**Files:** none (verify + build)

- [ ] **Step 1: Run the whole frontend test suite**

Run: `cd frontend && npx vitest run`
Expected: all green (the two changed test files + the rest unaffected).

- [ ] **Step 2: Build the SPA**

Run: `cd frontend && npm run build`
Expected: build succeeds; `dist/` regenerated. (The backend serves `dist/`; the user hard-reloads to pick up the new bundle — no backend restart needed.)

- [ ] **Step 3: Commit (only if build produced tracked changes)** — `dist/` is gitignored, so normally nothing to commit here; skip if `git status` is clean.

---

## Notes for the implementer

- Distinct confirm labels ("Delete source"/"Rebuild source") are deliberate — they avoid colliding with the list's "Delete"/"Rebuild" buttons in `getByRole` queries and read clearly to users.
- One `ConfirmDialog` instance is shared; `pending.kind` selects the title/description/label/action. Only one is ever open.
- Do NOT touch the backend, the API client, the Rescan button, or the source-list rendering.
- When `pending` is `null` the dialog is closed (`open={false}`); the title/description still evaluate (`pending?.label ?? ""`) but aren't shown.
