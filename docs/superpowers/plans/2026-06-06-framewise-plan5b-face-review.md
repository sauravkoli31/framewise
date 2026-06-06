# Framewise — Plan 5b: Face Review UI

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the centerpiece interaction — the Face Review screen. Work the queue of unreviewed face clusters one at a time: see the cluster's face crops, **name** it (existing person via type-ahead, or create a new one), mark **Not a person**, or **split** it by selecting stray faces to eject. Every action is **undoable** (server token → toast) and resilient to a re-cluster landing under the user (**`409 cluster_superseded` → reload the queue**).

**Architecture:** A `/review` route driven by TanStack Query: `fetchReviewQueue()` gives the queue (largest cluster first); the head cluster's crops come from `fetchClusterFaces(cid)`. Mutations call the Plan-2c action endpoints with the cluster's `version` (optimistic-concurrency token). Identity is person-centric, so "this is also <existing person>" is just **naming with that person's id** — no separate merge UI needed for the MVP. Actions return an `undo_token`; a lightweight inline toast offers **Undo** (`POST /actions/undo`). A typed `ApiError` lets the screen special-case `409`. The naming type-ahead is a lightweight accessible Combobox — **no shadcn/ui**.

**Tech Stack:** React 19, react-router-dom 7, TanStack Query 5, Tailwind v3, MSW 2, Vitest 4 (no new deps).

**Prerequisites:** Plans 0–5a merged. `cd frontend`. Baseline green: `npx vitest run && npm run build`. Backend endpoints consumed (all exist): `GET /clusters/review`, `GET /clusters/{cid}/faces`, `POST /clusters/{cid}/name`, `POST /clusters/{cid}/not-a-person`, `POST /clusters/{cid}/eject`, `POST /actions/undo`, `GET /people` (+ `/api/artifacts/crops/{sha}`).

---

## Backend action contracts (frozen, from Plan 2c)

- **`POST /api/clusters/{cid}/name`** body `{version:number, person_id?:number, name?:string}` → `{undo_token:string, person_id:number, cluster_version:number}`. (Pass `person_id` for an existing person, or `name` to create one.)
- **`POST /api/clusters/{cid}/not-a-person`** body `{version:number}` → `{undo_token:string}`.
- **`POST /api/clusters/{cid}/eject`** body `{version:number, face_ids:number[]}` → `{undo_token:string, ejected:number}`.
- **`POST /api/actions/undo`** body `{undo_token:string}` → `{undone:string}`.
- Errors (envelope `{ok:false,error:{code,message}}`): **409** `code:"cluster_superseded"`, **404** `code:"not_found"`, **400** `code:"review_error"`.

---

## File Structure

```
frontend/src/lib/api/client.ts             # MODIFY: ApiError + review action fetchers + qk reuse
frontend/src/mocks/handlers.ts             # MODIFY: name/not-a-person/eject/undo handlers
frontend/src/components/NameCombobox.tsx   # CREATE (accessible type-ahead)
frontend/src/components/FaceGrid.tsx       # CREATE (selectable crops)
frontend/src/components/Toast.tsx          # CREATE (message + optional Undo)
frontend/src/app/Review.tsx                # CREATE (the screen)
frontend/src/app/router.tsx                # MODIFY: /review route
frontend/src/app/Shell.tsx                 # MODIFY: Review nav link
```
Each component/screen gets a sibling `__tests__/<name>.test.tsx`.

---

## Task 1: `ApiError` + review-action fetchers

**Files:** Modify `frontend/src/lib/api/client.ts`, `frontend/src/mocks/handlers.ts`; Create `frontend/src/lib/api/__tests__/review_actions.test.ts`

- [ ] **Step 1: Add `ApiError` and make `apiGet`/`apiPost` throw it.** In `client.ts`, replace the throw sites. First add near the top (after `parseJson`):

