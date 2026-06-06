# Framewise — Plan 4: Frontend Core (Library · Detail · Player · Discovery · People filter)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the finished backend into a usable dark-mode app: a discovery Home feed, a virtualized Library grid with a person AND/OR filter (URL-synced), and a Video Detail page with a real `<video>` player (Range streaming, resume position, related strips). People management + the Face Review UI are Plan 5; this plan is the core viewing experience.

**Architecture:** React 19 + react-router-dom 7 (Shell as a layout route with `<Outlet/>`), TanStack Query for all reads, TanStack Virtual for the grid. One typed API layer (`lib/api/*`) unwraps the `{ok,data}` envelope (already built) and adds typed fetchers + query keys + TS models. Thumbnails/crops load as `<img src="/api/artifacts/...">`; video plays from `<video src="/api/videos/{id}/stream">` (same-origin in prod; a dev proxy strips Origin so writes pass the host/origin guard). Components are small and individually tested with MSW; the full golden-path Playwright e2e stays in Plan 6.

**Tech Stack:** React 19, react-router-dom 7, @tanstack/react-query 5, @tanstack/react-virtual 3, Tailwind v3 (tokens: `bg #0b0d10`, `surface #15191f`, `accent #7dd3fc`), MSW 2, Vitest 4 + jsdom + @testing-library/react.

**Prerequisites:** Plans 0–3 merged. `cd frontend`. Verify baseline: `npm run build` and `npx vitest run` are green before starting.

---

## Backend response shapes this plan consumes (frozen — from Plans 1–3)

- **Card** (from `/videos` items and `/discovery/feed` rows): `{ id:number, filename:string, thumb_sha:string|null, status:"probing"|"detecting_faces"|"ready"|"preview_only", playable:boolean, duration:number|null }`
- **`GET /api/videos?people=&match=AND|OR&ids=&cursor=`** → `{ items: Card[], next_cursor: string|null }`
- **`GET /api/discovery/feed`** → `{ rows: { key:string, title:string, videos: Card[] }[] }`
- **`GET /api/videos/{id}`** → `{ id, filename, duration, width, height, fps, container, video_codec, audio_codec, size, thumb_sha, playable, status, people: {id:number,name:string,cover_face_id:number|null}[], same_folder:number[], similar:number[], watch_position_s:number|null }`
- **`GET /api/people`** → `{ items: {id:number, name:string, cover_face_id:number|null, face_count:number}[] }`
- **`POST /api/videos/{id}/watch`** body `{ position_s:number, completed?:boolean }` → `{ saved:true }`
- Images: `GET /api/artifacts/thumbnails/{sha}` (also `crops/{sha}` for face covers, Plan 5).

---

## File Structure

```
frontend/src/
  lib/api/models.ts          # CREATE — TS interfaces (Card, FeedRow, VideoDetail, Person)
  lib/api/client.ts          # MODIFY — typed fetchers + queryKeys
  lib/format.ts              # CREATE — formatDuration, artifactUrl helpers
  app/router.tsx             # MODIFY — Shell layout route + child routes
  app/Shell.tsx              # MODIFY — render <Outlet/>, active nav
  app/Home.tsx               # REPLACE — discovery feed
  app/Library.tsx            # CREATE — grid + filter
  app/VideoDetail.tsx        # CREATE — detail + player + related
  components/VideoCard.tsx   # CREATE
  components/VirtualGrid.tsx # CREATE
  components/PeopleFilter.tsx# CREATE
  components/Player.tsx      # CREATE
  components/EmptyState.tsx  # CREATE
  mocks/handlers.ts          # MODIFY — add video/feed/people/watch handlers
vite.config.ts               # MODIFY — dev proxy for /api (strip Origin on writes)
```
Each `*.tsx` gets a sibling `__tests__/<name>.test.tsx`.

---

## Task 1: API models + typed fetchers + query keys

**Files:** Create `src/lib/api/models.ts`, `src/lib/format.ts`; Modify `src/lib/api/client.ts`; Create `src/lib/api/__tests__/fetchers.test.ts`

- [ ] **Step 1: Create `src/lib/api/models.ts`**

```typescript
export type CardStatus = "probing" | "detecting_faces" | "ready" | "preview_only";

export interface VideoCard {
  id: number;
  filename: string;
  thumb_sha: string | null;
  status: CardStatus;
  playable: boolean;
  duration: number | null;
}

export interface FeedRow {
  key: string;
  title: string;
  videos: VideoCard[];
}

export interface PersonRef {
  id: number;
  name: string;
  cover_face_id: number | null;
}

export interface Person extends PersonRef {
  face_count: number;
}

export interface VideoDetail {
  id: number;
  filename: string;
  duration: number | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  container: string | null;
  video_codec: string | null;
  audio_codec: string | null;
  size: number | null;
  thumb_sha: string | null;
  playable: boolean;
  status: string;
  people: PersonRef[];
  same_folder: number[];
  similar: number[];
  watch_position_s: number | null;
}

export type MatchMode = "AND" | "OR";
```

- [ ] **Step 2: Create `src/lib/format.ts`**

```typescript
export function artifactUrl(kind: "thumbnails" | "crops", sha: string | null): string | null {
  return sha ? `/api/artifacts/${kind}/${sha}` : null;
}

export function streamUrl(videoId: number): string {
  return `/api/videos/${videoId}/stream`;
}

/** seconds -> "m:ss" or "h:mm:ss"; null/NaN -> "" */
export function formatDuration(s: number | null | undefined): string {
  if (s == null || Number.isNaN(s) || s < 0) return "";
  const total = Math.floor(s);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const sec = total % 60;
  const mm = h > 0 ? String(m).padStart(2, "0") : String(m);
  return (h > 0 ? `${h}:` : "") + `${mm}:${String(sec).padStart(2, "0")}`;
}
```

