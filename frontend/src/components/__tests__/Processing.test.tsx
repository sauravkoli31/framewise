import type { ReactNode } from "react";
import { render, screen, act, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, test } from "vitest";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import Processing from "../../app/Processing";

// EventSource mock — mirrors the Activity tests' approach so we can assert
// whether the gated stream opened and push frames into it.
class MockES {
  static last: MockES | null = null;
  static opened = 0;
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  url: string; closed = false;
  constructor(url: string) { this.url = url; MockES.last = this; MockES.opened += 1; }
  close() { this.closed = true; }
  emit(d: unknown) { this.onmessage?.({ data: JSON.stringify(d) }); }
}
beforeEach(() => {
  MockES.last = null; MockES.opened = 0;
  (globalThis as unknown as { EventSource: unknown }).EventSource = MockES;
});
afterEach(() => { delete (globalThis as unknown as { EventSource?: unknown }).EventSource; });

const PROGRESS = {
  updated_at: "2026-06-12T12:00:00Z",
  rates: { detect_per_frame_s: 0.4, sample_per_frame_s: 0.3, probe_s: 1, thumbnail_s: 1, recluster_s: 2, calibrated: true },
  totals: { sources: 1, videos: 2, done: 0, in_progress: 1, pending: 0, invalid: 1, percent_done: 30, eta_seconds: 90 },
  sources: [{ id: 1, label: "Movies",
    counts: { discovered: 2, valid: 1, invalid: 1, pending: 0, done: 0 },
    percent_done: 30, eta_seconds: 90,
    invalid_files: [{ filename: "bad.mkv", reason: "no video stream" }],
    videos: [
      { id: 1, filename: "mid.mp4", valid: true, current_step: "DETECT_FACES", eta_seconds: 90,
        thumbnail_sha: "thumbsha1",
        container: "mp4", size: 1_100_000_000, duration: 740, width: 1920, height: 1080,
        steps: [{ name: "PROBE", state: "done", duration_s: 1 }, { name: "DETECT_FACES", state: "running", duration_s: null }] },
      { id: 2, filename: "noimg.mp4", valid: true, current_step: "PROBE", eta_seconds: 5,
        thumbnail_sha: null,
        container: null, size: null, duration: null, width: null, height: null,
        steps: [{ name: "PROBE", state: "running", duration_s: null }] },
    ] }],
};

function renderWithClient(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

test("idle: no stream opened, renders source progress from the one-shot snapshot", async () => {
  // Default /api/jobs/summary handler reports all-zero totals = idle.
  server.use(http.get("*/api/progress", () => HttpResponse.json({ ok: true, data: PROGRESS })));
  renderWithClient(<Processing />);

  expect(await screen.findByText("Movies")).toBeInTheDocument();

  // Filenames render on their cards.
  expect(await screen.findByText("mid.mp4")).toBeInTheDocument();
  expect(screen.getByText("noimg.mp4")).toBeInTheDocument();

  // Thumbnail image present when sha given; falls back to placeholder when null.
  const thumb = screen.getByAltText("mid.mp4") as HTMLImageElement;
  expect(thumb.src).toContain("/api/artifacts/thumbnails/thumbsha1");
  expect(screen.getByText("no preview")).toBeInTheDocument();

  // File metadata (format + resolution) renders beside the title.
  expect(screen.getAllByText("MP4").length).toBeGreaterThan(0);
  expect(screen.getByText("1080p")).toBeInTheDocument();

  // Friendly step labels + a humanized duration render in the stepper.
  expect(screen.getAllByText("Probe").length).toBeGreaterThan(0);
  expect(screen.getByText("Detect")).toBeInTheDocument();
  expect(screen.getByText("1s")).toBeInTheDocument();

  // Current step is surfaced in the per-video status line with its ETA.
  expect(screen.getByText(/Detect · ~/)).toBeInTheDocument();

  // Invalid files list still surfaces.
  expect(screen.getByText(/bad\.mkv/)).toBeInTheDocument();
  // ETA "…left" surfaces in the source header and the running video status.
  expect(screen.getAllByText(/left/).length).toBeGreaterThan(0);

  // Gate held closed: no SSE stream while idle.
  expect(MockES.opened).toBe(0);
});

test("active: opens the progress stream and renders pushed frames", async () => {
  // Active gate: jobs running > 0.
  server.use(http.get("*/api/jobs/summary", () => HttpResponse.json({
    ok: true, data: { totals: { queued: 0, running: 1, done: 0, failed: 0 }, jobs: [] },
  })));
  // One-shot returns an empty shell so the streamed frame is clearly what renders.
  server.use(http.get("*/api/progress", () => HttpResponse.json({
    ok: true, data: { ...PROGRESS, sources: [] },
  })));

  renderWithClient(<Processing />);

  // Wait for the gate (jobs/summary) to resolve and the effect to open the
  // stream at the progress SSE endpoint.
  await waitFor(() => expect(MockES.last?.url).toBe("/api/progress/stream"));

  // Push a frame; the streamed snapshot drives the render.
  act(() => MockES.last?.emit(PROGRESS));

  expect(await screen.findByText("Movies")).toBeInTheDocument();
  expect(await screen.findByText("mid.mp4")).toBeInTheDocument();
});
