# Processing Page Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the `/processing` page with two switchable views — a dense List and a thumbnail-forward Grid — using flat source dividers (no card-in-card) and a numbered, URL-driven pager instead of one long scroll.

**Architecture:** Frontend-only. Extract pure progress helpers into `lib/progress.ts`, add a `useProcessingView` hook (localStorage-persisted view), a `ProcessingViewToggle`, a flat `SourceSection`, and two video cards (`VideoProgressRow`, `VideoProgressPoster`). `Processing.tsx` flattens the streamed snapshot, slices it to the current page (client-side, `?page=` URL), groups the slice by source, and renders. The old `SourceProgressCard` + `VideoProgressCard` are removed. The existing `Pagination` component is reused unchanged.

**Tech Stack:** React + TypeScript, Tailwind v4 (`@theme`), TanStack Query (existing `useProgressStream`), react-router-dom (`useSearchParams`), Vitest + Testing Library + MSW, lucide-react icons.

**Spec:** `docs/superpowers/specs/2026-06-14-processing-page-redesign-design.md`

---

## File Structure

| File | Responsibility |
| --- | --- |
| `frontend/src/index.css` | **Modify** — add `--warning` token + `.fw-run-fill` flow animation + reduced-motion guard. |
| `frontend/src/lib/pagination.ts` | **Modify** — add `pageCount` + `pageSlice` next to existing `pageRange`. |
| `frontend/src/lib/progress.ts` | **Create** — pure helpers: `videoState`, `statusLabel`, `progressPercent`, `visibleSteps`, `stateTextClass`, labels, `shortDuration`, `formatEta`. |
| `frontend/src/hooks/useProcessingView.ts` | **Create** — `[view, setView]` persisted in localStorage, default `"list"`. |
| `frontend/src/components/ProcessingViewToggle.tsx` | **Create** — segmented List/Grid control. |
| `frontend/src/components/VideoProgressRow.tsx` | **Create** — List-view row. |
| `frontend/src/components/VideoProgressPoster.tsx` | **Create** — Grid-view poster card. |
| `frontend/src/components/SourceSection.tsx` | **Create** — flat source divider + list/grid body for a passed video subset. |
| `frontend/src/app/Processing.tsx` | **Modify (rewrite)** — header + toggle + overall bar + flatten/paginate/group + pager. |
| `frontend/src/components/SourceProgressCard.tsx` | **Remove.** |
| `frontend/src/components/VideoProgressCard.tsx` | **Remove.** |

All commands below run from `frontend/` unless noted. Run a single test file with `npx vitest run <path>`.

---

## Task 1: Theme tokens + running-fill animation

**Files:**
- Modify: `frontend/src/index.css`

This is CSS; verification is the production build + grep of the compiled output (no unit test).

- [ ] **Step 1: Add the `--color-warning` mapping**

In the `@theme inline { … }` block, add the warning color right after the existing success line:

```css
  --color-success: var(--success);
  --color-warning: var(--warning);
```

- [ ] **Step 2: Add the `--warning` value**

In the `:root { … }` shadcn-mapping block, add it right after the existing `--success` line:

```css
  --success: #22c55e;
  --warning: #fbbf24;
```

- [ ] **Step 3: Add the running-fill component class + flow keyframes**

Find the existing blink block near the bottom:

```css
/* Hard on/off blink (vs. the softer animate-pulse) — marks the active step. */
@keyframes fw-blink { 0%, 50% { opacity: 1; } 50%, 100% { opacity: 0.25; } }
```

Immediately **after** it, add:

```css
/* Flowing green stripe for the List view's active progress track. */
@layer components {
  .fw-run-fill {
    background: repeating-linear-gradient(
      90deg,
      var(--success), var(--success) 9px,
      color-mix(in srgb, var(--success) 45%, transparent) 9px,
      color-mix(in srgb, var(--success) 45%, transparent) 18px
    );
    background-size: 32px 100%;
    animation: fw-flow 1s linear infinite;
  }
}
@keyframes fw-flow { to { background-position: 32px 0; } }
```

- [ ] **Step 4: Disable the flow under reduced motion**

In the existing `@media (prefers-reduced-motion: reduce) { … }` block, add the `.fw-run-fill` line alongside the existing ones:

```css
@media (prefers-reduced-motion: reduce) {
  .fw-rise { animation: none; }
  .animate-blink { animation: none; }
  .fw-run-fill { animation: none; }
  * { transition: none !important; }
}
```

- [ ] **Step 5: Build and verify the utilities compiled**

Run: `npx vite build >/dev/null 2>&1 && grep -o "fw-run-fill[^}]*}\|fw-flow[^}]*}\|--warning:[^;]*;" dist/assets/index-*.css | head`
Expected: lines showing `.fw-run-fill{…}`, the `@keyframes fw-flow` rule, and `--warning:#fbbf24;`.

- [ ] **Step 6: Commit**

```bash
git add src/index.css
git commit -m "feat(web): add warning token and running-fill flow animation"
```

---

## Task 2: Pagination math helpers

**Files:**
- Modify: `frontend/src/lib/pagination.ts`
- Test: `frontend/src/lib/__tests__/pagination.test.ts`

Note: the existing `pageRange` test lives at `frontend/src/components/__tests__/Pagination.test.tsx`. Put the new pure-helper tests in a co-located `lib/__tests__/pagination.test.ts`.

- [ ] **Step 1: Write the failing test**

Create `frontend/src/lib/__tests__/pagination.test.ts`:

```ts
import { describe, expect, test } from "vitest";
import { pageCount, pageSlice } from "../pagination";

describe("pageCount", () => {
  test("rounds up partial pages", () => {
    expect(pageCount(30, 24)).toBe(2);
    expect(pageCount(48, 24)).toBe(2);
    expect(pageCount(49, 24)).toBe(3);
  });
  test("empty input is one page", () => {
    expect(pageCount(0, 24)).toBe(1);
  });
});

describe("pageSlice", () => {
  const items = Array.from({ length: 30 }, (_, i) => i);
  test("returns the page-sized window", () => {
    expect(pageSlice(items, 1, 24)).toHaveLength(24);
    expect(pageSlice(items, 1, 24)[0]).toBe(0);
    expect(pageSlice(items, 2, 24)).toEqual(items.slice(24));
  });
  test("out-of-range page yields an empty slice", () => {
    expect(pageSlice(items, 99, 24)).toEqual([]);
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npx vitest run src/lib/__tests__/pagination.test.ts`
Expected: FAIL — `pageCount`/`pageSlice` are not exported.