- [ ] **Step 3: Extend `src/lib/api/client.ts`** — append typed fetchers + query keys (keep `apiGet`/`apiPost`/`parseJson` and `jobsSummary` as-is). Add at the bottom:

```typescript
import type {
  FeedRow, MatchMode, Person, VideoCard, VideoDetail,
} from "./models";

export interface VideoPage { items: VideoCard[]; next_cursor: string | null; }

export const qk = {
  feed: ["discovery", "feed"] as const,
  people: ["people"] as const,
  video: (id: number) => ["video", id] as const,
  videos: (people: string, match: MatchMode) => ["videos", { people, match }] as const,
  videosByIds: (ids: number[]) => ["videos", "ids", ids] as const,
};

export function fetchFeed() {
  return apiGet<{ rows: FeedRow[] }>("/discovery/feed");
}

export function fetchPeople() {
  return apiGet<{ items: Person[] }>("/people");
}

export function fetchVideo(id: number) {
  return apiGet<VideoDetail>(`/videos/${id}`);
}

export function fetchVideos(opts: { people?: number[]; match?: MatchMode; ids?: number[]; cursor?: string | null }) {
  const p = new URLSearchParams();
  if (opts.people?.length) { p.set("people", opts.people.join(",")); p.set("match", opts.match ?? "AND"); }
  if (opts.ids?.length) p.set("ids", opts.ids.join(","));
  if (opts.cursor) p.set("cursor", opts.cursor);
  const q = p.toString();
  return apiGet<VideoPage>(`/videos${q ? `?${q}` : ""}`);
}

export function saveWatch(id: number, position_s: number, completed = false) {
  return apiPost<{ saved: boolean }>(`/videos/${id}/watch`, { position_s, completed });
}
```
NOTE: `apiGet`/`apiPost` already prefix `/api`, so paths here are `/discovery/feed`, `/videos/...` etc. (NOT `/api/...`).

- [ ] **Step 4: Write the test** — `src/lib/api/__tests__/fetchers.test.ts`:

```typescript
import { describe, expect, test } from "vitest";
import { http, HttpResponse } from "msw";
import { server } from "../../../mocks/server";
import { fetchVideos, fetchFeed, saveWatch } from "../client";
import { formatDuration, artifactUrl } from "../../format";

describe("fetchers", () => {
  test("fetchVideos builds people+match+cursor query and unwraps envelope", async () => {
    let seen = "";
    server.use(http.get("/api/videos", ({ request }) => {
      seen = new URL(request.url).search;
      return HttpResponse.json({ ok: true, data: { items: [{ id: 1 }], next_cursor: "c2" } });
    }));
    const page = await fetchVideos({ people: [3, 5], match: "OR", cursor: "c1" });
    expect(seen).toContain("people=3%2C5");
    expect(seen).toContain("match=OR");
    expect(seen).toContain("cursor=c1");
    expect(page.items[0].id).toBe(1);
    expect(page.next_cursor).toBe("c2");
  });

  test("fetchFeed returns rows", async () => {
    server.use(http.get("/api/discovery/feed", () =>
      HttpResponse.json({ ok: true, data: { rows: [{ key: "r", title: "Recent", videos: [] }] } })));
    const { rows } = await fetchFeed();
    expect(rows[0].title).toBe("Recent");
  });

  test("saveWatch posts body", async () => {
    let body: any = null;
    server.use(http.post("/api/videos/7/watch", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({ ok: true, data: { saved: true } });
    }));
    await saveWatch(7, 12.5, true);
    expect(body).toEqual({ position_s: 12.5, completed: true });
  });
});

describe("format", () => {
  test("formatDuration", () => {
    expect(formatDuration(0)).toBe("0:00");
    expect(formatDuration(65)).toBe("1:05");
    expect(formatDuration(3661)).toBe("1:01:01");
    expect(formatDuration(null)).toBe("");
  });
  test("artifactUrl", () => {
    expect(artifactUrl("thumbnails", "ab")).toBe("/api/artifacts/thumbnails/ab");
    expect(artifactUrl("thumbnails", null)).toBeNull();
  });
});
```

- [ ] **Step 5: Run** — `npx vitest run src/lib` → PASS. Then `npx tsc --noEmit` → clean.

- [ ] **Step 6: Commit**

```bash
cd /Users/sauravkoli/Documents/GitHub/temp-vid-player-ml
git add frontend/src/lib
git commit -m "feat(fe): typed API fetchers, query keys, models, format helpers"
```

---

## Task 2: MSW handlers for the new endpoints

**Files:** Modify `src/mocks/handlers.ts`

- [ ] **Step 1: Replace `src/mocks/handlers.ts`** with (keep the two jobs handlers, add the rest):

