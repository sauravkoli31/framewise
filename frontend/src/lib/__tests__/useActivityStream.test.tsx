import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { server } from "../../mocks/server";
import { useActivityStream } from "../useActivityStream";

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
  emit(data: unknown) {
    this.onmessage?.({ data: JSON.stringify(data) });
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

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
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

const snap = (over = {}) => ({
  totals: { queued: 0, running: 1, done: 0, failed: 0 },
  running: [],
  recent: [],
  logs: [
    {
      id: 1,
      job_id: 1,
      video_id: 1,
      kind: "probe",
      level: "info",
      message: "started",
      created_at: null,
    },
  ],
  last_log_id: 1,
  ...over,
});

test("active: subscribes to SSE and accumulates logs", async () => {
  activeSummary();
  const { result } = renderHook(() => useActivityStream(), { wrapper });

  // Gate flips active → stream opens at the activity SSE endpoint.
  await waitFor(() => expect(MockES.last?.url).toBe("/api/activity/stream"));

  act(() => {
    MockES.last!.emit(snap());
  });
  await waitFor(() => expect(result.current.connected).toBe(true));
  expect(result.current.logs.map((l) => l.message)).toEqual(["started"]);
  // a second frame appends, deduped by cursor on the server; here just appends new logs
  act(() => {
    MockES.last!.emit(
      snap({
        logs: [
          {
            id: 2,
            job_id: 1,
            video_id: 1,
            kind: "probe",
            level: "info",
            message: "done in 1s",
            created_at: null,
          },
        ],
        last_log_id: 2,
      }),
    );
  });
  await waitFor(() => expect(result.current.logs.length).toBe(2));
});

test("idle: no stream opens; backfills from the one-shot snapshot", async () => {
  // Default /api/jobs/summary handler reports all-zero totals = idle.
  const { result } = renderHook(() => useActivityStream(), { wrapper });

  // One-shot /api/activity (MSW default) populates the state; stream stays closed.
  await waitFor(() => expect(result.current.logs.length).toBeGreaterThan(0));
  expect(result.current.connected).toBe(false);
  expect(MockES.opened).toBe(0);
});

test("idle: a rejecting one-shot fetch does not throw and leaves connected false", async () => {
  // Default /api/jobs/summary handler reports all-zero totals = idle, which
  // drives the hook down the one-shot fetchActivity(...).then(...) path with
  // no .catch guard prior to the fix — a 500 here would previously become an
  // unhandled promise rejection on every idle poll.
  const onUnhandledRejection = vi.fn();
  window.addEventListener("unhandledrejection", onUnhandledRejection);

  server.use(
    http.get("/api/activity", () =>
      HttpResponse.json({ ok: false }, { status: 500 }),
    ),
  );

  const { result } = renderHook(() => useActivityStream(), { wrapper });

  await waitFor(() => expect(result.current.connected).toBe(false));
  // Give the microtask queue a tick so a would-be unhandled rejection surfaces.
  await new Promise((r) => setTimeout(r, 0));

  expect(onUnhandledRejection).not.toHaveBeenCalled();
  expect(result.current.logs).toEqual([]); // last-known state untouched, not thrown away
  window.removeEventListener("unhandledrejection", onUnhandledRejection);
});