- [ ] **Step 3: Implement the helpers**

Append to `frontend/src/lib/pagination.ts`:

```ts
/** Total numbered pages for `total` items at `size` per page (minimum 1). */
export function pageCount(total: number, size: number): number {
  return Math.max(1, Math.ceil(total / size));
}

/** The `page`-th window (1-based) of `items` at `size` per page. */
export function pageSlice<T>(items: T[], page: number, size: number): T[] {
  const start = (page - 1) * size;
  return items.slice(start, start + size);
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `npx vitest run src/lib/__tests__/pagination.test.ts`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add src/lib/pagination.ts src/lib/__tests__/pagination.test.ts
git commit -m "feat(web): add pageCount and pageSlice helpers"
```

---

## Task 3: Shared progress helpers (`lib/progress.ts`)

**Files:**
- Create: `frontend/src/lib/progress.ts`
- Test: `frontend/src/lib/__tests__/progress.test.ts`

- [ ] **Step 1: Write the failing test**

Create `frontend/src/lib/__tests__/progress.test.ts`:

```ts
import { describe, expect, test } from "vitest";
import type { ProgressStep, ProgressVideo } from "../api/models";
import { progressPercent, statusLabel, videoState, visibleSteps } from "../progress";

function vid(over: Partial<ProgressVideo> & { steps: ProgressStep[] }): ProgressVideo {
  return {
    id: 1, filename: "a.mp4", valid: true, current_step: null, eta_seconds: 0,
    thumbnail_sha: null, container: "mp4", size: null, duration: null,
    width: null, height: null, ...over,
  };
}
const s = (name: ProgressStep["name"], state: ProgressStep["state"]): ProgressStep =>
  ({ name, state, duration_s: null });

test("CLUSTER is excluded from visible steps", () => {
  const v = vid({ steps: [s("PROBE", "done"), s("CLUSTER", "running")] });
  expect(visibleSteps(v).map((x) => x.name)).toEqual(["PROBE"]);
});

describe("videoState", () => {
  test("invalid wins when valid === false", () => {
    expect(videoState(vid({ valid: false, steps: [s("PROBE", "done")] }))).toBe("invalid");
  });
  test("failed when any visible step failed", () => {
    expect(videoState(vid({ steps: [s("PROBE", "done"), s("DETECT_FACES", "failed")] }))).toBe("failed");
  });
  test("running from current_step", () => {
    expect(videoState(vid({ current_step: "DETECT_FACES", steps: [s("PROBE", "done"), s("DETECT_FACES", "running")] }))).toBe("running");
  });
  test("done when all visible steps done (CLUSTER ignored)", () => {
    expect(videoState(vid({ steps: [s("PROBE", "done"), s("DETECT_FACES", "done"), s("CLUSTER", "running")] }))).toBe("done");
  });
  test("pending otherwise", () => {
    expect(videoState(vid({ steps: [s("PROBE", "pending")] }))).toBe("pending");
  });
});

describe("statusLabel", () => {
  test("names the current running step", () => {
    expect(statusLabel(vid({ current_step: "SAMPLE_FRAMES", steps: [s("SAMPLE_FRAMES", "running")] }))).toBe("Sampling frames");
  });
  test("terminal labels", () => {
    expect(statusLabel(vid({ valid: false, steps: [s("PROBE", "done")] }))).toBe("Invalid");
    expect(statusLabel(vid({ steps: [s("PROBE", "pending")] }))).toBe("Queued");
  });
});

describe("progressPercent", () => {
  test("fraction of done visible steps", () => {
    expect(progressPercent(vid({ current_step: "DETECT_FACES", steps: [s("PROBE", "done"), s("DETECT_FACES", "running")] }))).toBe(50);
  });
  test("done is 100, pending is 0", () => {
    expect(progressPercent(vid({ steps: [s("PROBE", "done"), s("DETECT_FACES", "done")] }))).toBe(100);
    expect(progressPercent(vid({ steps: [s("PROBE", "pending")] }))).toBe(0);
  });
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npx vitest run src/lib/__tests__/progress.test.ts`
Expected: FAIL — cannot resolve `../progress`.

- [ ] **Step 3: Implement `lib/progress.ts`**

Create `frontend/src/lib/progress.ts`:

