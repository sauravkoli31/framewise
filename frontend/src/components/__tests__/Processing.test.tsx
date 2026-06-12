import type { ReactNode } from "react";
import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import Processing from "../../app/Processing";

function renderWithClient(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

test("renders source progress, a step timeline, and invalid files", async () => {
  server.use(http.get("*/api/progress", () => HttpResponse.json({
    ok: true, data: {
      updated_at: "2026-06-12T12:00:00Z",
      rates: { detect_per_frame_s: 0.4, sample_per_frame_s: 0.3, probe_s: 1, thumbnail_s: 1, recluster_s: 2, calibrated: true },
      totals: { sources: 1, videos: 2, done: 0, in_progress: 1, pending: 0, invalid: 1, percent_done: 30, eta_seconds: 90 },
      sources: [{ id: 1, label: "Movies",
        counts: { discovered: 2, valid: 1, invalid: 1, pending: 0, done: 0 },
        percent_done: 30, eta_seconds: 90,
        invalid_files: [{ filename: "bad.mkv", reason: "no video stream" }],
        videos: [{ id: 1, filename: "mid.mp4", valid: true, current_step: "DETECT_FACES", eta_seconds: 90,
          steps: [{ name: "PROBE", state: "done", duration_s: 1 }, { name: "DETECT_FACES", state: "running", duration_s: null }] }] }],
    },
  })));
  renderWithClient(<Processing />);
  expect(await screen.findByText("Movies")).toBeInTheDocument();
  expect(await screen.findByText("mid.mp4")).toBeInTheDocument();
  expect(screen.getByText(/bad\.mkv/)).toBeInTheDocument();
  // ETA "…left" surfaces in both the source header and the running video row.
  expect(screen.getAllByText(/left/).length).toBeGreaterThan(0);
});
