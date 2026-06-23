# Settings Sidebar Categories Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the single-scroll settings page with a fixed left category sidebar where each category is its own deep-linkable sub-route.

**Architecture:** A `SettingsLayout` parent route renders a sticky sidebar (`NavLink` per category) plus an `<Outlet />`. The current monolithic `Settings.tsx` is split into four focused category pages (Appearance, Sources, Processing, System) under a new `frontend/src/app/settings/` directory, sharing an extracted `Panel` wrapper. Pure structural reorganization — no control logic, query hook, dialog, or toast behavior changes.

**Tech Stack:** React 19, TypeScript, React Router v7 (`react-router-dom`), TanStack Query, shadcn/ui + TailwindCSS v4, lucide-react icons. Tests: Vitest 4 + Testing Library + MSW. Lint/format: Biome.

## Global Constraints

- Test runner (from `frontend/`): `pnpm exec vitest run <path>` for one file; `pnpm exec vitest run` for all.
- Lint/format (from `frontend/`): `pnpm exec biome check --write .` — run before each commit so intermediate commits stay clean (Biome enforces import ordering).
- All new files live under `frontend/src/app/settings/`; tests under `frontend/src/app/settings/__tests__/`.
- Import aliases: `@/components/ui/...` works from any depth. Relative imports from `src/app/settings/` reach `src/components/...` via `../../components/...`, `src/hooks/...` via `../../hooks/...`, `src/theme/...` via `../../theme/...`.
- Do NOT change any control's behavior, markup classes, query hooks, `ConfirmDialog` wiring, or toasts — move code verbatim except where the file location forces import-path changes.
- Tasks 1–4 only ADD files (old `Settings.tsx` and its tests keep passing). The cutover (route rewiring + deletion of old files) happens only in Task 5, so every intermediate commit is green. Temporary test duplication (theme/sources covered in both old and new tests between tasks) is intentional and removed in Task 5.
- Commit messages: no AI attribution / Co-Authored-By footers.

---

### Task 1: Extract shared `Panel` wrapper

**Files:**
- Create: `frontend/src/app/settings/Panel.tsx`
- Test: `frontend/src/app/settings/__tests__/Panel.test.tsx`

**Interfaces:**
- Consumes: nothing.
- Produces: `Panel({ label: string; title: string; children: React.ReactNode })` — a `<section>` card with an eyebrow `label`, an `<h2>` `title`, then `children`. Reused by `AppearanceSettings` and `SystemSettings`. Markup/classes identical to the current local `Panel` in `Settings.tsx:18-38`.

- [ ] **Step 1: Write the failing test**

`frontend/src/app/settings/__tests__/Panel.test.tsx`:

```tsx
import { render, screen } from "@testing-library/react";
import { Panel } from "../Panel";

test("renders the eyebrow label, title heading, and children", () => {
  render(
    <Panel label="System" title="Hardware">
      <p>child content</p>
    </Panel>,
  );
  expect(screen.getByText("System")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Hardware" })).toBeInTheDocument();
  expect(screen.getByText("child content")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pnpm exec vitest run src/app/settings/__tests__/Panel.test.tsx`
Expected: FAIL — cannot resolve `../Panel`.

- [ ] **Step 3: Write minimal implementation**

`frontend/src/app/settings/Panel.tsx`:

```tsx
export function Panel({
  label,
  title,
  children,
}: {
  label: string;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section className="bg-card border border-border rounded-[10px] p-5 space-y-4">
      <div>
        <p className="text-eyebrow mb-0.5">{label}</p>
        <h2 className="font-display text-lg font-bold tracking-tight">{title}</h2>
      </div>
      {children}
    </section>
  );
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pnpm exec vitest run src/app/settings/__tests__/Panel.test.tsx`
Expected: PASS (1 test).

- [ ] **Step 5: Commit**

```bash
pnpm exec biome check --write src/app/settings/
git add frontend/src/app/settings/Panel.tsx frontend/src/app/settings/__tests__/Panel.test.tsx
git commit -m "feat(settings): extract shared Panel wrapper"
```

---

### Task 2: Leaf category pages (Appearance, Processing, System)