```ts
import type { ProgressStep, ProgressVideo } from "./api/models";

export type VideoState = "running" | "done" | "pending" | "failed" | "invalid";

/** Short labels for the per-step UI (CLUSTER kept for type completeness). */
export const STEP_LABELS: Record<ProgressStep["name"], string> = {
  PROBE: "Probe",
  THUMBNAIL: "Thumbnail",
  SAMPLE_FRAMES: "Frames",
  DETECT_FACES: "Detect",
  CLUSTER: "Cluster",
};

/** Present-tense verb shown in the status line while a step runs. */
export const STEP_VERB: Record<ProgressStep["name"], string> = {
  PROBE: "Probing",
  THUMBNAIL: "Thumbnailing",
  SAMPLE_FRAMES: "Sampling frames",
  DETECT_FACES: "Detecting faces",
  CLUSTER: "Clustering",
};

/** CLUSTER is a sub-second bookkeeping pass — hidden from the Processing UI. */
export const HIDDEN_STEPS: ReadonlySet<ProgressStep["name"]> = new Set(["CLUSTER"]);

export function visibleSteps(v: ProgressVideo): ProgressStep[] {
  return v.steps.filter((s) => !HIDDEN_STEPS.has(s.name));
}

/** Collapse a video's steps into a single overall state. Priority order. */
export function videoState(v: ProgressVideo): VideoState {
  if (v.valid === false) return "invalid";
  const steps = visibleSteps(v);
  if (steps.some((s) => s.state === "failed")) return "failed";
  const current = v.current_step as ProgressStep["name"] | null;
  const runningCurrent = !!current && !HIDDEN_STEPS.has(current);
  if (runningCurrent || steps.some((s) => s.state === "running")) return "running";
  if (steps.length > 0 && steps.every((s) => s.state === "done")) return "done";
  return "pending";
}

/** Plain-English status: the running step verb, or a terminal word. */
export function statusLabel(v: ProgressVideo): string {
  switch (videoState(v)) {
    case "invalid": return "Invalid";
    case "failed": return "Failed";
    case "done": return "Done";
    case "pending": return "Queued";
    default: {
      const current = v.current_step as ProgressStep["name"] | null;
      return current ? STEP_VERB[current] : "Working";
    }
  }
}

/** 0–100 fill for the single progress track. */
export function progressPercent(v: ProgressVideo): number {
  const steps = visibleSteps(v);
  const total = steps.length;
  if (total === 0) return 0;
  switch (videoState(v)) {
    case "done": return 100;
    case "pending":
    case "invalid": return 0;
    default: {
      const done = steps.filter((s) => s.state === "done").length;
      return Math.round((100 * done) / total);
    }
  }
}

/** Tailwind text-color class per state. */
export function stateTextClass(st: VideoState): string {
  switch (st) {
    case "running": return "text-success";
    case "done": return "text-primary";
    case "failed": return "text-destructive";
    case "invalid": return "text-warning";
    default: return "text-muted-foreground";
  }
}

/** seconds -> "Xs" / "Xm Ys"; null/NaN/negative -> "". */
export function shortDuration(s: number | null | undefined): string {
  if (s == null || Number.isNaN(s) || s < 0) return "";
  if (s < 60) return `${Math.round(s)}s`;
  const m = Math.floor(s / 60);
  const sec = Math.round(s % 60);
  return sec > 0 ? `${m}m ${sec}s` : `${m}m`;
}

/** seconds -> "~Xs" / "~Xm Ys"; empty when not a positive duration. */
export function formatEta(s: number | null | undefined): string {
  const d = shortDuration(s);
  return d ? `~${d}` : "";
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `npx vitest run src/lib/__tests__/progress.test.ts`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/lib/progress.ts src/lib/__tests__/progress.test.ts
git commit -m "feat(web): extract shared progress helpers (state, label, percent)"
```

---

## Task 4: `useProcessingView` hook

**Files:**
- Create: `frontend/src/hooks/useProcessingView.ts`
- Test: `frontend/src/hooks/__tests__/useProcessingView.test.ts`

- [ ] **Step 1: Write the failing test**

Create `frontend/src/hooks/__tests__/useProcessingView.test.ts`:

```ts
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, test } from "vitest";
import { useProcessingView } from "../useProcessingView";

beforeEach(() => localStorage.clear());
afterEach(() => localStorage.clear());

test("defaults to list when nothing stored", () => {
  const { result } = renderHook(() => useProcessingView());
  expect(result.current[0]).toBe("list");
});

test("reads a stored grid preference", () => {
  localStorage.setItem("framewise.processing.view", "grid");
  const { result } = renderHook(() => useProcessingView());
  expect(result.current[0]).toBe("grid");
});

test("ignores an invalid stored value", () => {
  localStorage.setItem("framewise.processing.view", "bogus");
  const { result } = renderHook(() => useProcessingView());
  expect(result.current[0]).toBe("list");
});

test("setView updates state and persists", () => {
  const { result } = renderHook(() => useProcessingView());
  act(() => result.current[1]("grid"));
  expect(result.current[0]).toBe("grid");
  expect(localStorage.getItem("framewise.processing.view")).toBe("grid");
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npx vitest run src/hooks/__tests__/useProcessingView.test.ts`
Expected: FAIL — cannot resolve `../useProcessingView`.

- [ ] **Step 3: Implement the hook**

Create `frontend/src/hooks/useProcessingView.ts`:

```ts
import { useCallback, useState } from "react";

export type ProcessingView = "list" | "grid";

const KEY = "framewise.processing.view";

function read(): ProcessingView {
  if (typeof window === "undefined") return "list";
  try {
    return window.localStorage.getItem(KEY) === "grid" ? "grid" : "list";
  } catch {
    return "list";
  }
}

/** View preference for the Processing page, persisted per browser. */
export function useProcessingView(): [ProcessingView, (v: ProcessingView) => void] {
  const [view, setViewState] = useState<ProcessingView>(read);
  const setView = useCallback((v: ProcessingView) => {
    setViewState(v);
    try {
      window.localStorage.setItem(KEY, v);
    } catch {
      /* ignore quota / disabled storage */
    }
  }, []);
  return [view, setView];
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `npx vitest run src/hooks/__tests__/useProcessingView.test.ts`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add src/hooks/useProcessingView.ts src/hooks/__tests__/useProcessingView.test.ts
git commit -m "feat(web): add persisted useProcessingView hook"
```

---

## Task 5: `ProcessingViewToggle`

**Files:**
- Create: `frontend/src/components/ProcessingViewToggle.tsx`
- Test: `frontend/src/components/__tests__/ProcessingViewToggle.test.tsx`

- [ ] **Step 1: Write the failing test**

Create `frontend/src/components/__tests__/ProcessingViewToggle.test.tsx`:

```tsx
import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { ProcessingViewToggle } from "../ProcessingViewToggle";

test("marks the active view with aria-pressed", () => {
  render(<ProcessingViewToggle value="list" onChange={() => {}} />);
  expect(screen.getByTestId("view-list")).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByTestId("view-grid")).toHaveAttribute("aria-pressed", "false");
});

test("clicking grid calls onChange with the other view", () => {
  const onChange = vi.fn();
  render(<ProcessingViewToggle value="list" onChange={onChange} />);
  fireEvent.click(screen.getByTestId("view-grid"));
  expect(onChange).toHaveBeenCalledWith("grid");
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npx vitest run src/components/__tests__/ProcessingViewToggle.test.tsx`
Expected: FAIL — cannot resolve `../ProcessingViewToggle`.

