import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, test } from "vitest";
import { server } from "../../mocks/server";
import { Activity } from "../Activity";

class MockES {
  static last: MockES | null = null;
  static opened = 0;
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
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
  MockES.last = null;
  MockES.opened = 0;
  (globalThis as unknown as { EventSource: unknown }).EventSource = MockES;
});
afterEach(() => {
  delete (globalThis as unknown as { EventSource?: unknown }).EventSource;
});

function renderWithClient(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

const activeSummary = () =>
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

test("active: renders running job + raw log line from the stream", async () => {
  activeSummary();
  renderWithClient(<Activity />);

  // Gate is active → the stream opens at the activity SSE endpoint.
  await waitFor(() => expect(MockES.last?.url).toBe("/api/activity/stream"));

  act(() =>
    MockES.last!.emit({
      totals: { queued: 0, running: 1, done: 2, failed: 1 },
      running: [
        {
          id: 9,
          type: "detect_faces",
          status: "running",
          attempts: 1,
          error: null,
          video_id: 1,
          filename: "clip.mp4",
          created_at: null,
          started_at: null,
          finished_at: null,
        },
      ],
      recent: [
        {
          id: 8,
          type: "probe",
          status: "failed",
          attempts: 3,
          error: "ffmpeg boom",
          video_id: 1,
          filename: "clip.mp4",
          created_at: null,
          started_at: null,
          finished_at: "x",
        },
      ],
      logs: [
        {
          id: 1,
          job_id: 9,
          video_id: 1,
          kind: "detect_faces",
          level: "info",
          message: "detected 5 face(s)",
          created_at: "2026-06-07T01:02:03Z",
        },
      ],
      last_log_id: 1,
    }),
  );
  expect(screen.getAllByText("detect_faces").length).toBeGreaterThan(0); // now-processing step + raw log kind
  expect(screen.getAllByText("clip.mp4").length).toBeGreaterThan(0); // running + recent both show it
  expect(screen.getByText(/detected 5 face/)).toBeInTheDocument(); // raw log message (unique)
  expect(screen.getByText("ffmpeg boom")).toBeInTheDocument(); // recent failure error (unique)
  expect(screen.getByText("live")).toBeInTheDocument(); // connected badge
});

test("idle: no stream opened, shows last state from the one-shot snapshot", async () => {
  // Default /api/jobs/summary handler reports all-zero totals = idle.
  renderWithClient(<Activity />);

  // One-shot /api/activity (MSW default) backfills the page; no stream opens.
  expect(await screen.findByText(/detected 5 face/)).toBeInTheDocument();
  expect(screen.getByText("polling")).toBeInTheDocument(); // not connected
  expect(MockES.opened).toBe(0);
});

test("retry-failed button requeues failed jobs via the API", async () => {
  activeSummary();
  let retried = false;
  server.use(
    http.post("*/api/jobs/retry-failed", () => {
      retried = true;
      return HttpResponse.json({ ok: true, data: { requeued: 2 } });
    }),
  );
  renderWithClient(<Activity />);
  await waitFor(() => expect(MockES.last?.url).toBe("/api/activity/stream"));

  act(() =>
    MockES.last!.emit({
      totals: { queued: 0, running: 1, done: 0, failed: 2 },
      running: [],
      recent: [],
      logs: [],
      last_log_id: 0,
    }),
  );

  const btn = await screen.findByRole("button", { name: /retry 2 failed/i });
  fireEvent.click(btn);
  await waitFor(() => expect(retried).toBe(true));
});