**Files:**
- Create: `frontend/src/app/settings/AppearanceSettings.tsx`
- Create: `frontend/src/app/settings/ProcessingSettings.tsx`
- Create: `frontend/src/app/settings/SystemSettings.tsx`
- Test: `frontend/src/app/settings/__tests__/leafPages.test.tsx`

**Interfaces:**
- Consumes: `Panel` (Task 1); `ThemeToggle`, `MlProcessingPanel`, `HardwareStatus` from `src/components/`.
- Produces: `AppearanceSettings()`, `ProcessingSettings()`, `SystemSettings()` — each a zero-prop component rendering one category's panel(s). Consumed by `routes.tsx` (Task 5) and `routing.test.tsx` (Task 5).
- Note: `MlProcessingPanel` renders its OWN `<section>` card (eyebrow "Processing", `<h2>ML Processing</h2>`), so `ProcessingSettings` does NOT wrap it in `Panel` — mirrors current `Settings.tsx:204`.

- [ ] **Step 1: Write the failing test**

`frontend/src/app/settings/__tests__/leafPages.test.tsx`:

```tsx
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { AppearanceSettings } from "../AppearanceSettings";
import { ProcessingSettings } from "../ProcessingSettings";
import { SystemSettings } from "../SystemSettings";

function renderWithProviders(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>{ui}</QueryClientProvider>
    </ThemeProvider>,
  );
}

test("Appearance page renders the theme toggle", async () => {
  renderWithProviders(<AppearanceSettings />);
  expect(
    await screen.findByRole("button", { name: /toggle light or dark theme/i }),
  ).toBeInTheDocument();
});

test("Processing page renders the ML Processing panel", async () => {
  renderWithProviders(<ProcessingSettings />);
  expect(
    await screen.findByRole("heading", { name: "ML Processing" }),
  ).toBeInTheDocument();
});

test("System page renders the Hardware panel", async () => {
  renderWithProviders(<SystemSettings />);
  expect(
    await screen.findByRole("heading", { name: "Hardware" }),
  ).toBeInTheDocument();
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pnpm exec vitest run src/app/settings/__tests__/leafPages.test.tsx`
Expected: FAIL — cannot resolve `../AppearanceSettings`.

- [ ] **Step 3: Write minimal implementations**

`frontend/src/app/settings/AppearanceSettings.tsx`:

```tsx
import { ThemeToggle } from "../../components/ThemeToggle";
import { Panel } from "./Panel";

export function AppearanceSettings() {
  return (
    <Panel label="Appearance" title="Theme">
      <div className="flex items-center justify-between gap-4">
        <div>
          <p className="text-sm font-medium">Color theme</p>
          <p className="text-meta mt-0.5">Switch between light and dark mode.</p>
        </div>
        <ThemeToggle />
      </div>
    </Panel>
  );
}
```

`frontend/src/app/settings/ProcessingSettings.tsx`:

```tsx
import { MlProcessingPanel } from "../../components/MlProcessingPanel";

export function ProcessingSettings() {
  return <MlProcessingPanel />;
}
```

`frontend/src/app/settings/SystemSettings.tsx`:

```tsx
import { HardwareStatus } from "../../components/HardwareStatus";
import { Panel } from "./Panel";

export function SystemSettings() {
  return (
    <Panel label="System" title="Hardware">
      <HardwareStatus />
    </Panel>
  );
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pnpm exec vitest run src/app/settings/__tests__/leafPages.test.tsx`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
pnpm exec biome check --write src/app/settings/
git add frontend/src/app/settings/AppearanceSettings.tsx frontend/src/app/settings/ProcessingSettings.tsx frontend/src/app/settings/SystemSettings.tsx frontend/src/app/settings/__tests__/leafPages.test.tsx
git commit -m "feat(settings): add Appearance, Processing, System category pages"
```

---

### Task 3: Sources category page (stateful)

**Files:**
- Create: `frontend/src/app/settings/SourcesSettings.tsx`
- Test: `frontend/src/app/settings/__tests__/SourcesSettings.test.tsx`

**Interfaces:**
- Consumes: `Panel` (Task 1); `Button` (`@/components/ui/button`), `Input` (`@/components/ui/input`), `ConfirmDialog` (`src/components/ConfirmDialog`); source hooks `useSources`, `useAddSource`, `useRescanSource`, `useRebuildSource`, `useDeleteSource` (`src/hooks/queries/sources`); `toast` from `sonner`.
- Produces: `SourcesSettings()` — zero-prop component holding ALL source-related state (`subPath`, `label`, `err`, `pending`) and rendering the "Video libraries" list panel + "Add a source" form panel + the `ConfirmDialog`. This is the verbatim move of `Settings.tsx:40-201` and `:211-234`, minus the page header and the other categories' panels.

- [ ] **Step 1: Write the failing test**

`frontend/src/app/settings/__tests__/SourcesSettings.test.tsx` (ports the source coverage from the old `Settings.test.tsx` + `Settings.sources.test.tsx`, rendering `<SourcesSettings />`):

```tsx
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { server } from "../../../mocks/server";
import { SourcesSettings } from "../SourcesSettings";

