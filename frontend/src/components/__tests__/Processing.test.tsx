import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { HttpResponse, http } from "msw";
import {
  createMemoryRouter,
  RouterProvider,
  useSearchParams,
} from "react-router-dom";
import { afterEach, beforeEach, expect, test } from "vitest";
import Processing from "../../app/Processing";
import type { ProgressSnapshot, ProgressVideo } from "../../lib/api/models";
import { server } from "../../mocks/server";

class MockES {
  static last: MockES | null = null;
  static opened = 0;
  onmessage: ((e: { data: string }) => void) | null = null;
  url: string;
  closed = false;
  constructor(url: string) {
    this.url = url;
    MockES.last = this;
    MockES.opened += 1;
  }
  close() {
    this.closed = true;
  }
  emit(d: unknown) {
    this.onmessage?.({ data: JSON.stringify(d) });
  }
}
beforeEach(() => {
  localStorage.clear();
  MockES.last = null;
  MockES.opened = 0;
  (globalThis as unknown as { EventSource: unknown }).EventSource = MockES;
});
afterEach(() => {
  delete (globalThis as unknown as { EventSource?: unknown }).EventSource;
});

const PROGRESS: ProgressSnapshot = {
  updated_at: "2026-06-12T12:00:00Z",
  rates: {
    detect_per_frame_s: 0.4,
    sample_per_frame_s: 0.3,
    probe_s: 1,
    thumbnail_s: 1,
    recluster_s: 2,
    calibrated: true,
  },
  totals: {
    sources: 1,
    videos: 2,
    done: 0,
    in_progress: 1,
    pending: 0,
    invalid: 1,
    detected: 0,
    detect_total: 1,
    clustering_active: false,
    percent_done: 30,
    eta_seconds: 90,
  },
  sources: [
    {
      id: 1,
      label: "Movies",
      counts: {
        discovered: 2,
        valid: 1,
        invalid: 1,
        pending: 0,
        detected: 0,
        done: 0,
      },
      percent_done: 30,
      eta_seconds: 90,
      invalid_files: [{ filename: "bad.mkv", reason: "no video stream" }],
      videos: [
        {
          id: 1,
          filename: "mid.mp4",
          valid: true,
          current_step: "DETECT_FACES",
          eta_seconds: 90,
          thumbnail_sha: "thumbsha1",
          container: "mp4",
          size: 1_100_000_000,
          duration: 740,
          width: 1920,
          height: 1080,
          steps: [
            { name: "PROBE", state: "done", duration_s: 1 },
            { name: "DETECT_FACES", state: "running", duration_s: null },
          ],
        },
        {
          id: 2,
          filename: "noimg.mp4",
          valid: true,
          current_step: "PROBE",
          eta_seconds: 5,
          thumbnail_sha: null,
          container: null,
          size: null,
          duration: null,
          width: null,
          height: null,
          steps: [{ name: "PROBE", state: "running", duration_s: null }],
        },
      ],
    },
  ],
};

function UrlProbe() {
  const [params] = useSearchParams();
  return <div data-testid="url-probe">{params.toString()}</div>;
}

function renderProcessing(initial = "/processing") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter(
    [
      {
        path: "/processing",
        element: (
          <>
            <Processing />
            <UrlProbe />
          </>
        ),
      },
    ],
    { initialEntries: [initial] },
  );
  return render(
    <QueryClientProvider client={qc}>
      <RouterProvider router={r} />
    </QueryClientProvider>,
  );
}
const url = () => screen.getByTestId("url-probe").textContent ?? "";

test("idle: renders header, source divider and list rows from the snapshot", async () => {
  server.use(
    http.get("*/api/progress", () =>
      HttpResponse.json({ ok: true, data: PROGRESS }),
    ),
  );
  renderProcessing();

  expect(await screen.findByText("Movies")).toBeInTheDocument();
  expect(screen.getByText("mid.mp4")).toBeInTheDocument();
  expect(screen.getByText("noimg.mp4")).toBeInTheDocument();

  const thumb = screen.getByAltText("mid.mp4") as HTMLImageElement;
  expect(thumb.src).toContain("/api/artifacts/thumbnails/thumbsha1");

  expect(screen.getByText(/1080p/)).toBeInTheDocument();
  expect(screen.getByText("Detecting faces")).toBeInTheDocument();
  expect(screen.getByText("Probing")).toBeInTheDocument();

  expect(screen.getByText(/bad\.mkv/)).toBeInTheDocument();
  expect(screen.getByTestId("view-list")).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  expect(screen.queryByRole("navigation", { name: "pagination" })).toBeNull();
  expect(MockES.opened).toBe(0);
});