```typescript
export class ApiError extends Error {
  code: string;
  status: number;
  constructor(code: string, message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}
```
Then in `apiGet`, change `if (!body.ok) throw new Error(body.error?.message ?? "request failed");` to:
```typescript
  if (!body.ok) throw new ApiError(body.error?.code ?? "error", body.error?.message ?? "request failed", res.status);
```
Do the SAME replacement in `apiPost`. (`ApiError extends Error`, so existing `.message` / `toThrow` usage is unaffected.)

- [ ] **Step 2: Add the action fetchers** (append to `client.ts`):

```typescript
export interface NameResult { undo_token: string; person_id: number; cluster_version: number; }

export function nameCluster(cid: number, version: number,
                            opts: { person_id?: number; name?: string }) {
  return apiPost<NameResult>(`/clusters/${cid}/name`, { version, ...opts });
}
export function notAPerson(cid: number, version: number) {
  return apiPost<{ undo_token: string }>(`/clusters/${cid}/not-a-person`, { version });
}
export function ejectFaces(cid: number, version: number, face_ids: number[]) {
  return apiPost<{ undo_token: string; ejected: number }>(`/clusters/${cid}/eject`, { version, face_ids });
}
export function undoAction(undo_token: string) {
  return apiPost<{ undone: string }>(`/actions/undo`, { undo_token });
}
```

- [ ] **Step 3: MSW handlers** — add to `handlers.ts`:

```typescript
  http.post("/api/clusters/:cid/name", () =>
    HttpResponse.json({ ok: true, data: { undo_token: "tok-name", person_id: 1, cluster_version: 2 } })),
  http.post("/api/clusters/:cid/not-a-person", () =>
    HttpResponse.json({ ok: true, data: { undo_token: "tok-nap" } })),
  http.post("/api/clusters/:cid/eject", () =>
    HttpResponse.json({ ok: true, data: { undo_token: "tok-eject", ejected: 1 } })),
  http.post("/api/actions/undo", () =>
    HttpResponse.json({ ok: true, data: { undone: "name" } })),
```

- [ ] **Step 4: Write the test** — `frontend/src/lib/api/__tests__/review_actions.test.ts`:

```typescript
import { expect, test } from "vitest";
import { http, HttpResponse } from "msw";
import { server } from "../../../mocks/server";
import { ApiError, nameCluster, ejectFaces, undoAction } from "../client";

test("nameCluster posts version + person_id and returns undo_token", async () => {
  let body: unknown = null;
  server.use(http.post("/api/clusters/5/name", async ({ request }) => {
    body = await request.json();
    return HttpResponse.json({ ok: true, data: { undo_token: "t", person_id: 9, cluster_version: 3 } });
  }));
  const res = await nameCluster(5, 2, { person_id: 9 });
  expect(body).toEqual({ version: 2, person_id: 9 });
  expect(res.undo_token).toBe("t");
});

test("ejectFaces posts face_ids", async () => {
  let body: unknown = null;
  server.use(http.post("/api/clusters/5/eject", async ({ request }) => {
    body = await request.json();
    return HttpResponse.json({ ok: true, data: { undo_token: "t", ejected: 2 } });
  }));
  await ejectFaces(5, 2, [10, 11]);
  expect(body).toEqual({ version: 2, face_ids: [10, 11] });
});

test("undoAction posts the token", async () => {
  let body: unknown = null;
  server.use(http.post("/api/actions/undo", async ({ request }) => {
    body = await request.json();
    return HttpResponse.json({ ok: true, data: { undone: "name" } });
  }));
  await undoAction("abc");
  expect(body).toEqual({ undo_token: "abc" });
});

test("a 409 surfaces as ApiError with code cluster_superseded", async () => {
  server.use(http.post("/api/clusters/5/name", () =>
    HttpResponse.json({ ok: false, error: { code: "cluster_superseded", message: "stale" } }, { status: 409 })));
  await expect(nameCluster(5, 1, { name: "X" })).rejects.toMatchObject({ code: "cluster_superseded" });
});
```

- [ ] **Step 5: Run** — `npx vitest run src/lib` PASS; `npx tsc --noEmit` clean. Also run the full `npx vitest run` once to confirm the `ApiError` change didn't break the existing `client.test.ts` (it asserts thrown errors via `message`/`toThrow`, which still holds).

