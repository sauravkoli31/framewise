import { render, screen, act } from "@testing-library/react";
import { afterEach, beforeEach, expect, test } from "vitest";
import { Activity } from "../Activity";

class MockES {
  static last: MockES | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  constructor(_url: string) { MockES.last = this; }

  close() {}
  emit(d: unknown) { this.onmessage?.({ data: JSON.stringify(d) }); }
}
beforeEach(() => { (globalThis as unknown as { EventSource: unknown }).EventSource = MockES; });
afterEach(() => { delete (globalThis as unknown as { EventSource?: unknown }).EventSource; });

test("renders running job + raw log line from the stream", () => {
  render(<Activity />);
  act(() => MockES.last!.emit({
    totals: { queued: 0, running: 1, done: 2, failed: 1 },
    running: [{ id: 9, type: "detect_faces", status: "running", attempts: 1, error: null,
                video_id: 1, filename: "clip.mp4", created_at: null, started_at: null, finished_at: null }],
    recent: [{ id: 8, type: "probe", status: "failed", attempts: 3, error: "ffmpeg boom",
               video_id: 1, filename: "clip.mp4", created_at: null, started_at: null, finished_at: "x" }],
    logs: [{ id: 1, job_id: 9, video_id: 1, kind: "detect_faces", level: "info",
             message: "detected 5 face(s)", created_at: "2026-06-07T01:02:03Z" }],
    last_log_id: 1,
  }));
  expect(screen.getAllByText("detect_faces").length).toBeGreaterThan(0); // now-processing step + raw log kind
  expect(screen.getAllByText("clip.mp4").length).toBeGreaterThan(0);     // running + recent both show it
  expect(screen.getByText(/detected 5 face/)).toBeInTheDocument();       // raw log message (unique)
  expect(screen.getByText("ffmpeg boom")).toBeInTheDocument();           // recent failure error (unique)
  expect(screen.getByText("live")).toBeInTheDocument();                  // connected badge
});
