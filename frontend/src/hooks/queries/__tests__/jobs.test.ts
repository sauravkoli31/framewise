import { describe, expect, test } from "vitest";
import {
  JOBS_POLL_ACTIVE_MS,
  JOBS_POLL_IDLE_MS,
  jobsPollInterval,
} from "../jobs";

describe("jobsPollInterval", () => {
  test("polls slowly when the library is idle (no queued/running work)", () => {
    expect(
      jobsPollInterval({ queued: 0, running: 0, done: 38, failed: 0 }),
    ).toBe(JOBS_POLL_IDLE_MS);
  });

  test("polls slowly before the first response has loaded", () => {
    expect(jobsPollInterval(undefined)).toBe(JOBS_POLL_IDLE_MS);
  });

  test("polls fast while a job is running", () => {
    expect(
      jobsPollInterval({ queued: 0, running: 1, done: 0, failed: 0 }),
    ).toBe(JOBS_POLL_ACTIVE_MS);
  });

  test("polls fast while work is queued", () => {
    expect(
      jobsPollInterval({ queued: 5, running: 0, done: 0, failed: 0 }),
    ).toBe(JOBS_POLL_ACTIVE_MS);
  });

  test("a failed-only count is still idle (failures aren't in-flight work)", () => {
    expect(
      jobsPollInterval({ queued: 0, running: 0, done: 1, failed: 2 }),
    ).toBe(JOBS_POLL_IDLE_MS);
  });

  test("idle polling is slower than active polling", () => {
    expect(JOBS_POLL_IDLE_MS).toBeGreaterThan(JOBS_POLL_ACTIVE_MS);
  });
});