- [ ] **Step 6: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add frontend/src/lib/api/client.ts frontend/src/mocks/handlers.ts frontend/src/lib/api/__tests__/review_actions.test.ts
git commit -m "feat(fe): ApiError (code/status) + review action fetchers (name/not-a-person/eject/undo)"
```

---

## Task 2: NameCombobox (accessible type-ahead)

**Files:** Create `frontend/src/components/NameCombobox.tsx`, `frontend/src/components/__tests__/NameCombobox.test.tsx`

- [ ] **Step 1: Write the test** — `frontend/src/components/__tests__/NameCombobox.test.tsx`:

```typescript
import { render, screen, fireEvent } from "@testing-library/react";
import { NameCombobox } from "../NameCombobox";
import type { Person } from "../../lib/api/models";

const people: Person[] = [
  { id: 1, name: "Mom", cover_face_id: null, cover_crop_sha: null, face_count: 5 },
  { id: 2, name: "Maria", cover_face_id: null, cover_crop_sha: null, face_count: 3 },
];

test("filters existing people and selects one", () => {
  const onPick = vi.fn();
  render(<NameCombobox people={people} onPick={onPick} />);
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Ma" } });
  fireEvent.click(screen.getByText("Maria"));
  expect(onPick).toHaveBeenCalledWith({ person_id: 2 });
});

test("offers to create a new person for a novel name", () => {
  const onPick = vi.fn();
  render(<NameCombobox people={people} onPick={onPick} />);
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Dad" } });
  fireEvent.click(screen.getByText(/create .*dad/i));
  expect(onPick).toHaveBeenCalledWith({ name: "Dad" });
});