function renderSources() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <SourcesSettings />
    </QueryClientProvider>,
  );
}

function withUnavailableSource() {
  server.use(
    http.get("/api/sources", () =>
      HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              id: 1,
              label: "Home videos",
              root_path: "/media/home",
              type: "local",
              status: "idle",
            },
            {
              id: 2,
              label: "NAS Movies",
              root_path: "/mnt/nas/movies",
              type: "local",
              status: "unavailable",
            },
          ],
        },
      }),
    ),
  );
}

test("lists sources and can add one", async () => {
  let added: unknown = null;
  server.use(
    http.post("/api/sources", async ({ request }) => {
      added = await request.json();
      return HttpResponse.json({
        ok: true,
        data: {
          id: 2,
          label: "Trips",
          root_path: "/media/trips",
          type: "local",
          status: "pending",
        },
      });
    }),
  );
  renderSources();
  expect(await screen.findByText("Home videos")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText(/folder/i), {
    target: { value: "trips" },
  });
  fireEvent.change(screen.getByLabelText(/label/i), {
    target: { value: "Trips" },
  });
  fireEvent.click(screen.getByRole("button", { name: /add source/i }));
  await waitFor(() =>
    expect(added).toEqual({ sub_path: "trips", label: "Trips" }),
  );
});

test("add-source form submits an absolute path verbatim", async () => {
  let added: unknown = null;
  server.use(
    http.post("/api/sources", async ({ request }) => {
      added = await request.json();
      return HttpResponse.json({
        ok: true,
        data: {
          id: 3,
          label: "Movies",
          root_path: "/media/movies",
          type: "local",
          status: "pending",
        },
      });
    }),
  );
  renderSources();
  expect(await screen.findByLabelText(/folder path/i)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText(/folder path/i), {
    target: { value: "/media/movies" },
  });
  fireEvent.change(screen.getByLabelText(/label/i), {
    target: { value: "Movies" },
  });
  fireEvent.click(screen.getByRole("button", { name: /add source/i }));
  await waitFor(() =>
    expect(added).toEqual({ sub_path: "/media/movies", label: "Movies" }),
  );
});

test("unavailable source renders a visible warning hint", async () => {
  withUnavailableSource();
  renderSources();
  expect(await screen.findByText("NAS Movies")).toBeInTheDocument();
  const hint = await screen.findByText(
    /path not reachable|not reachable|unavailable/i,
  );
  expect(hint.className).toMatch(/amber/);
});

test("rescan button enqueues an incremental scan (no confirm)", async () => {
  let scanned = false;
  server.use(
    http.post("/api/sources/1/rescan", () => {
      scanned = true;
      return HttpResponse.json({ ok: true, data: { queued: true } });
    }),
  );
  renderSources();
  fireEvent.click(await screen.findByRole("button", { name: "Rescan" }));
  await waitFor(() => expect(scanned).toBe(true));
});

test("delete source calls the API after in-app confirm", async () => {
  let deleted = false;
  server.use(
    http.delete("/api/sources/1", () => {
      deleted = true;
      return HttpResponse.json({ ok: true, data: { deleted: true } });
    }),
  );
  renderSources();
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  fireEvent.click(await screen.findByRole("button", { name: "Delete source" }));
  await waitFor(() => expect(deleted).toBe(true));
});