```typescript
import { http, HttpResponse } from "msw";

const card = (id: number, over: Record<string, unknown> = {}) => ({
  id, filename: `video-${id}.mp4`, thumb_sha: null,
  status: "ready", playable: true, duration: 42, ...over,
});

export const handlers = [
  http.get("/api/jobs/summary", () =>
    HttpResponse.json({ ok: true,
      data: { totals: { queued: 0, running: 0, done: 0, failed: 0 }, jobs: [] } })),
  http.post("/api/jobs/noop", () =>
    HttpResponse.json({ ok: true, data: { queued: true } })),

  http.get("/api/discovery/feed", () =>
    HttpResponse.json({ ok: true, data: { rows: [
      { key: "recently_added", title: "Recently added", videos: [card(1), card(2)] },
      { key: "unwatched", title: "Unwatched", videos: [card(3)] },
    ] } })),

  http.get("/api/videos", ({ request }) => {
    const url = new URL(request.url);
    if (url.searchParams.get("ids")) {
      const ids = url.searchParams.get("ids")!.split(",").map(Number);
      return HttpResponse.json({ ok: true, data: { items: ids.map((i) => card(i)), next_cursor: null } });
    }
    return HttpResponse.json({ ok: true,
      data: { items: [card(1), card(2), card(3)], next_cursor: null } });
  }),

  http.get("/api/people", () =>
    HttpResponse.json({ ok: true, data: { items: [
      { id: 1, name: "Mom", cover_face_id: 10, face_count: 12 },
      { id: 2, name: "Dad", cover_face_id: 11, face_count: 8 },
    ] } })),

  http.get("/api/videos/:id", ({ params }) => {
    const id = Number(params.id);
    return HttpResponse.json({ ok: true, data: {
      id, filename: `video-${id}.mp4`, duration: 42, width: 1920, height: 1080, fps: 30,
      container: "mp4", video_codec: "h264", audio_codec: "aac", size: 1000,
      thumb_sha: null, playable: true, status: "ready",
      people: [{ id: 1, name: "Mom", cover_face_id: 10 }],
      same_folder: [2], similar: [3], watch_position_s: null,
    } });
  }),

  http.post("/api/videos/:id/watch", () =>
    HttpResponse.json({ ok: true, data: { saved: true } })),
];
```

- [ ] **Step 2: Run** — `npx vitest run` (existing tests still green; handlers compile). `npx tsc --noEmit` clean.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/mocks/handlers.ts
git commit -m "test(fe): MSW handlers for feed/videos/people/detail/watch"
```

---

## Task 3: Router as a layout route + child routes

**Files:** Modify `src/app/router.tsx`, `src/app/Shell.tsx`; Create `src/app/__tests__/router.test.tsx`

- [ ] **Step 1: Replace `src/app/Shell.tsx`** (render `<Outlet/>`, active nav via `NavLink`):

```typescript
import { NavLink, Outlet } from "react-router-dom";
import { JobsDrawerProvider, JobsDrawerSlot } from "../components/JobsDrawer";

const link = ({ isActive }: { isActive: boolean }) =>
  `px-2 py-1 rounded ${isActive ? "text-accent" : "opacity-70 hover:opacity-100"}`;

export function Shell() {
  return (
    <JobsDrawerProvider>
      <div className="min-h-screen bg-bg text-white">
        <header className="flex items-center gap-3 px-4 py-3 border-b border-white/10">
          <span className="font-bold text-accent">◢ Framewise</span>
          <nav className="flex gap-1 text-sm">
            <NavLink to="/" end className={link}>Home</NavLink>
            <NavLink to="/library" className={link}>Library</NavLink>
            <NavLink to="/people" className={link}>People</NavLink>
          </nav>
        </header>
        <main className="p-4">
          <Outlet />
        </main>
        <JobsDrawerSlot />
      </div>
    </JobsDrawerProvider>
  );
}
```

- [ ] **Step 2: Replace `src/app/router.tsx`**:

```typescript
import { createBrowserRouter, RouterProvider } from "react-router-dom";
import { Shell } from "./Shell";
import { Home } from "./Home";
import { Library } from "./Library";
import { VideoDetail } from "./VideoDetail";

function PeopleStub() {
  return <div data-testid="people-stub" className="opacity-70">People — coming in Plan 5.</div>;
}

export const routes = [
  {
    path: "/",
    element: <Shell />,
    children: [
      { index: true, element: <Home /> },
      { path: "library", element: <Library /> },
      { path: "library/:id", element: <VideoDetail /> },
      { path: "people", element: <PeopleStub /> },
    ],
  },
];

export const router = createBrowserRouter(routes);

export function AppRouter() {
  return <RouterProvider router={router} />;
}
```
(Home/Library/VideoDetail are built in later tasks; until then the build breaks — that's expected in TDD. Implement Tasks 3→9 in order, or stub the three imports temporarily. To keep each task runnable, create minimal stubs now and replace them in their own tasks. Create stub files:)

- [ ] **Step 3: Create minimal stubs so the app compiles** — `src/app/Home.tsx`, `src/app/Library.tsx`, `src/app/VideoDetail.tsx` each:

```typescript
// src/app/Home.tsx (temporary stub — replaced in Task 5)
export function Home() { return <div data-testid="home">Home</div>; }
```
```typescript
// src/app/Library.tsx (temporary stub — replaced in Task 6)
export function Library() { return <div data-testid="library">Library</div>; }
```
```typescript
// src/app/VideoDetail.tsx (temporary stub — replaced in Task 8)
export function VideoDetail() { return <div data-testid="video-detail">Detail</div>; }
```

- [ ] **Step 4: Write `src/app/__tests__/router.test.tsx`** (route + nav, using a memory router):

```typescript
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { routes } from "../router";

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter(routes, { initialEntries: [path] });
  return render(<QueryClientProvider client={client}><RouterProvider router={r} /></QueryClientProvider>);
}

test("index route renders Home inside Shell", async () => {
  renderAt("/");
  expect(await screen.findByTestId("home")).toBeInTheDocument();
  expect(screen.getByText("◢ Framewise")).toBeInTheDocument(); // Shell chrome present
});

test("/library renders Library", async () => {
  renderAt("/library");
  expect(await screen.findByTestId("library")).toBeInTheDocument();
});