test("Enter creates the typed name when no exact match", () => {
  const onPick = vi.fn();
  render(<NameCombobox people={people} onPick={onPick} />);
  const input = screen.getByRole("combobox");
  fireEvent.change(input, { target: { value: "Zoe" } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect(onPick).toHaveBeenCalledWith({ name: "Zoe" });
});
```

- [ ] **Step 2: Run** — FAIL.

- [ ] **Step 3: Implement** — `frontend/src/components/NameCombobox.tsx`:

```typescript
import { useState } from "react";
import type { Person } from "../lib/api/models";

export type NamePick = { person_id: number } | { name: string };

export function NameCombobox({ people, onPick }: {
  people: Person[]; onPick: (pick: NamePick) => void;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const query = q.trim();
  const matches = query
    ? people.filter((p) => p.name.toLowerCase().includes(query.toLowerCase()))
    : people;
  const exact = people.some((p) => p.name.toLowerCase() === query.toLowerCase());

  function pickPerson(p: Person) { onPick({ person_id: p.id }); reset(); }
  function createNew() { if (query) { onPick({ name: query }); reset(); } }
  function reset() { setQ(""); setOpen(false); }

  return (
    <div className="relative">
      <input
        role="combobox" aria-expanded={open} aria-controls="name-listbox"
        aria-label="Name this person"
        value={q} placeholder="Name this person…"
        onChange={(e) => { setQ(e.target.value); setOpen(true); }}
        onFocus={() => setOpen(true)}
        onKeyDown={(e) => { if (e.key === "Enter" && query && !exact) { e.preventDefault(); createNew(); } }}
        className="w-full bg-bg border border-white/15 rounded px-2 py-1 text-sm"
      />
      {open && (query || matches.length > 0) && (
        <ul id="name-listbox" role="listbox"
          className="absolute z-10 mt-1 w-full max-h-56 overflow-auto bg-surface border border-white/15 rounded">
          {matches.map((p) => (
            <li key={p.id} role="option" aria-selected={false}
              className="px-2 py-1 text-sm hover:bg-accent hover:text-black cursor-pointer"
              onClick={() => pickPerson(p)}>
              {p.name} <span className="opacity-50">{p.face_count}</span>
            </li>
          ))}
          {query && !exact && (
            <li role="option" aria-selected={false}
              className="px-2 py-1 text-sm text-accent hover:bg-accent hover:text-black cursor-pointer"
              onClick={createNew}>
              Create “{query}”
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
```

- [ ] **Step 4: Run** — PASS. `npx tsc --noEmit` clean.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/NameCombobox.tsx frontend/src/components/__tests__/NameCombobox.test.tsx
git commit -m "feat(fe): NameCombobox (accessible type-ahead: pick existing or create person)"
```

---

## Task 3: FaceGrid (selectable crops)

**Files:** Create `frontend/src/components/FaceGrid.tsx`, `frontend/src/components/__tests__/FaceGrid.test.tsx`

- [ ] **Step 1: Write the test** — `frontend/src/components/__tests__/FaceGrid.test.tsx`:

```typescript
import { render, screen, fireEvent } from "@testing-library/react";
import { FaceGrid } from "../FaceGrid";
import type { ClusterFace } from "../../lib/api/models";

const faces: ClusterFace[] = [
  { id: 1, crop_sha: "aa", det_score: 0.9 },
  { id: 2, crop_sha: "bb", det_score: 0.8 },
];

test("renders crop images and toggles selection", () => {
  const sel = new Set<number>();
  const onToggle = (id: number) => { sel.has(id) ? sel.delete(id) : sel.add(id); };
  const { rerender } = render(<FaceGrid faces={faces} selected={sel} onToggle={onToggle} />);
  expect(screen.getAllByRole("img")).toHaveLength(2);
  expect(screen.getAllByRole("img")[0]).toHaveAttribute("src", "/api/artifacts/crops/aa");
  fireEvent.click(screen.getAllByRole("button")[0]);
  rerender(<FaceGrid faces={faces} selected={sel} onToggle={onToggle} />);
  expect(sel.has(1)).toBe(true);
});

test("marks selected faces with aria-pressed", () => {
  render(<FaceGrid faces={faces} selected={new Set([2])} onToggle={() => {}} />);
  const btns = screen.getAllByRole("button");
  expect(btns[1]).toHaveAttribute("aria-pressed", "true");
  expect(btns[0]).toHaveAttribute("aria-pressed", "false");
});
```

- [ ] **Step 2: Run** — FAIL.

- [ ] **Step 3: Implement** — `frontend/src/components/FaceGrid.tsx`:

```typescript
import type { ClusterFace } from "../lib/api/models";
import { artifactUrl } from "../lib/format";

export function FaceGrid({ faces, selected, onToggle }: {
  faces: ClusterFace[]; selected: Set<number>; onToggle: (id: number) => void;
}) {
  return (
    <div data-testid="face-grid" className="grid grid-cols-4 sm:grid-cols-6 lg:grid-cols-8 gap-2">
      {faces.map((f) => {
        const on = selected.has(f.id);
        return (
          <button key={f.id} type="button" aria-pressed={on} onClick={() => onToggle(f.id)}
            className={`relative aspect-square rounded overflow-hidden border-2 ${
              on ? "border-accent" : "border-transparent hover:border-white/30"}`}>
            <img src={artifactUrl("crops", f.crop_sha) ?? ""} alt="" loading="lazy"
              className="w-full h-full object-cover" />
            {on && <span className="absolute top-0.5 right-0.5 text-[10px] bg-accent text-black px-1 rounded">✓</span>}
          </button>
        );
      })}
    </div>
  );
}
```

- [ ] **Step 4: Run** — PASS. `npx tsc --noEmit` clean.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/FaceGrid.tsx frontend/src/components/__tests__/FaceGrid.test.tsx
git commit -m "feat(fe): FaceGrid (selectable face crops for split/eject)"
```

---

## Task 4: Toast (message + optional Undo)

**Files:** Create `frontend/src/components/Toast.tsx`, `frontend/src/components/__tests__/Toast.test.tsx`

- [ ] **Step 1: Write the test** — `frontend/src/components/__tests__/Toast.test.tsx`:

```typescript
import { render, screen, fireEvent } from "@testing-library/react";
import { Toast } from "../Toast";

test("shows the message and fires onUndo", () => {
  const onUndo = vi.fn();
  render(<Toast message="Named “Mom”" onUndo={onUndo} onDismiss={() => {}} />);
  expect(screen.getByText(/named/i)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /undo/i }));
  expect(onUndo).toHaveBeenCalled();
});

test("no Undo button when onUndo is absent", () => {
  render(<Toast message="Group changed — reloaded" onDismiss={() => {}} />);
  expect(screen.queryByRole("button", { name: /undo/i })).toBeNull();
});
```

- [ ] **Step 2: Run** — FAIL.

- [ ] **Step 3: Implement** — `frontend/src/components/Toast.tsx`:

```typescript
export function Toast({ message, onUndo, onDismiss }: {
  message: string; onUndo?: () => void; onDismiss: () => void;
}) {
  return (
    <div role="status"
      className="fixed bottom-4 left-1/2 -translate-x-1/2 z-50 flex items-center gap-3
                 bg-surface border border-white/15 rounded-lg px-4 py-2 text-sm shadow-lg">
      <span>{message}</span>
      {onUndo && (
        <button type="button" onClick={onUndo} className="text-accent font-medium">Undo</button>
      )}
      <button type="button" onClick={onDismiss} aria-label="Dismiss" className="opacity-50 hover:opacity-100">✕</button>
    </div>
  );
}
```

- [ ] **Step 4: Run** — PASS.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/Toast.tsx frontend/src/components/__tests__/Toast.test.tsx
git commit -m "feat(fe): Toast (status message + optional Undo)"
```

---

## Task 5: Review screen

**Files:** Create `frontend/src/app/Review.tsx`, `frontend/src/app/__tests__/Review.test.tsx`; Modify `frontend/src/app/router.tsx`, `frontend/src/app/Shell.tsx`

- [ ] **Step 1: Write the test** — `frontend/src/app/__tests__/Review.test.tsx`:

```typescript
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { Review } from "../Review";

function renderReview() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><Review /></QueryClientProvider>);
}

// default MSW: /clusters/review -> 1 cluster (id 1, version 1, size 5); /clusters/1/faces -> 2 faces;
// /people -> Mom(1),Dad(2); name/not-a-person/eject/undo -> undo tokens.

test("shows the head cluster's faces and the name combobox", async () => {
  renderReview();
  expect(await screen.findByTestId("face-grid")).toBeInTheDocument();
  expect(screen.getByRole("combobox")).toBeInTheDocument();
});

test("naming with an existing person posts person_id and shows an undo toast", async () => {
  let named: unknown = null;
  server.use(http.post("/api/clusters/1/name", async ({ request }) => {
    named = await request.json();
    return HttpResponse.json({ ok: true, data: { undo_token: "t1", person_id: 1, cluster_version: 2 } });
  }));
  renderReview();
  fireEvent.change(await screen.findByRole("combobox"), { target: { value: "Mom" } });
  fireEvent.click(screen.getByText("Mom"));
  await waitFor(() => expect(named).toEqual({ version: 1, person_id: 1 }));
  expect(await screen.findByRole("button", { name: /undo/i })).toBeInTheDocument();
});

test("Not a person posts and toasts", async () => {
  let hit = false;
  server.use(http.post("/api/clusters/1/not-a-person", () => { hit = true;
    return HttpResponse.json({ ok: true, data: { undo_token: "t2" } }); }));
  renderReview();
  fireEvent.click(await screen.findByRole("button", { name: /not a person/i }));
  await waitFor(() => expect(hit).toBe(true));
});

test("a 409 reloads the queue and toasts without an undo", async () => {
  server.use(http.post("/api/clusters/1/not-a-person", () =>
    HttpResponse.json({ ok: false, error: { code: "cluster_superseded", message: "stale" } }, { status: 409 })));
  renderReview();
  fireEvent.click(await screen.findByRole("button", { name: /not a person/i }));
  expect(await screen.findByText(/changed|moved on|reload/i)).toBeInTheDocument();
});

test("empty queue shows the all-caught-up state", async () => {
  server.use(http.get("/api/clusters/review", () =>
    HttpResponse.json({ ok: true, data: { items: [], next_cursor: null } })));
  renderReview();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run** — FAIL.

- [ ] **Step 3: Implement** — `frontend/src/app/Review.tsx`:

```typescript
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ApiError, ejectFaces, fetchClusterFaces, fetchPeople, fetchReviewQueue,
  nameCluster, notAPerson, qk, qkReview, undoAction,
} from "../lib/api/client";
import type { NamePick } from "../components/NameCombobox";
import { NameCombobox } from "../components/NameCombobox";
import { FaceGrid } from "../components/FaceGrid";
import { Toast } from "../components/Toast";
import { EmptyState } from "../components/EmptyState";

type ToastState = { message: string; token?: string };

export function Review() {
  const qc = useQueryClient();
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [toast, setToast] = useState<ToastState | null>(null);

  const { data: queue, isLoading } = useQuery({ queryKey: qkReview.queue, queryFn: () => fetchReviewQueue() });
  const { data: people } = useQuery({ queryKey: qk.people, queryFn: fetchPeople });
  const current = queue?.items[0] ?? null;
  const cid = current?.cluster_id ?? 0;

  const { data: faceData } = useQuery({
    queryKey: qkReview.clusterFaces(cid),
    queryFn: () => fetchClusterFaces(cid),
    enabled: !!current,
  });

  function reloadQueue() {
    setSelected(new Set());
    void qc.invalidateQueries({ queryKey: qkReview.queue });
    if (current) void qc.invalidateQueries({ queryKey: qkReview.clusterFaces(cid) });
  }

  function onActionError(e: unknown) {
    if (e instanceof ApiError && e.code === "cluster_superseded") {
      setToast({ message: "This group changed — reloaded." });
      reloadQueue();
    } else {
      setToast({ message: e instanceof Error ? e.message : "Action failed." });
    }
  }

  const nameMut = useMutation({
    mutationFn: (pick: NamePick) => nameCluster(cid, current!.version, pick),
    onSuccess: (r) => { setToast({ message: "Named.", token: r.undo_token }); reloadQueue(); },
    onError: onActionError,
  });
  const napMut = useMutation({
    mutationFn: () => notAPerson(cid, current!.version),
    onSuccess: (r) => { setToast({ message: "Marked not a person.", token: r.undo_token }); reloadQueue(); },
    onError: onActionError,
  });
  const ejectMut = useMutation({
    mutationFn: () => ejectFaces(cid, current!.version, [...selected]),
    onSuccess: (r) => { setToast({ message: `Removed ${r.ejected} face(s).`, token: r.undo_token }); reloadQueue(); },
    onError: onActionError,
  });
  const undoMut = useMutation({
    mutationFn: (token: string) => undoAction(token),
    onSuccess: () => { setToast(null); reloadQueue(); },
    onError: onActionError,
  });

  if (isLoading) return <div className="opacity-60">Loading…</div>;
  if (!current) {
    return (
      <>
        <EmptyState title="All caught up" hint="No face groups left to review." />
        {toast && <Toast message={toast.message}
          onUndo={toast.token ? () => undoMut.mutate(toast.token!) : undefined}
          onDismiss={() => setToast(null)} />}
      </>
    );
  }

  const faces = faceData?.faces ?? [];
  const busy = nameMut.isPending || napMut.isPending || ejectMut.isPending;

  return (
    <div data-testid="review" className="space-y-4 max-w-4xl">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold">Who is this?</h1>
        <span className="text-sm opacity-60">{queue?.items.length} group(s) left · {current.size} faces</span>
      </div>

      <FaceGrid faces={faces} selected={selected}
        onToggle={(id) => setSelected((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; })} />

      <div className="flex flex-wrap items-center gap-3">
        <div className="w-64">
          <NameCombobox people={people?.items ?? []} onPick={(pick) => nameMut.mutate(pick)} />
        </div>
        <button type="button" disabled={busy} onClick={() => napMut.mutate()}
          className="px-3 py-1.5 text-sm bg-surface rounded border border-white/15 hover:ring-1 hover:ring-accent disabled:opacity-40">
          Not a person
        </button>
        <button type="button" disabled={busy || selected.size === 0} onClick={() => ejectMut.mutate()}
          className="px-3 py-1.5 text-sm bg-surface rounded border border-white/15 hover:ring-1 hover:ring-accent disabled:opacity-40">
          Remove {selected.size > 0 ? `${selected.size} ` : ""}selected
        </button>
      </div>

      {toast && <Toast message={toast.message}
        onUndo={toast.token ? () => undoMut.mutate(toast.token!) : undefined}
        onDismiss={() => setToast(null)} />}
    </div>
  );
}
```

- [ ] **Step 4: Wire route + nav** — in `router.tsx` add `import { Review } from "./Review";` and a child route `{ path: "review", element: <Review /> }`. In `Shell.tsx` add `<NavLink to="/review" className={link}>Review</NavLink>` after People.

- [ ] **Step 5: Run** — `npx vitest run src/app/__tests__/Review.test.tsx` PASS; full `npx vitest run`; `npx tsc --noEmit` clean; `npm run build` succeeds.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/app/Review.tsx frontend/src/app/__tests__/Review.test.tsx frontend/src/app/router.tsx frontend/src/app/Shell.tsx
git commit -m "feat(fe): Face Review screen (queue, name/not-a-person/eject, undo toast, 409 reload)"
```

---

## Task 6: Update handoff doc

**Files:** Modify `docs/superpowers/plans/phase-0-handoff.md`

- [ ] **Step 1:** Add a "Plan 5b delivered" note: Face Review screen (`/review`) — head-of-queue cluster, selectable FaceGrid, NameCombobox (existing person → `person_id`, novel name → `name`), Not-a-person, Remove-selected (eject), server-token Undo toast, `409 cluster_superseded` → reload+toast; `ApiError` (code/status) added to the API client. Note design choice: **no separate Merge UI** — naming two clusters with the same existing person groups them (identity is person-centric); the `merge_clusters`/`bulk_assign` endpoints remain available for a future "select multiple groups" affordance. Carry-forward: combobox keyboard arrow-nav (`aria-activedescendant`) is basic (click/Enter only); eject-all-faces edge leaves an empty unreviewed cluster; toast auto-dismiss timer not added (manual dismiss only); Review is not yet in the golden e2e (Plan 6).

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/plans/phase-0-handoff.md
git commit -m "docs: mark Plan 5b (face review UI) delivered"
```

---

## Self-Review

**Spec coverage (Face Review — the 5th screen):**
- Review queue, largest cluster first → Task 5 (`fetchReviewQueue`, head item) ✓
- See the cluster's faces → Task 3 FaceGrid + `fetchClusterFaces` ✓
- Name (existing person or create new) → Task 2 NameCombobox + `nameCluster` ✓
- Not a person → Task 5 (`notAPerson`) ✓
- Split / eject stray faces → Task 3 selection + `ejectFaces` ✓
- Undo (server token) → Task 4 Toast + `undoAction` ✓
- Re-cluster-under-the-user safety (`409 cluster_superseded` → reload) → Tasks 1,5 (`ApiError` + `onActionError`) ✓

**Deliberate scoping (documented in handoff):** "merge two clusters" is achieved by naming with the same existing person (person-centric identity) — no separate merge UI; `merge_clusters`/`bulk_assign` endpoints stay available. Combobox keyboard arrow-nav, toast auto-dismiss, and the Review e2e are deferred.

**Placeholder scan:** all components/screens have complete code + tests. No TODOs.

**Type consistency:** `ApiError(code,message,status)` thrown by `apiGet`/`apiPost`; review fetchers `nameCluster/notAPerson/ejectFaces/undoAction` return the documented shapes; `NamePick = {person_id}|{name}` produced by `NameCombobox.onPick`, consumed by `nameCluster`. `FaceGrid` uses `ClusterFace` + `artifactUrl("crops",...)`. `Review` uses `qkReview.queue`/`qkReview.clusterFaces(cid)` + `qk.people`. Routes add `/review`; `Shell` adds the nav link. All MSW handlers match the backend action contracts.