test("toggling to Grid swaps to posters and persists", async () => {
  server.use(
    http.get("*/api/progress", () =>
      HttpResponse.json({ ok: true, data: PROGRESS }),
    ),
  );
  renderProcessing();

  await screen.findByText("Movies");
  expect(screen.getAllByTestId("progress-row").length).toBe(2);

  fireEvent.click(screen.getByTestId("view-grid"));

  expect(screen.getAllByTestId("progress-poster").length).toBe(2);
  expect(screen.queryByTestId("progress-row")).toBeNull();
  expect(screen.getByText("no preview")).toBeInTheDocument();
  expect(screen.getByTestId("view-grid")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(localStorage.getItem("framewise.processing.view")).toBe("grid");
});

test("paginates when there are more than PAGE_SIZE videos", async () => {
  const many: ProgressVideo[] = Array.from({ length: 30 }, (_, i) => ({
    id: i + 1,
    filename: `v${i + 1}.mp4`,
    valid: true,
    current_step: null,
    eta_seconds: 0,
    thumbnail_sha: null,
    container: "mp4",
    size: null,
    duration: null,
    width: null,
    height: null,
    steps: [{ name: "PROBE", state: "pending", duration_s: null }],
  }));
  const snap: ProgressSnapshot = {
    ...PROGRESS,
    totals: { ...PROGRESS.totals, videos: 30 },
    sources: [
      {
        ...PROGRESS.sources[0],
        counts: {
          discovered: 30,
          valid: 30,
          invalid: 0,
          pending: 30,
          detected: 0,
          done: 0,
        },
        invalid_files: [],
        videos: many,
      },
    ],
  };
  server.use(
    http.get("*/api/progress", () =>
      HttpResponse.json({ ok: true, data: snap }),
    ),
  );
  renderProcessing();

  await screen.findByText("Movies");
  expect(screen.getAllByTestId("progress-row")).toHaveLength(24);
  expect(screen.getByText(/Showing 1–24 of 30 videos/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "2" }));
  await waitFor(() => expect(url()).toContain("page=2"));
  expect(screen.getAllByTestId("progress-row")).toHaveLength(6);
  // The source divider re-appears on the next page (source spans the boundary).
  expect(screen.getByText("Movies")).toBeInTheDocument();
  expect(screen.getByText(/Showing 25–30 of 30 videos/)).toBeInTheDocument();
});

test("clamps an out-of-range ?page= to the last page", async () => {
  const many: ProgressVideo[] = Array.from({ length: 30 }, (_, i) => ({
    id: i + 1,
    filename: `v${i + 1}.mp4`,
    valid: true,
    current_step: null,
    eta_seconds: 0,
    thumbnail_sha: null,
    container: "mp4",
    size: null,
    duration: null,
    width: null,
    height: null,
    steps: [{ name: "PROBE", state: "pending", duration_s: null }],
  }));
  const snap: ProgressSnapshot = {
    ...PROGRESS,
    totals: { ...PROGRESS.totals, videos: 30 },
    sources: [
      {
        ...PROGRESS.sources[0],
        counts: {
          discovered: 30,
          valid: 30,
          invalid: 0,
          pending: 30,
          detected: 0,
          done: 0,
        },
        invalid_files: [],
        videos: many,
      },
    ],
  };
  server.use(
    http.get("*/api/progress", () =>
      HttpResponse.json({ ok: true, data: snap }),
    ),
  );
  renderProcessing("/processing?page=99");

  await screen.findByText("Movies");
  // page=99 clamps to the last valid page (2 of 2) → its 6 rows + caption.
  expect(screen.getAllByTestId("progress-row")).toHaveLength(6);
  expect(screen.getByText(/Showing 25–30 of 30 videos/)).toBeInTheDocument();
});

const twoPhaseSnap = (
  over: Partial<ProgressSnapshot["totals"]>,
): ProgressSnapshot => ({
  ...PROGRESS,
  totals: {
    ...PROGRESS.totals,
    videos: 3,
    invalid: 0,
    done: 0,
    detected: 0,
    detect_total: 3,
    clustering_active: false,
    ...over,
  },
  sources: [
    {
      ...PROGRESS.sources[0],
      counts: {
        discovered: 3,
        valid: 3,
        invalid: 0,
        pending: 0,
        detected: over.detected ?? 0,
        done: over.done ?? 0,
      },
      invalid_files: [],
      videos: [],
    },
  ],
});

test("detect phase: header shows climbing detection count and both phase labels", async () => {
  server.use(
    http.get("*/api/progress", () =>
      HttpResponse.json({
        ok: true,
        data: twoPhaseSnap({ detected: 2, done: 0 }),
      }),
    ),
  );
  renderProcessing();
  // The fix: counter reflects detection progress, not the clustered (READY) count.
  expect(await screen.findByText(/Detecting 2\/3/)).toBeInTheDocument();
  expect(screen.getByText("Detect")).toBeInTheDocument();
  expect(screen.getByText("Cluster")).toBeInTheDocument();
});

test("cluster phase: detection complete but not yet clustered shows Clustering", async () => {
  server.use(
    http.get("*/api/progress", () =>
      HttpResponse.json({
        ok: true,
        data: twoPhaseSnap({ detected: 3, done: 0, clustering_active: true }),
      }),
    ),
  );
  renderProcessing();
  expect(await screen.findByText(/Clustering 3 videos/)).toBeInTheDocument();
});

test("done phase: all detected and clustered shows Done", async () => {
  server.use(
    http.get("*/api/progress", () =>
      HttpResponse.json({
        ok: true,
        data: twoPhaseSnap({ detected: 3, done: 3 }),
      }),
    ),
  );
  renderProcessing();
  expect(await screen.findByText(/Done · 3\/3/)).toBeInTheDocument();
});

test("active: opens the progress stream and renders pushed frames", async () => {
  server.use(
    http.get("*/api/jobs/summary", () =>
      HttpResponse.json({
        ok: true,
        data: {
          totals: { queued: 0, running: 1, done: 0, failed: 0 },
          jobs: [],
        },
      }),
    ),
  );
  server.use(
    http.get("*/api/progress", () =>
      HttpResponse.json({ ok: true, data: { ...PROGRESS, sources: [] } }),
    ),
  );

  renderProcessing();
  await waitFor(() => expect(MockES.last?.url).toBe("/api/progress/stream"));
  act(() => MockES.last?.emit(PROGRESS));
  expect(await screen.findByText("Movies")).toBeInTheDocument();
  expect(await screen.findByText("mid.mp4")).toBeInTheDocument();
});