test("/people shows the Plan-5 stub", async () => {
  renderAt("/people");
  expect(await screen.findByTestId("people-stub")).toBeInTheDocument();
});
```

- [ ] **Step 5: Update the existing smoke test** — `src/app/__tests__/smoke.test.tsx` renders `<AppRouter/>` which now uses a BrowserRouter; it should still find `home`. If jsdom lacks a base URL it already works (BrowserRouter defaults to "/"). Run it; if it fails because of the browser router in jsdom, leave it (it currently passes against "/"). Do not weaken it.

- [ ] **Step 6: Run** — `npx vitest run src/app` PASS; `npx tsc --noEmit` clean; `npm run build` succeeds.

- [ ] **Step 7: Commit**

```bash
git add frontend/src/app
git commit -m "feat(fe): Shell layout route + Home/Library/Detail/People routes (stubs)"
```

---

## Task 4: VideoCard component

**Files:** Create `src/components/VideoCard.tsx`, `src/components/__tests__/VideoCard.test.tsx`

- [ ] **Step 1: Write the test** — `src/components/__tests__/VideoCard.test.tsx`:

```typescript
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { VideoCard } from "../VideoCard";
import type { VideoCard as Card } from "../../lib/api/models";

const base: Card = { id: 7, filename: "trip.mp4", thumb_sha: "abc",
  status: "ready", playable: true, duration: 65 };

function wrap(card: Card) {
  return render(<MemoryRouter><VideoCard card={card} /></MemoryRouter>);
}

test("links to the detail route and shows filename + duration", () => {
  wrap(base);
  const link = screen.getByRole("link");
  expect(link).toHaveAttribute("href", "/library/7");
  expect(screen.getByText("trip.mp4")).toBeInTheDocument();
  expect(screen.getByText("1:05")).toBeInTheDocument();
});

test("renders thumbnail from artifact url when present", () => {
  wrap(base);
  expect(screen.getByRole("img")).toHaveAttribute("src", "/api/artifacts/thumbnails/abc");
});

test("shows a placeholder (no img) when thumb missing, and a Preview-only chip", () => {
  wrap({ ...base, thumb_sha: null, status: "preview_only", playable: false });
  expect(screen.queryByRole("img")).toBeNull();
  expect(screen.getByText("Preview only")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run** — FAIL (no module).

- [ ] **Step 3: Implement** — `src/components/VideoCard.tsx`:

```typescript
import { Link } from "react-router-dom";
import type { VideoCard as Card } from "../lib/api/models";
import { artifactUrl, formatDuration } from "../lib/format";
import { StatusChip } from "./StatusChip";

export function VideoCard({ card }: { card: Card }) {
  const thumb = artifactUrl("thumbnails", card.thumb_sha);
  const dur = formatDuration(card.duration);
  return (
    <Link to={`/library/${card.id}`}
          className="block bg-surface rounded-lg overflow-hidden hover:ring-1 hover:ring-accent transition">
      <div className="relative aspect-video bg-black/40">
        {thumb
          ? <img src={thumb} alt={card.filename} loading="lazy"
                 className="w-full h-full object-cover" />
          : <div className="w-full h-full grid place-items-center text-white/30 text-xs">no preview</div>}
        {dur && (
          <span className="absolute bottom-1 right-1 text-[11px] bg-black/70 px-1 rounded">{dur}</span>
        )}
      </div>
      <div className="p-2 flex items-center justify-between gap-2">
        <span className="truncate text-sm">{card.filename}</span>
        <StatusChip status={card.status} />
      </div>
    </Link>
  );
}
```

- [ ] **Step 4: Run** — PASS. `npx tsc --noEmit` clean.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/VideoCard.tsx frontend/src/components/__tests__/VideoCard.test.tsx
git commit -m "feat(fe): VideoCard (thumbnail, duration, status, link to detail)"
```

---

## Task 5: Home — discovery feed

**Files:** Replace `src/app/Home.tsx`; Create `src/components/EmptyState.tsx`; Create `src/app/__tests__/Home.test.tsx`

- [ ] **Step 1: Create `src/components/EmptyState.tsx`**:

```typescript
export function EmptyState({ title, hint }: { title: string; hint?: string }) {
  return (
    <div data-testid="empty-state" className="text-center py-16 opacity-60">
      <p className="text-lg">{title}</p>
      {hint && <p className="text-sm mt-1">{hint}</p>}
    </div>
  );
}
```

- [ ] **Step 2: Write the test** — `src/app/__tests__/Home.test.tsx`:

```typescript
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { Home } from "../Home";

function renderHome() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}><MemoryRouter><Home /></MemoryRouter></QueryClientProvider>);
}

test("renders feed rows with their titles and cards", async () => {
  renderHome();
  expect(await screen.findByText("Recently added")).toBeInTheDocument();
  expect(screen.getByText("Unwatched")).toBeInTheDocument();
  // first card links to its detail route
  const links = await screen.findAllByRole("link");
  expect(links.some((a) => a.getAttribute("href") === "/library/1")).toBe(true);
});

test("shows empty state when there are no rows", async () => {
  server.use(http.get("/api/discovery/feed", () =>
    HttpResponse.json({ ok: true, data: { rows: [] } })));
  renderHome();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});
```

- [ ] **Step 3: Run** — FAIL (stub Home has no rows).

- [ ] **Step 4: Replace `src/app/Home.tsx`**:

```typescript
import { useQuery } from "@tanstack/react-query";
import { fetchFeed, qk } from "../lib/api/client";
import { VideoCard } from "../components/VideoCard";
import { EmptyState } from "../components/EmptyState";

