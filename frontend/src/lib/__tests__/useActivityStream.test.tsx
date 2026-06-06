import { renderHook, act, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useActivityStream } from "../useActivityStream";

class MockES {
  static last: MockES | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  url: string; closed = false;
  constructor(url: string) { this.url = url; MockES.last = this; }
  close() { this.closed = true; }
  emit(data: unknown) { this.onmessage?.({ data: JSON.stringify(data) }); }
}

beforeEach(() => { (globalThis as unknown as { EventSource: unknown }).EventSource = MockES; });
afterEach(() => { delete (globalThis as unknown as { EventSource?: unknown }).EventSource; });

const snap = (over = {}) => ({
  totals: { queued: 0, running: 1, done: 0, failed: 0 },
  running: [], recent: [],
  logs: [{ id: 1, job_id: 1, video_id: 1, kind: "probe", level: "info", message: "started", created_at: null }],
  last_log_id: 1, ...over,
});

test("subscribes to SSE and accumulates logs", async () => {
  const { result } = renderHook(() => useActivityStream());
  expect(MockES.last?.url).toBe("/api/activity/stream");
  act(() => { MockES.last!.emit(snap()); });
  await waitFor(() => expect(result.current.connected).toBe(true));
  expect(result.current.logs.map((l) => l.message)).toEqual(["started"]);
  // a second frame appends, deduped by cursor on the server; here just appends new logs
  act(() => { MockES.last!.emit(snap({ logs: [{ id: 2, job_id: 1, video_id: 1, kind: "probe",
    level: "info", message: "done in 1s", created_at: null }], last_log_id: 2 })); });
  await waitFor(() => expect(result.current.logs.length).toBe(2));
});