test("rebuild source calls the API after in-app confirm", async () => {
  let rebuilt = false;
  server.use(
    http.post("/api/sources/1/rebuild", () => {
      rebuilt = true;
      return HttpResponse.json({ ok: true, data: { rebuilt: true } });
    }),
  );
  renderSources();
  fireEvent.click(await screen.findByRole("button", { name: "Rebuild" }));
  fireEvent.click(await screen.findByRole("button", { name: "Rebuild source" }));
  await waitFor(() => expect(rebuilt).toBe(true));
});

test("delete is a no-op when the dialog is cancelled", async () => {
  let deleted = false;
  server.use(
    http.delete("/api/sources/1", () => {
      deleted = true;
      return HttpResponse.json({ ok: true, data: { deleted: true } });
    }),
  );
  renderSources();
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
  await new Promise((r) => setTimeout(r, 30));
  expect(deleted).toBe(false);
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pnpm exec vitest run src/app/settings/__tests__/SourcesSettings.test.tsx`
Expected: FAIL — cannot resolve `../SourcesSettings`.

- [ ] **Step 3: Write minimal implementation**

`frontend/src/app/settings/SourcesSettings.tsx`:

```tsx
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import {
  useAddSource,
  useDeleteSource,
  useRebuildSource,
  useRescanSource,
  useSources,
} from "../../hooks/queries/sources";
import { Panel } from "./Panel";

export function SourcesSettings() {
  const [subPath, setSubPath] = useState("");
  const [label, setLabel] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const { data } = useSources();
  const add = useAddSource({
    onSuccess: () => {
      setSubPath("");
      setLabel("");
      setErr(null);
      toast.success("Source added");
    },
    onError: (e: unknown) => setErr((e as Error).message),
  });
  const rescan = useRescanSource({
    onSuccess: () => toast.success("Rescan started"),
    onError: (e: unknown) =>
      toast.error(`Rescan failed: ${(e as Error).message}`),
  });
  const rebuild = useRebuildSource({
    onSuccess: () => toast.success("Rebuild started"),
    onError: (e: unknown) =>
      toast.error(`Rebuild failed: ${(e as Error).message}`),
  });
  const del = useDeleteSource({
    onSuccess: () => toast.success("Source deleted"),
    onError: (e: unknown) =>
      toast.error(`Delete failed: ${(e as Error).message}`),
  });

  const [pending, setPending] = useState<{
    kind: "delete" | "rebuild";
    id: number;
    label: string;
  } | null>(null);

  const sources = data?.items ?? [];

  return (
    <div className="space-y-6">
      <Panel label="Sources" title="Video libraries">
        <ul className="space-y-2">
          {sources.map((s) => (
            <li
              key={s.id}
              className="flex items-center justify-between rounded-lg border border-border bg-muted/30 px-4 py-3"
            >
              <div>
                <p className="text-sm font-medium">{s.label}</p>
                {s.status === "unavailable" ? (
                  <p className="text-amber-600 dark:text-amber-400 mt-0.5 text-sm">
                    {s.root_path} · path not reachable — check the mount
                  </p>
                ) : (
                  <p className="text-meta mt-0.5">
                    {s.root_path} · {s.status}
                  </p>
                )}
              </div>
              <div className="flex gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => rescan.mutate(s.id)}
                  title="Pick up newly added or removed files (keeps existing data)"
                >
                  Rescan
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    setPending({ kind: "rebuild", id: s.id, label: s.label })
                  }
                  title="Purge all indexed data and re-process from scratch"
                >
                  Rebuild
                </Button>
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  onClick={() =>
                    setPending({ kind: "delete", id: s.id, label: s.label })
                  }
                >
                  Delete
                </Button>
              </div>
            </li>
          ))}
          {sources.length === 0 && (
            <li className="text-meta">No sources yet.</li>
          )}
        </ul>
      </Panel>

      <Panel label="Sources" title="Add a source">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            add.mutate({ sub_path: subPath, label });
          }}
          className="space-y-3"
        >
          <label htmlFor="source-path" className="block text-sm">
            Folder path
            <Input
              id="source-path"
              value={subPath}
              onChange={(e) => setSubPath(e.target.value)}
              className="mt-1"
              placeholder="/media/movies"
            />
            <p className="text-meta mt-1 text-xs">
              An absolute path the app can read — e.g.{" "}
              <code>/media/movies</code>, or a mounted SMB/NAS share. In Docker,
              bind-mount it into the api + worker containers first.
            </p>
          </label>
          <label htmlFor="source-label" className="block text-sm">
            Label
            <Input
              id="source-label"
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              className="mt-1"
              placeholder="Home videos"
            />
          </label>
          {err && <p className="text-sm text-destructive">{err}</p>}
          <Button type="submit" disabled={add.isPending || !subPath || !label}>
            Add source
          </Button>
        </form>
      </Panel>

      <ConfirmDialog
        open={pending !== null}
        onOpenChange={(o) => {
          if (!o) setPending(null);
        }}
        destructive={pending?.kind === "delete"}
        title={
          pending?.kind === "delete"
            ? `Delete "${pending.label}"?`
            : `Rebuild "${pending?.label ?? ""}"?`
        }
        description={
          pending?.kind === "delete"
            ? "This removes all indexed data for the source. Your video files are NOT touched."
            : "This purges all of the source's indexed data and re-processes every file from scratch."
        }
        confirmLabel={
          pending?.kind === "delete" ? "Delete source" : "Rebuild source"
        }
        onConfirm={() => {
          if (pending?.kind === "delete") del.mutate(pending.id);
          else if (pending?.kind === "rebuild") rebuild.mutate(pending.id);
        }}
      />
    </div>
  );
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pnpm exec vitest run src/app/settings/__tests__/SourcesSettings.test.tsx`
Expected: PASS (7 tests).

- [ ] **Step 5: Commit**

```bash
pnpm exec biome check --write src/app/settings/
git add frontend/src/app/settings/SourcesSettings.tsx frontend/src/app/settings/__tests__/SourcesSettings.test.tsx
git commit -m "feat(settings): add Sources category page"
```

---

### Task 4: Settings layout with category sidebar

**Files:**
- Create: `frontend/src/app/settings/SettingsLayout.tsx`
- Test: `frontend/src/app/settings/__tests__/SettingsLayout.test.tsx`

**Interfaces:**
- Consumes: `NavLink`, `Outlet` from `react-router-dom`; icons `Palette`, `FolderOpen`, `Cpu`, `Activity` from `lucide-react`.
- Produces: `SettingsLayout()` — a two-column layout: sticky sidebar with a "Configuration / Settings" header and one `NavLink` per category (`to` values `appearance`, `sources`, `processing`, `system`), plus an `<Outlet />` content column constrained to `max-w-2xl`. Consumed by `routes.tsx` (Task 5). Must be rendered inside a Router (uses `NavLink`/`Outlet`).

- [ ] **Step 1: Write the failing test**

`frontend/src/app/settings/__tests__/SettingsLayout.test.tsx`:

```tsx
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { SettingsLayout } from "../SettingsLayout";