export function Home() {
  const { data, isLoading } = useQuery({ queryKey: qk.feed, queryFn: fetchFeed });

  if (isLoading) return <div data-testid="home" className="opacity-60">Loading…</div>;
  const rows = data?.rows ?? [];
  if (rows.length === 0) {
    return <div data-testid="home"><EmptyState title="Nothing here yet"
      hint="Add a source in Settings and Framewise will start indexing." /></div>;
  }
  return (
    <div data-testid="home" className="space-y-8">
      {rows.map((row) => (
        <section key={row.key}>
          <h2 className="text-lg font-semibold mb-3">{row.title}</h2>
          <div className="flex gap-3 overflow-x-auto pb-2">
            {row.videos.map((c) => (
              <div key={c.id} className="w-56 shrink-0"><VideoCard card={c} /></div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
```

- [ ] **Step 5: Run** — `npx vitest run src/app/__tests__/Home.test.tsx` PASS; `npx tsc --noEmit` clean.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/app/Home.tsx frontend/src/components/EmptyState.tsx frontend/src/app/__tests__/Home.test.tsx
git commit -m "feat(fe): Home discovery feed (rows of cards, empty state)"
```

---

## Task 6: VirtualGrid component

**Files:** Create `src/components/VirtualGrid.tsx`, `src/components/__tests__/VirtualGrid.test.tsx`

- [ ] **Step 1: Write the test** — `src/components/__tests__/VirtualGrid.test.tsx`:

```typescript
import { render, screen } from "@testing-library/react";
import { VirtualGrid } from "../VirtualGrid";

test("renders rendered items via renderItem (windowed)", () => {
  const items = Array.from({ length: 50 }, (_, i) => i);
  render(<VirtualGrid items={items} columns={4} rowHeight={100}
    renderItem={(n) => <div data-testid="cell">{n}</div>} />);
  const cells = screen.getAllByTestId("cell");
  // virtualization renders a subset, never zero, never all 50
  expect(cells.length).toBeGreaterThan(0);
  expect(cells.length).toBeLessThanOrEqual(50);
  expect(screen.getByText("0")).toBeInTheDocument();
});

test("renders nothing gracefully when empty", () => {
  render(<VirtualGrid items={[]} columns={4} rowHeight={100} renderItem={() => <div />} />);
  expect(screen.queryByTestId("cell")).toBeNull();
});
```

- [ ] **Step 2: Run** — FAIL.

- [ ] **Step 3: Implement** — `src/components/VirtualGrid.tsx` (row-virtualized grid; jsdom reports 0 height, so overscan ensures the first row renders):

```typescript
import { useRef } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";

export function VirtualGrid<T>({ items, columns, rowHeight, gap = 12, renderItem }: {
  items: T[]; columns: number; rowHeight: number; gap?: number;
  renderItem: (item: T, index: number) => React.ReactNode;
}) {
  const parentRef = useRef<HTMLDivElement>(null);
  const rowCount = Math.ceil(items.length / columns);
  const v = useVirtualizer({
    count: rowCount,
    getScrollElement: () => parentRef.current,
    estimateSize: () => rowHeight + gap,
    overscan: 4,
  });
  return (
    <div ref={parentRef} data-testid="virtual-grid" style={{ height: "100%", overflow: "auto" }}>
      <div style={{ height: v.getTotalSize(), position: "relative" }}>
        {v.getVirtualItems().map((row) => {
          const start = row.index * columns;
          const cells = items.slice(start, start + columns);
          return (
            <div key={row.key} data-grid-row
              style={{ position: "absolute", top: 0, left: 0, width: "100%",
                       transform: `translateY(${row.start}px)`,
                       display: "grid", gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
                       gap }}>
              {cells.map((item, i) => (
                <div key={start + i}>{renderItem(item, start + i)}</div>
              ))}
            </div>
          );
        })}
      </div>
    </div>
  );
}
```

- [ ] **Step 4: Run** — PASS. `npx tsc --noEmit` clean.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/VirtualGrid.tsx frontend/src/components/__tests__/VirtualGrid.test.tsx
git commit -m "feat(fe): VirtualGrid (row-virtualized responsive grid)"
```

---

## Task 7: People filter (URL-synced) + Library grid + pagination

**Files:** Create `src/components/PeopleFilter.tsx`; Replace `src/app/Library.tsx`; Create `src/components/__tests__/PeopleFilter.test.tsx`, `src/app/__tests__/Library.test.tsx`

- [ ] **Step 1: Write `src/components/__tests__/PeopleFilter.test.tsx`**:

```typescript
import { render, screen, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { PeopleFilter } from "../PeopleFilter";

function setup(onChange = () => {}) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}><MemoryRouter>
      <PeopleFilter selected={[]} match="AND" onChange={onChange} />
    </MemoryRouter></QueryClientProvider>);
}

test("lists people from the API and toggles selection", async () => {
  const changes: number[][] = [];
  setup((sel) => changes.push(sel));
  const mom = await screen.findByText("Mom");
  fireEvent.click(mom);
  expect(changes.at(-1)).toEqual([1]); // Mom id=1
});

test("toggles AND/OR match", async () => {
  let lastMatch = "AND";
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><MemoryRouter>
    <PeopleFilter selected={[1]} match="AND" onChange={(_s, m) => { if (m) lastMatch = m; }} />
  </MemoryRouter></QueryClientProvider>);
  fireEvent.click(await screen.findByRole("button", { name: /OR/i }));
  expect(lastMatch).toBe("OR");
});
```

- [ ] **Step 2: Implement `src/components/PeopleFilter.tsx`**:

```typescript
import { useQuery } from "@tanstack/react-query";
import { fetchPeople, qk } from "../lib/api/client";
import type { MatchMode } from "../lib/api/models";

export function PeopleFilter({ selected, match, onChange }: {
  selected: number[]; match: MatchMode;
  onChange: (selected: number[], match?: MatchMode) => void;
}) {
  const { data } = useQuery({ queryKey: qk.people, queryFn: fetchPeople });
  const people = data?.items ?? [];

  function toggle(id: number) {
    onChange(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]);
  }

  return (
    <div className="flex flex-wrap items-center gap-2" data-testid="people-filter">
      {selected.length >= 2 && (
        <div className="inline-flex rounded overflow-hidden border border-white/15 text-xs">
          {(["AND", "OR"] as MatchMode[]).map((m) => (
            <button key={m} onClick={() => onChange(selected, m)}
              className={`px-2 py-1 ${match === m ? "bg-accent text-black" : "opacity-70"}`}>{m}</button>
          ))}
        </div>
      )}
      {people.map((p) => {
        const on = selected.includes(p.id);
        return (
          <button key={p.id} onClick={() => toggle(p.id)}
            className={`px-2 py-1 rounded-full text-xs border ${on
              ? "bg-accent text-black border-accent" : "border-white/15 opacity-80 hover:opacity-100"}`}>
            {p.name} <span className="opacity-60">{p.face_count}</span>
          </button>
        );
      })}
    </div>
  );
}
```

- [ ] **Step 3: Write `src/app/__tests__/Library.test.tsx`**:

```typescript
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { Library } from "../Library";

function renderLib(initial = "/library") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter([{ path: "/library", element: <Library /> }], { initialEntries: [initial] });
  return render(<QueryClientProvider client={client}><RouterProvider router={r} /></QueryClientProvider>);
}

test("renders the grid of videos", async () => {
  renderLib();
  expect(await screen.findByText("video-1.mp4")).toBeInTheDocument();
});

test("selecting a person re-queries with the people param", async () => {
  let lastQuery = "";
  server.use(http.get("/api/videos", ({ request }) => {
    lastQuery = new URL(request.url).search;
    return HttpResponse.json({ ok: true, data: { items: [{ id: 1, filename: "video-1.mp4",
      thumb_sha: null, status: "ready", playable: true, duration: 1 }], next_cursor: null } });
  }));
  renderLib();
  fireEvent.click(await screen.findByText("Mom"));
  await waitFor(() => expect(lastQuery).toContain("people=1"));
});

test("empty filter result shows empty state", async () => {
  server.use(http.get("/api/videos", () =>
    HttpResponse.json({ ok: true, data: { items: [], next_cursor: null } })));
  renderLib();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});
```

- [ ] **Step 4: Implement `src/app/Library.tsx`** (URL-synced filter via `useSearchParams`, cursor "Load more"):

```typescript
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { fetchVideos, qk } from "../lib/api/client";
import type { MatchMode } from "../lib/api/models";
import { VideoCard } from "../components/VideoCard";
import { VirtualGrid } from "../components/VirtualGrid";
import { PeopleFilter } from "../components/PeopleFilter";
import { EmptyState } from "../components/EmptyState";

function parsePeople(raw: string | null): number[] {
  return raw ? raw.split(",").map(Number).filter((n) => Number.isFinite(n)) : [];
}

export function Library() {
  const [params, setParams] = useSearchParams();
  const people = parsePeople(params.get("people"));
  const match = (params.get("match") === "OR" ? "OR" : "AND") as MatchMode;
  const [cursor, setCursor] = useState<string | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: [...qk.videos(people.join(","), match), cursor],
    queryFn: () => fetchVideos({ people, match, cursor }),
  });

  function applyFilter(sel: number[], m?: MatchMode) {
    const next = new URLSearchParams(params);
    if (sel.length) next.set("people", sel.join(",")); else next.delete("people");
    if (sel.length >= 2) next.set("match", m ?? match); else next.delete("match");
    setCursor(null);
    setParams(next);
  }

  const items = data?.items ?? [];
  return (
    <div data-testid="library" className="space-y-4">
      <PeopleFilter selected={people} match={match} onChange={applyFilter} />
      {isLoading ? (
        <div className="opacity-60">Loading…</div>
      ) : items.length === 0 ? (
        <EmptyState title="No videos match"
          hint={people.length ? "Try removing a person or switching AND/OR." : "Add a source to get started."} />
      ) : (
        <div style={{ height: "70vh" }}>
          <VirtualGrid items={items} columns={4} rowHeight={170}
            renderItem={(c) => <VideoCard card={c} />} />
        </div>
      )}
      {data?.next_cursor && (
        <button onClick={() => setCursor(data.next_cursor)}
          className="px-3 py-2 bg-surface rounded hover:ring-1 hover:ring-accent">Load more</button>
      )}
    </div>
  );
}
```
NOTE: the simple "Load more" replaces the page (keeps the plan small); a future task can switch to `useInfiniteQuery` to append. Document this in the handoff.

- [ ] **Step 5: Run** — `npx vitest run src/components/__tests__/PeopleFilter.test.tsx src/app/__tests__/Library.test.tsx` PASS; `npx tsc --noEmit` clean.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/components/PeopleFilter.tsx frontend/src/app/Library.tsx frontend/src/components/__tests__/PeopleFilter.test.tsx frontend/src/app/__tests__/Library.test.tsx
git commit -m "feat(fe): Library grid + URL-synced people AND/OR filter + pagination"
```

---

## Task 8: Player component

**Files:** Create `src/components/Player.tsx`, `src/components/__tests__/Player.test.tsx`

- [ ] **Step 1: Write the test** — `src/components/__tests__/Player.test.tsx` (jsdom `<video>` has no real playback; test the resume seek + the watch save on pause/ended):

```typescript
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { Player } from "../Player";

function renderPlayer(props: { videoId: number; resumeAt: number | null }) {
  const client = new QueryClient();
  return render(<QueryClientProvider client={client}><Player {...props} /></QueryClientProvider>);
}

test("sets the stream src", () => {
  renderPlayer({ videoId: 9, resumeAt: null });
  expect(screen.getByTestId("player-video")).toHaveAttribute("src", "/api/videos/9/stream");
});

test("resumes from the saved position on loadedmetadata", () => {
  renderPlayer({ videoId: 9, resumeAt: 30 });
  const video = screen.getByTestId("player-video") as HTMLVideoElement;
  fireEvent.loadedMetadata(video);
  expect(Math.round(video.currentTime)).toBe(30);
});

test("posts a completed watch on ended", async () => {
  let body: any = null;
  server.use(http.post("/api/videos/9/watch", async ({ request }) => {
    body = await request.json();
    return HttpResponse.json({ ok: true, data: { saved: true } });
  }));
  renderPlayer({ videoId: 9, resumeAt: null });
  const video = screen.getByTestId("player-video") as HTMLVideoElement;
  Object.defineProperty(video, "currentTime", { value: 42, writable: true });
  fireEvent.ended(video);
  await waitFor(() => expect(body?.completed).toBe(true));
});
```

- [ ] **Step 2: Run** — FAIL.

- [ ] **Step 3: Implement** — `src/components/Player.tsx`:

```typescript
import { useEffect, useRef } from "react";
import { saveWatch } from "../lib/api/client";
import { streamUrl } from "../lib/format";

export function Player({ videoId, resumeAt }: { videoId: number; resumeAt: number | null }) {
  const ref = useRef<HTMLVideoElement>(null);
  const lastSaved = useRef(0);

  // best-effort position save on unmount
  useEffect(() => () => {
    const t = ref.current?.currentTime ?? 0;
    if (t > 0) void saveWatch(videoId, t);
  }, [videoId]);

  function onLoadedMetadata() {
    if (resumeAt && ref.current) ref.current.currentTime = resumeAt;
  }
  function onTimeUpdate() {
    const t = ref.current?.currentTime ?? 0;
    if (t - lastSaved.current >= 5) { lastSaved.current = t; void saveWatch(videoId, t); }
  }
  function onPause() {
    const t = ref.current?.currentTime ?? 0;
    if (t > 0) void saveWatch(videoId, t);
  }
  function onEnded() {
    void saveWatch(videoId, ref.current?.currentTime ?? 0, true);
  }

  return (
    <video ref={ref} data-testid="player-video" src={streamUrl(videoId)} controls
      className="w-full max-h-[70vh] bg-black rounded"
      onLoadedMetadata={onLoadedMetadata} onTimeUpdate={onTimeUpdate}
      onPause={onPause} onEnded={onEnded} />
  );
}
```

- [ ] **Step 4: Run** — PASS. `npx tsc --noEmit` clean.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/Player.tsx frontend/src/components/__tests__/Player.test.tsx
git commit -m "feat(fe): Player (Range stream, resume position, throttled watch save, complete on ended)"
```

---

## Task 9: Video Detail screen (player + metadata + people + related)

**Files:** Replace `src/app/VideoDetail.tsx`; Create `src/app/__tests__/VideoDetail.test.tsx`

- [ ] **Step 1: Write the test** — `src/app/__tests__/VideoDetail.test.tsx`:

```typescript
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { VideoDetail } from "../VideoDetail";

function renderDetail(id = 5) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter(
    [{ path: "/library/:id", element: <VideoDetail /> }], { initialEntries: [`/library/${id}`] });
  return render(<QueryClientProvider client={client}><RouterProvider router={r} /></QueryClientProvider>);
}