- [ ] **Step 3: Implement the component**

Create `frontend/src/components/ProcessingViewToggle.tsx`:

```tsx
import { LayoutGrid, List } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ProcessingView } from "../hooks/useProcessingView";

const OPTIONS = [
  { value: "list", Icon: List, label: "List" },
  { value: "grid", Icon: LayoutGrid, label: "Grid" },
] as const;

/** Segmented List/Grid control. Presentational — state is owned by the caller. */
export function ProcessingViewToggle({
  value,
  onChange,
}: {
  value: ProcessingView;
  onChange: (v: ProcessingView) => void;
}) {
  return (
    <div
      role="group"
      aria-label="View"
      data-testid="processing-view-toggle"
      className="inline-flex gap-0.5 rounded-[10px] border border-border bg-muted p-0.5"
    >
      {OPTIONS.map(({ value: v, Icon, label }) => (
        <button
          key={v}
          type="button"
          data-testid={`view-${v}`}
          aria-pressed={value === v}
          onClick={() => onChange(v)}
          className={cn(
            "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-semibold transition-colors",
            value === v
              ? "bg-primary text-primary-foreground"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          <Icon className="size-[15px]" />
          {label}
        </button>
      ))}
    </div>
  );
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `npx vitest run src/components/__tests__/ProcessingViewToggle.test.tsx`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add src/components/ProcessingViewToggle.tsx src/components/__tests__/ProcessingViewToggle.test.tsx
git commit -m "feat(web): add ProcessingViewToggle segmented control"
```

---

## Task 6: `VideoProgressRow` (List view)

**Files:**
- Create: `frontend/src/components/VideoProgressRow.tsx`
- Test: `frontend/src/components/__tests__/VideoProgressRow.test.tsx`

- [ ] **Step 1: Write the failing test**

Create `frontend/src/components/__tests__/VideoProgressRow.test.tsx`:

```tsx
import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import type { ProgressVideo } from "../../lib/api/models";
import { VideoProgressRow } from "../VideoProgressRow";

const base: ProgressVideo = {
  id: 1, filename: "clip.mp4", valid: true, current_step: "DETECT_FACES", eta_seconds: 21,
  thumbnail_sha: "sha1", container: "mp4", size: 1_100_000_000, duration: 740,
  width: 1920, height: 1080,
  steps: [{ name: "PROBE", state: "done", duration_s: 1 }, { name: "DETECT_FACES", state: "running", duration_s: null }],
};

test("renders filename, meta, running status and an animated fill", () => {
  const { container } = render(<VideoProgressRow video={base} />);
  expect(screen.getByText("clip.mp4")).toBeInTheDocument();
  expect(screen.getByText(/1080p/)).toBeInTheDocument();
  expect(screen.getByText("Detecting faces")).toBeInTheDocument();
  expect(screen.getByText("~21s")).toBeInTheDocument();
  expect(container.querySelector(".fw-run-fill")).not.toBeNull();
});

test("falls back to a placeholder when no thumbnail", () => {
  render(<VideoProgressRow video={{ ...base, thumbnail_sha: null }} />);
  expect(screen.queryByAltText("clip.mp4")).toBeNull();
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npx vitest run src/components/__tests__/VideoProgressRow.test.tsx`
Expected: FAIL — cannot resolve `../VideoProgressRow`.

- [ ] **Step 3: Implement the component**

Create `frontend/src/components/VideoProgressRow.tsx`:

```tsx
import type { ProgressVideo } from "../lib/api/models";
import { artifactUrl, formatBytes, formatContainer, formatDuration } from "../lib/format";
import { formatEta, progressPercent, statusLabel, stateTextClass, videoState } from "../lib/progress";

/** One video as a compact full-width row (List view). */
export function VideoProgressRow({ video: v }: { video: ProgressVideo }) {
  const thumb = artifactUrl("thumbnails", v.thumbnail_sha);
  const st = videoState(v);
  const pct = progressPercent(v);
  const showBar = st !== "pending" && st !== "invalid";
  const fillClass =
    st === "running" ? "fw-run-fill" : st === "failed" ? "bg-destructive" : "bg-primary";
  const meta = [
    formatContainer(v.filename, v.container),
    v.height != null ? `${v.height}p` : null,
    v.size != null ? formatBytes(v.size) : null,
    formatDuration(v.duration) || null,
  ].filter(Boolean) as string[];
  const right =
    st === "running" ? formatEta(v.eta_seconds)
    : st === "failed" ? "retry"
    : st === "done" ? "·" : "—";

  return (
    <div
      data-testid="progress-row"
      className="flex items-center gap-4 py-2.5 [&+&]:border-t [&+&]:border-border"
    >
      <div className="aspect-video w-14 shrink-0 overflow-hidden rounded-md bg-muted">
        {thumb ? (
          <img src={thumb} alt={v.filename} loading="lazy" className="h-full w-full object-cover" />
        ) : (
          <div className="grid h-full w-full place-items-center text-[11px] text-muted-foreground">—</div>
        )}
      </div>

      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium" title={v.filename}>{v.filename}</div>
        {meta.length > 0 && (
          <div className="mt-0.5 truncate text-[12px] text-muted-foreground">{meta.join(" · ")}</div>
        )}
      </div>

      <div className="hidden w-[220px] shrink-0 flex-col gap-1.5 sm:flex">
        <div className={`flex items-center gap-1.5 text-[12px] font-semibold ${stateTextClass(st)}`}>
          <span className={`h-1.5 w-1.5 rounded-full bg-current ${st === "running" ? "animate-blink" : ""}`} />
          {statusLabel(v)}
        </div>
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
          {showBar && <div className={`h-full rounded-full ${fillClass}`} style={{ width: `${pct}%` }} />}
        </div>
      </div>

      <div className={`hidden w-16 shrink-0 text-right text-[12px] tabular-nums sm:block ${st === "running" ? "text-success" : "text-muted-foreground"}`}>
        {right}
      </div>
    </div>
  );
}
```