test("renders the page heading and a nav link per category", () => {
  render(
    <MemoryRouter initialEntries={["/settings/appearance"]}>
      <SettingsLayout />
    </MemoryRouter>,
  );
  expect(screen.getByRole("heading", { name: "Settings" })).toBeInTheDocument();
  for (const name of ["Appearance", "Sources", "Processing", "System"]) {
    expect(screen.getByRole("link", { name })).toBeInTheDocument();
  }
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pnpm exec vitest run src/app/settings/__tests__/SettingsLayout.test.tsx`
Expected: FAIL — cannot resolve `../SettingsLayout`.

- [ ] **Step 3: Write minimal implementation**

`frontend/src/app/settings/SettingsLayout.tsx`:

```tsx
import { Activity, Cpu, FolderOpen, Palette } from "lucide-react";
import { NavLink, Outlet } from "react-router-dom";

const CATEGORIES = [
  { to: "appearance", label: "Appearance", icon: Palette },
  { to: "sources", label: "Sources", icon: FolderOpen },
  { to: "processing", label: "Processing", icon: Cpu },
  { to: "system", label: "System", icon: Activity },
] as const;

const navLink = ({ isActive }: { isActive: boolean }) =>
  `flex items-center gap-2.5 whitespace-nowrap rounded-lg px-3 py-2 text-sm transition-colors ${
    isActive
      ? "bg-muted font-medium text-foreground"
      : "text-muted-foreground hover:bg-muted/50 hover:text-foreground"
  }`;

export function SettingsLayout() {
  return (
    <div className="flex flex-col gap-8 md:flex-row md:gap-10">
      <aside className="md:w-[200px] md:shrink-0">
        <div className="md:sticky md:top-24">
          <div className="mb-4">
            <p className="text-eyebrow mb-1">Configuration</p>
            <h1 className="font-display text-2xl font-bold tracking-tight">
              Settings
            </h1>
          </div>
          <nav className="flex gap-1 overflow-x-auto md:flex-col md:overflow-visible">
            {CATEGORIES.map(({ to, label, icon: Icon }) => (
              <NavLink key={to} to={to} className={navLink}>
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                {label}
              </NavLink>
            ))}
          </nav>
        </div>
      </aside>
      <div className="min-w-0 flex-1 md:max-w-2xl">
        <Outlet />
      </div>
    </div>
  );
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pnpm exec vitest run src/app/settings/__tests__/SettingsLayout.test.tsx`
Expected: PASS (1 test).

- [ ] **Step 5: Commit**

```bash
pnpm exec biome check --write src/app/settings/
git add frontend/src/app/settings/SettingsLayout.tsx frontend/src/app/settings/__tests__/SettingsLayout.test.tsx
git commit -m "feat(settings): add settings layout with category sidebar"
```

---

### Task 5: Wire nested routes and remove the old monolithic page

**Files:**
- Modify: `frontend/src/app/routes.tsx` (replace the flat `settings` route at line 23 and its `Settings` import at line 8)
- Create: `frontend/src/app/settings/__tests__/routing.test.tsx`
- Delete: `frontend/src/app/Settings.tsx`
- Delete: `frontend/src/app/__tests__/Settings.test.tsx`
- Delete: `frontend/src/app/__tests__/Settings.sources.test.tsx`

**Interfaces:**
- Consumes: `SettingsLayout`, `AppearanceSettings`, `SourcesSettings`, `ProcessingSettings`, `SystemSettings` (Tasks 1–4); `Navigate` from `react-router-dom`.
- Produces: the wired nested `settings` route tree. Terminal task — no later task depends on it.

- [ ] **Step 1: Confirm no other importers of the old page**

Run: `grep -rn "from \"./Settings\"\|from \"../Settings\"\|app/Settings" frontend/src`
Expected: only `routes.tsx`, `Settings.test.tsx`, and `Settings.sources.test.tsx` (all handled in this task). If anything else appears, update it to the new components before proceeding.

- [ ] **Step 2: Write the failing routing test**

`frontend/src/app/settings/__tests__/routing.test.tsx` (the route array MUST stay identical to `routes.tsx`'s `settings` children):

```tsx
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import {
  Navigate,
  RouterProvider,
  createMemoryRouter,
} from "react-router-dom";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { AppearanceSettings } from "../AppearanceSettings";
import { ProcessingSettings } from "../ProcessingSettings";
import { SettingsLayout } from "../SettingsLayout";
import { SourcesSettings } from "../SourcesSettings";
import { SystemSettings } from "../SystemSettings";

const settingsRoute = {
  path: "/settings",
  element: <SettingsLayout />,
  children: [
    { index: true, element: <Navigate to="appearance" replace /> },
    { path: "appearance", element: <AppearanceSettings /> },
    { path: "sources", element: <SourcesSettings /> },
    { path: "processing", element: <ProcessingSettings /> },
    { path: "system", element: <SystemSettings /> },
  ],
};

function renderAt(path: string): ReactElement | ReturnType<typeof render> {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createMemoryRouter([settingsRoute], {
    initialEntries: [path],
  });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

test("/settings redirects to the appearance page", async () => {
  renderAt("/settings");
  expect(
    await screen.findByRole("button", { name: /toggle light or dark theme/i }),
  ).toBeInTheDocument();
});

test("/settings/sources renders the sources page", async () => {
  renderAt("/settings/sources");
  expect(
    await screen.findByRole("heading", { name: "Video libraries" }),
  ).toBeInTheDocument();
});

test("/settings/processing renders the ML processing page", async () => {
  renderAt("/settings/processing");
  expect(
    await screen.findByRole("heading", { name: "ML Processing" }),
  ).toBeInTheDocument();
});

test("/settings/system renders the hardware page", async () => {
  renderAt("/settings/system");
  expect(
    await screen.findByRole("heading", { name: "Hardware" }),
  ).toBeInTheDocument();
});
```

- [ ] **Step 3: Run the routing test to verify it fails**

Run: `pnpm exec vitest run src/app/settings/__tests__/routing.test.tsx`
Expected: PASS already (it builds its own router from the real components) — this confirms the components compose correctly before touching `routes.tsx`. If it FAILS, fix the component composition before continuing. (This test does not depend on `routes.tsx`; it guards the route shape you are about to wire.)

- [ ] **Step 4: Rewire `routes.tsx`**

Replace the import on line 8 (`import { Settings } from "./Settings";`) with:

```tsx
import { AppearanceSettings } from "./settings/AppearanceSettings";
import { ProcessingSettings } from "./settings/ProcessingSettings";
import { SettingsLayout } from "./settings/SettingsLayout";
import { SourcesSettings } from "./settings/SourcesSettings";
import { SystemSettings } from "./settings/SystemSettings";
```

Add `Navigate` to the existing `react-router-dom` usage — at the top of `routes.tsx` add:

```tsx
import { Navigate } from "react-router-dom";
```

Replace the flat route line `{ path: "settings", element: <Settings /> },` with:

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

- [ ] **Step 5: Delete the old page and its now-superseded tests**

```bash
git rm frontend/src/app/Settings.tsx frontend/src/app/__tests__/Settings.test.tsx frontend/src/app/__tests__/Settings.sources.test.tsx
```

- [ ] **Step 6: Run the full frontend suite + typecheck + lint**

Run: `pnpm exec vitest run`
Expected: PASS — no references to the deleted `Settings` remain; all settings coverage now lives under `src/app/settings/__tests__/`.

Run: `pnpm exec tsc -b`
Expected: no type errors.

Run: `pnpm exec biome check .`
Expected: clean (no lint/format/import-order errors).

- [ ] **Step 7: Commit**

```bash
git add -A frontend/src/app
git commit -m "feat(settings): split settings into category sub-routes; remove monolithic page"
```

---

## Self-Review

**Spec coverage:**
- Fixed/sticky sidebar with categories → Task 4 (`SettingsLayout`, `md:sticky md:top-24`). ✓
- Sub-routes per category, deep-linkable → Task 5 (`routes.tsx` nested children). ✓
- Four categories with the exact contents from the spec table → Tasks 2 (Appearance/Processing/System) + 3 (Sources). ✓
- `/settings` redirects to `/settings/appearance` → Task 5 (`index` → `Navigate`). ✓
- Shared `Panel` extracted → Task 1. ✓
- `MlProcessingPanel` not double-wrapped → Task 2 note + implementation. ✓
- Old `Settings.tsx` deleted; importers updated → Task 5 (grep + `git rm`). ✓
- Responsive collapse to horizontal nav below `md` → Task 4 (`flex-col` → `md:flex-row`, `overflow-x-auto` → `md:overflow-visible`). ✓
- No control/logic/behavior changes → enforced by Global Constraints + verbatim moves. ✓
- Testing: split coverage relocated + layout + routing/redirect tests → Tasks 2,3,4,5. ✓

**Placeholder scan:** No TBD/TODO; every code step shows complete code; every command has expected output.

**Type consistency:** Component names (`SettingsLayout`, `AppearanceSettings`, `SourcesSettings`, `ProcessingSettings`, `SystemSettings`, `Panel`) and `Panel`'s `{ label, title, children }` signature are identical across Tasks 1–5 and the routing test. Route `to`/`path` values (`appearance`, `sources`, `processing`, `system`) match between `SettingsLayout` (Task 4), `routes.tsx`, and `routing.test.tsx` (Task 5).