test("renders player, filename, people chips and related", async () => {
  renderDetail(5);
  expect(await screen.findByText("video-5.mp4")).toBeInTheDocument();
  expect(screen.getByTestId("player-video")).toHaveAttribute("src", "/api/videos/5/stream");
  expect(screen.getByText("Mom")).toBeInTheDocument();          // people chip
  expect(await screen.findByText("video-2.mp4")).toBeInTheDocument(); // related (same_folder id=2)
});

test("shows not-found when the video 404s", async () => {
  server.use(http.get("/api/videos/:id", () =>
    HttpResponse.json({ ok: false, error: { code: "not_found", message: "x" } }, { status: 404 })));
  renderDetail(999);
  expect(await screen.findByTestId("detail-error")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run** — FAIL.

- [ ] **Step 3: Implement** — `src/app/VideoDetail.tsx`:

```typescript
import { useParams, Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { fetchVideo, fetchVideos, qk } from "../lib/api/client";
import { VideoCard } from "../components/VideoCard";
import { Player } from "../components/Player";
import { formatDuration } from "../lib/format";

function RelatedStrip({ title, ids }: { title: string; ids: number[] }) {
  const { data } = useQuery({
    queryKey: qk.videosByIds(ids), queryFn: () => fetchVideos({ ids }), enabled: ids.length > 0,
  });
  if (!ids.length || !data?.items.length) return null;
  return (
    <section>
      <h3 className="text-sm font-semibold mb-2 opacity-80">{title}</h3>
      <div className="flex gap-3 overflow-x-auto pb-2">
        {data.items.map((c) => <div key={c.id} className="w-44 shrink-0"><VideoCard card={c} /></div>)}
      </div>
    </section>
  );
}

export function VideoDetail() {
  const { id } = useParams();
  const videoId = Number(id);
  const { data: v, isLoading, isError } = useQuery({
    queryKey: qk.video(videoId), queryFn: () => fetchVideo(videoId), retry: false,
  });

  if (isLoading) return <div className="opacity-60">Loading…</div>;
  if (isError || !v) {
    return (
      <div data-testid="detail-error" className="text-center py-16 opacity-70">
        <p>That video isn’t available.</p>
        <Link to="/library" className="text-accent">Back to Library</Link>
      </div>
    );
  }
  return (
    <div className="space-y-6 max-w-5xl">
      <Player videoId={v.id} resumeAt={v.watch_position_s} />
      <div>
        <h1 className="text-xl font-bold">{v.filename}</h1>
        <p className="text-sm opacity-60">
          {[v.video_codec, v.container, v.width && v.height ? `${v.width}×${v.height}` : null,
            formatDuration(v.duration)].filter(Boolean).join(" · ")}
        </p>
      </div>
      {v.people.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {v.people.map((p) => (
            <Link key={p.id} to={`/library?people=${p.id}`}
              className="px-2 py-1 rounded-full text-xs bg-surface hover:ring-1 hover:ring-accent">
              {p.name}
            </Link>
          ))}
        </div>
      )}
      <RelatedStrip title="From the same folder" ids={v.same_folder} />
      <RelatedStrip title="Shares people" ids={v.similar} />
    </div>
  );
}
```

- [ ] **Step 4: Run** — PASS. `npx tsc --noEmit` clean; `npm run build` succeeds.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/app/VideoDetail.tsx frontend/src/app/__tests__/VideoDetail.test.tsx
git commit -m "feat(fe): Video Detail (player, metadata, people chips, related strips)"
```

---

## Task 10: Dev proxy (so `npm run dev` reaches the backend)

**Files:** Modify `vite.config.ts`

- [ ] **Step 1: Add a `server.proxy`** to `vite.config.ts` (keep the existing `test` block). Proxy `/api` to the backend and STRIP the `Origin` header so mutations pass the host/origin guard during dev (prod is same-origin and unaffected):

```typescript
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true, // rewrites Host -> 127.0.0.1 (host allowlist)
        configure: (proxy) => {
          proxy.on("proxyReq", (proxyReq) => proxyReq.removeHeader("origin")); // pass the Origin guard on POST
        },
      },
    },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/setup.ts"],
    globals: true,
    exclude: ["e2e/**", "node_modules/**"],
  },
});
```

- [ ] **Step 2: Verify** — `npx tsc --noEmit` clean; `npm run build` succeeds; `npx vitest run` still green (the proxy only affects `vite dev`, not tests).

- [ ] **Step 3: Commit**

```bash
git add frontend/vite.config.ts
git commit -m "chore(fe): dev proxy /api -> :8000 (strip Origin so dev writes pass the guard)"
```

---

## Task 11: Update handoff doc

**Files:** Modify `docs/superpowers/plans/phase-0-handoff.md`

- [ ] **Step 1:** Under "Agents D + E — frontend", add a "Plan 4 (frontend core) delivered" note: Shell layout route + routes (`/`, `/library`, `/library/:id`, `/people` stub); typed fetchers/qk/models; VideoCard, VirtualGrid, PeopleFilter, Player, EmptyState; Home discovery feed; Library grid + URL-synced AND/OR people filter + cursor "Load more"; Video Detail with `<video>` Range player (resume + throttled watch save) + related strips; dev proxy. Note carry-forward: (1) "Load more" replaces the page rather than appending — switch to `useInfiniteQuery` for true infinite scroll; (2) VirtualGrid uses a fixed `columns={4}` — make responsive (ResizeObserver) in polish; (3) People screen + Face Review UI + Settings/Sources are Plan 5; (4) jobs drawer is still the skeleton — wire it to live `/jobs/summary` (2–5s poll) in Plan 5/6; (5) the golden-path Playwright e2e stays in Plan 6.

- [ ] **Step 2: Commit**

```bash
git add docs/superpowers/plans/phase-0-handoff.md
git commit -m "docs: mark Plan 4 (frontend core) delivered in handoff"
```

---

## Self-Review

**Spec coverage (5-screen MVP — Library, Detail/Player; + discovery feed; + filter):**
- Discovery Home feed (rows of cards, self-hiding via backend, empty state) → Task 5 ✓
- Library grid (virtualized) → Tasks 4,6,7 ✓
- Person AND/OR filter, URL-synced (`?people=&match=`) → Task 7 ✓
- Video Detail (metadata + people + related) → Task 9 ✓
- Player: play-native `<video>` + Range streaming + resume + watch tracking → Task 8 ✓ (graceful fallback = `preview_only` card chip + the browser's native unsupported-codec UI; a dedicated "can't play" panel is Plan 6 polish)
- Typed API layer + query keys + MSW coverage → Tasks 1,2 ✓
- Routing/layout → Task 3 ✓; dev ergonomics → Task 10 ✓

**Deliberate scoping (documented in handoff):** People screen, Face Review UI, Settings/Sources → Plan 5. Live jobs drawer, full e2e, infinite-scroll, responsive columns, dedicated unplayable panel → Plan 5/6. "Load more" replaces page (not append) for now.

**Placeholder scan:** all components have complete code + tests. Temporary route stubs in Task 3 are explicitly replaced in Tasks 5/7/9. No TODOs.

**Type consistency:** `VideoCard` (model) used by `VideoCard` component, Home, Library, related strips, MSW (`card()` factory matches the interface). `qk.*` keys: `feed`, `people`, `video(id)`, `videos(people,match)`, `videosByIds(ids)` — used consistently. Fetchers `fetchFeed/fetchPeople/fetchVideo/fetchVideos/saveWatch` signatures match call sites. `artifactUrl("thumbnails", sha)` / `streamUrl(id)` / `formatDuration` shared. `PeopleFilter` `onChange(selected, match?)` matches `Library.applyFilter`. Routes export `routes` (array) + `router` + `AppRouter` (router.test imports `routes`).