Note: the status block uses `sm:flex` (and is `hidden` below `sm`). jsdom reports `getByText` regardless of responsive classes, so the tests still see "Detecting faces" / "~21s".

- [ ] **Step 4: Run test to verify it passes**

Run: `npx vitest run src/components/__tests__/VideoProgressRow.test.tsx`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add src/components/VideoProgressRow.tsx src/components/__tests__/VideoProgressRow.test.tsx
git commit -m "feat(web): add VideoProgressRow (List view)"
```

---

## Task 7: `VideoProgressPoster` (Grid view)

**Files:**
- Create: `frontend/src/components/VideoProgressPoster.tsx`
- Test: `frontend/src/components/__tests__/VideoProgressPoster.test.tsx`

- [ ] **Step 1: Write the failing test**

Create `frontend/src/components/__tests__/VideoProgressPoster.test.tsx`:

```tsx
import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import type { ProgressVideo } from "../../lib/api/models";
import { VideoProgressPoster } from "../VideoProgressPoster";

const base: ProgressVideo = {
  id: 1, filename: "clip.mp4", valid: true, current_step: "DETECT_FACES", eta_seconds: 21,
  thumbnail_sha: "sha1", container: "mp4", size: 1_100_000_000, duration: 740,
  width: 1920, height: 1080,
  steps: [{ name: "PROBE", state: "done", duration_s: 1 }, { name: "DETECT_FACES", state: "running", duration_s: null }],
};

test("renders the thumbnail, duration and running sub-line", () => {
  render(<VideoProgressPoster video={base} />);
  const img = screen.getByAltText("clip.mp4") as HTMLImageElement;
  expect(img.src).toContain("/api/artifacts/thumbnails/sha1");
  expect(screen.getByText("12:20")).toBeInTheDocument();
  expect(screen.getByText(/Detecting faces · ~21s/)).toBeInTheDocument();
});

test("shows a placeholder when no thumbnail", () => {
  render(<VideoProgressPoster video={{ ...base, thumbnail_sha: null }} />);
  expect(screen.getByText("no preview")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npx vitest run src/components/__tests__/VideoProgressPoster.test.tsx`
Expected: FAIL — cannot resolve `../VideoProgressPoster`.

- [ ] **Step 3: Implement the component**

Create `frontend/src/components/VideoProgressPoster.tsx`:

```tsx
import type { ProgressStep, ProgressVideo } from "../lib/api/models";
import { artifactUrl, formatDuration } from "../lib/format";
import { formatEta, progressPercent, statusLabel, stateTextClass, STEP_VERB, videoState } from "../lib/progress";

/** One video as a thumbnail-forward poster card (Grid view). */
export function VideoProgressPoster({ video: v }: { video: ProgressVideo }) {
  const thumb = artifactUrl("thumbnails", v.thumbnail_sha);
  const st = videoState(v);
  const pct = progressPercent(v);
  const showBar = st !== "pending" && st !== "invalid";
  const fill = st === "running" ? "bg-success" : st === "failed" ? "bg-destructive" : "bg-primary";
  const dur = formatDuration(v.duration);
  const current = v.current_step as ProgressStep["name"] | null;
  const sub =
    st === "running" && current ? `${STEP_VERB[current]} · ${formatEta(v.eta_seconds)}` : statusLabel(v);

  return (
    <div
      data-testid="progress-poster"
      className="group overflow-hidden rounded-[12px] border border-border bg-card transition hover:-translate-y-[3px] hover:border-hair2"
    >
      <div className="relative aspect-video bg-tile">
        {thumb ? (
          <img src={thumb} alt={v.filename} loading="lazy" className="h-full w-full object-cover" />
        ) : (
          <div className="grid h-full w-full place-items-center text-[13px] text-muted-foreground">no preview</div>
        )}
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-background/80 to-transparent" />
        <span className={`absolute left-2 top-2 inline-flex items-center gap-1.5 rounded-md bg-background/70 px-2 py-1 text-[11px] font-bold uppercase tracking-wide backdrop-blur-sm ${stateTextClass(st)}`}>
          <span className={`h-1.5 w-1.5 rounded-full bg-current ${st === "running" ? "animate-blink" : ""}`} />
          {statusLabel(v)}
        </span>
        {dur && (
          <span className="absolute bottom-2 right-2 rounded-md bg-background/70 px-1.5 py-0.5 text-[11px] font-medium tabular-nums">{dur}</span>
        )}
        {showBar && (
          <div className="absolute inset-x-0 bottom-0 h-1 bg-white/15">
            <div className={`h-full ${fill}`} style={{ width: `${pct}%` }} />
          </div>
        )}
      </div>
      <div className="p-3">
        <div className="truncate text-sm font-medium" title={v.filename}>{v.filename}</div>
        <div className={`mt-1 flex items-center gap-1.5 text-[12px] ${stateTextClass(st)}`}>
          <span className={`h-1.5 w-1.5 rounded-full bg-current ${st === "running" ? "animate-blink" : ""}`} />
          {sub}
        </div>
      </div>
    </div>
  );
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `npx vitest run src/components/__tests__/VideoProgressPoster.test.tsx`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add src/components/VideoProgressPoster.tsx src/components/__tests__/VideoProgressPoster.test.tsx
git commit -m "feat(web): add VideoProgressPoster (Grid view)"
```

---

## Task 8: `SourceSection` (flat divider + body)

**Files:**
- Create: `frontend/src/components/SourceSection.tsx`
- Test: `frontend/src/components/__tests__/SourceSection.test.tsx`

- [ ] **Step 1: Write the failing test**

Create `frontend/src/components/__tests__/SourceSection.test.tsx`:

```tsx
import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import type { ProgressSource, ProgressVideo } from "../../lib/api/models";
import { SourceSection } from "../SourceSection";

const v = (id: number): ProgressVideo => ({
  id, filename: `v${id}.mp4`, valid: true, current_step: null, eta_seconds: 0,
  thumbnail_sha: null, container: "mp4", size: null, duration: null,
  width: null, height: null, steps: [{ name: "PROBE", state: "pending", duration_s: null }],
});

const source: ProgressSource = {
  id: 7, label: "Movies / Family",
  counts: { discovered: 10, valid: 9, invalid: 1, pending: 8, done: 2 },
  percent_done: 20, eta_seconds: 60,
  invalid_files: [{ filename: "bad.mkv", reason: "no video stream" }],
  videos: [],
};

test("list view renders rows and full-source counts + invalid files", () => {
  render(<SourceSection source={source} videos={[v(1), v(2)]} view="list" />);
  expect(screen.getByText("Movies / Family")).toBeInTheDocument();
  expect(screen.getByText("2/10 done")).toBeInTheDocument();
  expect(screen.getByText(/bad\.mkv/)).toBeInTheDocument();
  expect(screen.getAllByTestId("progress-row")).toHaveLength(2);
  expect(screen.queryByTestId("progress-poster")).toBeNull();
});

test("grid view renders posters", () => {
  render(<SourceSection source={source} videos={[v(1), v(2), v(3)]} view="grid" />);
  expect(screen.getAllByTestId("progress-poster")).toHaveLength(3);
  expect(screen.queryByTestId("progress-row")).toBeNull();
});
```

- [ ] **Step 2: Run test to verify it fails**

Run: `npx vitest run src/components/__tests__/SourceSection.test.tsx`
Expected: FAIL — cannot resolve `../SourceSection`.

- [ ] **Step 3: Implement the component**

Create `frontend/src/components/SourceSection.tsx`:

```tsx
import type { ProgressSource, ProgressVideo } from "../lib/api/models";
import type { ProcessingView } from "../hooks/useProcessingView";
import { VideoProgressRow } from "./VideoProgressRow";
import { VideoProgressPoster } from "./VideoProgressPoster";

/**
 * One source rendered as a quiet divider (no card border) plus its videos in
 * the active view. `videos` is the already-paged subset; `source.counts`
 * supplies the full-source totals shown in the header.
 */
export function SourceSection({
  source,
  videos,
  view,
}: {
  source: ProgressSource;
  videos: ProgressVideo[];
  view: ProcessingView;
}) {
  const c = source.counts;
  return (
    <section className="space-y-3">
      <div className="flex items-center gap-3">
        <h2 className="text-eyebrow shrink-0">{source.label}</h2>
        <div className="h-px flex-1 bg-border" />
        <span className="shrink-0 text-[12px] text-muted-foreground tabular-nums">
          {c.done}/{c.discovered} done
        </span>
      </div>

      {source.invalid_files.length > 0 && (
        <ul className="text-[13px] text-warning">
          {source.invalid_files.map((f) => (
            <li key={f.filename}>⚠ {f.filename} — {f.reason}</li>
          ))}
        </ul>
      )}

      {view === "list" ? (
        <div className="flex flex-col">
          {videos.map((v) => <VideoProgressRow key={v.id} video={v} />)}
        </div>
      ) : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(212px,1fr))] gap-4">
          {videos.map((v) => <VideoProgressPoster key={v.id} video={v} />)}
        </div>
      )}
    </section>
  );
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `npx vitest run src/components/__tests__/SourceSection.test.tsx`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add src/components/SourceSection.tsx src/components/__tests__/SourceSection.test.tsx
git commit -m "feat(web): add flat SourceSection (replaces card-in-card)"
```

---

## Task 9: Rewrite `Processing.tsx` (header + toggle + paginate) and its test

**Files:**
- Modify (rewrite): `frontend/src/app/Processing.tsx`
- Modify (rewrite): `frontend/src/components/__tests__/Processing.test.tsx`

- [ ] **Step 1: Rewrite the page test**

Replace the entire contents of `frontend/src/components/__tests__/Processing.test.tsx` with:

```tsx
import type { ReactNode } from "react";
import { render, screen, act, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider, useSearchParams } from "react-router-dom";
import { afterEach, beforeEach, expect, test } from "vitest";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import type { ProgressSnapshot, ProgressVideo } from "../../lib/api/models";
import Processing from "../../app/Processing";

class MockES {
  static last: MockES | null = null;
  static opened = 0;
  onmessage: ((e: { data: string }) => void) | null = null;
  url: string; closed = false;
  constructor(url: string) { this.url = url; MockES.last = this; MockES.opened += 1; }
  close() { this.closed = true; }
  emit(d: unknown) { this.onmessage?.({ data: JSON.stringify(d) }); }
}
beforeEach(() => {
  localStorage.clear();
  MockES.last = null; MockES.opened = 0;
  (globalThis as unknown as { EventSource: unknown }).EventSource = MockES;
});
afterEach(() => { delete (globalThis as unknown as { EventSource?: unknown }).EventSource; });

const PROGRESS: ProgressSnapshot = {
  updated_at: "2026-06-12T12:00:00Z",
  rates: { detect_per_frame_s: 0.4, sample_per_frame_s: 0.3, probe_s: 1, thumbnail_s: 1, recluster_s: 2, calibrated: true },
  totals: { sources: 1, videos: 2, done: 0, in_progress: 1, pending: 0, invalid: 1, percent_done: 30, eta_seconds: 90 },
  sources: [{ id: 1, label: "Movies",
    counts: { discovered: 2, valid: 1, invalid: 1, pending: 0, done: 0 },
    percent_done: 30, eta_seconds: 90,
    invalid_files: [{ filename: "bad.mkv", reason: "no video stream" }],
    videos: [
      { id: 1, filename: "mid.mp4", valid: true, current_step: "DETECT_FACES", eta_seconds: 90,
        thumbnail_sha: "thumbsha1", container: "mp4", size: 1_100_000_000, duration: 740, width: 1920, height: 1080,
        steps: [{ name: "PROBE", state: "done", duration_s: 1 }, { name: "DETECT_FACES", state: "running", duration_s: null }] },
      { id: 2, filename: "noimg.mp4", valid: true, current_step: "PROBE", eta_seconds: 5,
        thumbnail_sha: null, container: null, size: null, duration: null, width: null, height: null,
        steps: [{ name: "PROBE", state: "running", duration_s: null }] },
    ] }],
};

function UrlProbe() {
  const [params] = useSearchParams();
  return <div data-testid="url-probe">{params.toString()}</div>;
}

function renderProcessing(initial = "/processing") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter(
    [{ path: "/processing", element: (<><Processing /><UrlProbe /></>) }],
    { initialEntries: [initial] },
  );
  return render(<QueryClientProvider client={qc}><RouterProvider router={r} /></QueryClientProvider>);
}
const url = () => screen.getByTestId("url-probe").textContent ?? "";

test("idle: renders header, source divider and list rows from the snapshot", async () => {
  server.use(http.get("*/api/progress", () => HttpResponse.json({ ok: true, data: PROGRESS })));
  renderProcessing();

  expect(await screen.findByText("Movies")).toBeInTheDocument();
  expect(screen.getByText("mid.mp4")).toBeInTheDocument();
  expect(screen.getByText("noimg.mp4")).toBeInTheDocument();

  // Thumbnail present when sha given (list row uses alt=filename).
  const thumb = screen.getByAltText("mid.mp4") as HTMLImageElement;
  expect(thumb.src).toContain("/api/artifacts/thumbnails/thumbsha1");

  // Metadata + plain-English status (no per-step stepper anymore).
  expect(screen.getByText(/1080p/)).toBeInTheDocument();
  expect(screen.getByText("Detecting faces")).toBeInTheDocument();
  expect(screen.getByText("Probing")).toBeInTheDocument();

  // Invalid file still surfaces; default view is List.
  expect(screen.getByText(/bad\.mkv/)).toBeInTheDocument();
  expect(screen.getByTestId("view-list")).toHaveAttribute("aria-pressed", "true");

  // Single page → no pager opened, no stream while idle.
  expect(screen.queryByRole("navigation", { name: "pagination" })).toBeNull();
  expect(MockES.opened).toBe(0);
});

test("toggling to Grid swaps to posters and persists", async () => {
  server.use(http.get("*/api/progress", () => HttpResponse.json({ ok: true, data: PROGRESS })));
  renderProcessing();

  await screen.findByText("Movies");
  expect(screen.getAllByTestId("progress-row").length).toBe(2);

  fireEvent.click(screen.getByTestId("view-grid"));

  expect(screen.getAllByTestId("progress-poster").length).toBe(2);
  expect(screen.queryByTestId("progress-row")).toBeNull();
  // Grid poster shows the "no preview" placeholder for the null-thumb video.
  expect(screen.getByText("no preview")).toBeInTheDocument();
  expect(screen.getByTestId("view-grid")).toHaveAttribute("aria-pressed", "true");
  expect(localStorage.getItem("framewise.processing.view")).toBe("grid");
});

test("paginates when there are more than PAGE_SIZE videos", async () => {
  const many: ProgressVideo[] = Array.from({ length: 30 }, (_, i) => ({
    id: i + 1, filename: `v${i + 1}.mp4`, valid: true, current_step: null, eta_seconds: 0,
    thumbnail_sha: null, container: "mp4", size: null, duration: null, width: null, height: null,
    steps: [{ name: "PROBE", state: "pending", duration_s: null }],
  }));
  const snap: ProgressSnapshot = {
    ...PROGRESS,
    totals: { ...PROGRESS.totals, videos: 30 },
    sources: [{ ...PROGRESS.sources[0], counts: { discovered: 30, valid: 30, invalid: 0, pending: 30, done: 0 }, invalid_files: [], videos: many }],
  };
  server.use(http.get("*/api/progress", () => HttpResponse.json({ ok: true, data: snap })));
  renderProcessing();

  await screen.findByText("Movies");
  // Page 1 shows exactly PAGE_SIZE rows + the "Showing 1–24 of 30" caption.
  expect(screen.getAllByTestId("progress-row")).toHaveLength(24);
  expect(screen.getByText(/Showing 1–24 of 30 videos/)).toBeInTheDocument();

  // Navigate to page 2 → URL gains page=2, remaining 6 rows render.
  fireEvent.click(screen.getByRole("button", { name: "2" }));
  await waitFor(() => expect(url()).toContain("page=2"));
  expect(screen.getAllByTestId("progress-row")).toHaveLength(6);
});

test("active: opens the progress stream and renders pushed frames", async () => {
  server.use(http.get("*/api/jobs/summary", () => HttpResponse.json({
    ok: true, data: { totals: { queued: 0, running: 1, done: 0, failed: 0 }, jobs: [] },
  })));
  server.use(http.get("*/api/progress", () => HttpResponse.json({ ok: true, data: { ...PROGRESS, sources: [] } })));

  renderProcessing();
  await waitFor(() => expect(MockES.last?.url).toBe("/api/progress/stream"));
  act(() => MockES.last?.emit(PROGRESS));
  expect(await screen.findByText("Movies")).toBeInTheDocument();
  expect(await screen.findByText("mid.mp4")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `npx vitest run src/components/__tests__/Processing.test.tsx`
Expected: FAIL — the current `Processing.tsx` renders the old cards (no `view-list` testid, no `progress-row`, no router-driven pager).

- [ ] **Step 3: Rewrite `Processing.tsx`**

Replace the entire contents of `frontend/src/app/Processing.tsx` with:

```tsx
import { useCallback } from "react";
import { useSearchParams } from "react-router-dom";
import { useProgressStream } from "../hooks/queries/progress";
import { useProcessingView } from "../hooks/useProcessingView";
import { ProcessingViewToggle } from "../components/ProcessingViewToggle";
import { SourceSection } from "../components/SourceSection";
import { Pagination } from "../components/Pagination";
import { pageCount, pageSlice } from "../lib/pagination";
import type { ProgressSource, ProgressVideo } from "../lib/api/models";

const PAGE_SIZE = 24;

export default function Processing() {
  const { data, isLoading } = useProgressStream();
  const [view, setView] = useProcessingView();
  const [params, setParams] = useSearchParams();

  const setPage = useCallback(
    (next: number) => {
      setParams(
        (prev) => {
          const p = new URLSearchParams(prev);
          if (next > 1) p.set("page", String(next));
          else p.delete("page");
          return p;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  if (isLoading || !data) return <div className="py-6 text-muted-foreground">Loading…</div>;

  const t = data.totals;
  const active = data.sources.some((s) => s.videos.some((v) => v.current_step));

  // Flatten: source order preserved, videos in snapshot order.
  const flat: { video: ProgressVideo; source: ProgressSource }[] = [];
  for (const s of data.sources) for (const v of s.videos) flat.push({ video: v, source: s });

  const pages = pageCount(flat.length, PAGE_SIZE);
  const page = Math.min(Math.max(1, Number(params.get("page")) || 1), pages);
  const slice = pageSlice(flat, page, PAGE_SIZE);

  // Group the page slice into consecutive same-source runs.
  const groups: { source: ProgressSource; videos: ProgressVideo[] }[] = [];
  for (const { video, source } of slice) {
    const last = groups[groups.length - 1];
    if (last && last.source.id === source.id) last.videos.push(video);
    else groups.push({ source, videos: [video] });
  }

  const start = flat.length === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const end = Math.min(page * PAGE_SIZE, flat.length);

  return (
    <div className="space-y-6 py-6 mx-[calc(50%_-_50vw)] px-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-eyebrow mb-1">Scan</p>
          <h1 className="font-display text-2xl font-semibold tracking-tight">Processing</h1>
        </div>
        <div className="flex items-center gap-4">
          <span className="text-meta">
            {t.done}/{t.videos} done · {t.invalid} invalid
            {!data.rates.calibrated && active ? " · estimating…" : ""}
            {active ? ` · ~${Math.max(0, Math.round(t.eta_seconds / 60))}m left` : " · idle"}
          </span>
          <ProcessingViewToggle value={view} onChange={setView} />
        </div>
      </div>

      <div className="flex items-center gap-3">
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
          <div className="h-full bg-primary transition-[width] duration-300" style={{ width: `${t.percent_done}%` }} />
        </div>
        <span className="text-[12px] text-muted-foreground tabular-nums">{Math.round(t.percent_done)}%</span>
      </div>

      {data.sources.length === 0 ? (
        <div className="text-muted-foreground">No sources yet.</div>
      ) : (
        <>
          <div className="space-y-7">
            {groups.map((g, i) => (
              <SourceSection key={`${g.source.id}-${i}`} source={g.source} videos={g.videos} view={view} />
            ))}
          </div>
          {flat.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span className="text-[12px] text-muted-foreground tabular-nums">
                Showing {start}–{end} of {flat.length} videos
              </span>
              <Pagination page={page} pages={pages} onPageChange={setPage} />
            </div>
          )}
        </>
      )}
    </div>
  );
}
```

- [ ] **Step 4: Run the test to verify it passes**

Run: `npx vitest run src/components/__tests__/Processing.test.tsx`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add src/app/Processing.tsx src/components/__tests__/Processing.test.tsx
git commit -m "feat(web): rewrite Processing with List/Grid views and pagination"
```

---

## Task 10: Remove the old cards + full verification

**Files:**
- Remove: `frontend/src/components/SourceProgressCard.tsx`
- Remove: `frontend/src/components/VideoProgressCard.tsx`

- [ ] **Step 1: Confirm nothing still imports the old cards**

Run: `grep -rn "SourceProgressCard\|VideoProgressCard" src`
Expected: only the two files' own definitions (no importers). If any other file imports them, stop and fix that import to the new components first.

- [ ] **Step 2: Delete the files**

```bash
git rm src/components/SourceProgressCard.tsx src/components/VideoProgressCard.tsx
```

- [ ] **Step 3: Typecheck**

Run: `npx tsc -b --pretty false`
Expected: exit 0, no output.

- [ ] **Step 4: Lint**

Run: `npx eslint .`
Expected: no errors.

- [ ] **Step 5: Run the full test suite**

Run: `npx vitest run`
Expected: all suites pass (including the unchanged `Pagination.test.tsx`, and the Library/Review suites).

- [ ] **Step 6: Production build**

Run: `npx vite build`
Expected: builds successfully.

- [ ] **Step 7: Commit**

```bash
git add -A
git commit -m "refactor(web): remove old SourceProgressCard and VideoProgressCard"
```

---

## Self-Review

**Spec coverage:**
- Two views + default List + persistence → Tasks 4 (hook), 5 (toggle), 9 (wiring). ✓
- Remove card-in-card → Task 8 `SourceSection` (no border) + Task 10 removal. ✓
- Calmer card (single track + plain label) → Task 6 row, Task 3 helpers. ✓
- Poster grid → Task 7. ✓
- Source dividers with full-source counts + invalid files → Task 8. ✓
- Overall header counts/progress global → Task 9. ✓
- Pagination (client-side, `?page=`, flatten → slice → group, `PAGE_SIZE=24`, caption, hidden ≤1 page, clamp) → Tasks 2 + 9. ✓
- `--warning` token + List flow animation + reduced-motion → Task 1. ✓
- Shared helpers extracted → Task 3. ✓
- Tests for helpers/hook/toggle/row/poster/section/page + build/typecheck/lint → all tasks + Task 10. ✓

**Placeholder scan:** No TBD/TODO; every code step shows full content. ✓

**Type consistency:** `ProcessingView` (hook) is consumed by `ProcessingViewToggle` and `SourceSection`. `videoState`/`statusLabel`/`progressPercent`/`stateTextClass`/`STEP_VERB`/`formatEta` signatures match across Tasks 3, 6, 7. `pageCount(total,size)` / `pageSlice(items,page,size)` match Task 2 ↔ Task 9. `Processing` stays a default export (consumed by `routes.tsx`). ✓

**Note for the implementer:** the running pip uses `animate-blink` + `--success`/`--warning` tokens and `.fw-run-fill`, all added in Task 1 — do Task 1 first so later visual classes resolve.
