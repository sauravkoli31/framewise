/**
 * Async rebuild client + progress hook tests.
 *
 * Covers:
 * 1. `rebuildSource` sends {mode:"rescan", confirm} in the POST body.
 * 2. `useRebuildProgress` polls while status starts with "rebuild_" and
 *    stops when status becomes "idle".
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { describe, expect, test, vi } from "vitest";
import { rebuildSource } from "../../../lib/api/client";
import { server } from "../../../mocks/server";
import {
  rebuildPollInterval,
  sourceKeys,
  useRebuildProgress,
} from "../sources";

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

// ── rebuildSource client function ───────────────────────────────────────────

describe("rebuildSource", () => {
  test("POSTs {mode:'rescan', confirm} to /api/sources/:id/rebuild", async () => {
    let capturedBody: unknown = null;
    server.use(
      http.post("/api/sources/1/rebuild", async ({ request }) => {
        capturedBody = await request.json();
        return HttpResponse.json({
          ok: true,
          data: { job_id: 42, status: "rebuild_purging" },
        });
      }),
    );

    const result = await rebuildSource(1, "REBUILD");
    expect(capturedBody).toEqual({ mode: "rescan", confirm: "REBUILD" });
    expect(result).toMatchObject({ job_id: 42, status: "rebuild_purging" });
  });

  test("sends the typed confirm string verbatim", async () => {
    let capturedBody: unknown = null;
    server.use(
      http.post("/api/sources/2/rebuild", async ({ request }) => {
        capturedBody = await request.json();
        return HttpResponse.json({
          ok: true,
          data: { job_id: 7, status: "rebuild_purging" },
        });
      }),
    );

    await rebuildSource(2, "WRONG");
    expect(capturedBody).toEqual({ mode: "rescan", confirm: "WRONG" });
  });

  test("surfaces ApiError on non-ok response", async () => {
    server.use(
      http.post("/api/sources/99/rebuild", () =>
        HttpResponse.json(
          {
            ok: false,
            error: { code: "confirm_required", message: "need REBUILD" },
          },
          { status: 400 },
        ),
      ),
    );
    await expect(rebuildSource(99, "")).rejects.toMatchObject({
      name: "ApiError",
      code: "confirm_required",
    });
  });
});

// ── useRebuildProgress hook ─────────────────────────────────────────────────

describe("useRebuildProgress", () => {
  test("polls while status starts with 'rebuild_' and transitions to idle", async () => {
    let callCount = 0;
    const responses = [
      {
        status: "rebuild_purging",
        op_job_id: 42,
        videos_total: 10,
        videos_ready: 0,
        paused_reason: null,
      },
      {
        status: "rebuild_purging",
        op_job_id: 42,
        videos_total: 10,
        videos_ready: 3,
        paused_reason: null,
      },
      {
        status: "idle",
        op_job_id: null,
        videos_total: 10,
        videos_ready: 10,
        paused_reason: null,
      },
    ];

    server.use(
      http.get("/api/sources/5/rebuild", () => {
        const data = responses[Math.min(callCount, responses.length - 1)];
        callCount++;
        return HttpResponse.json({ ok: true, data });
      }),
    );

    // Use a short refetch interval for this test
    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const testWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );

    const { result, unmount } = renderHook(
      () => useRebuildProgress(5, { enabled: true }),
      { wrapper: testWrapper },
    );

    // Initial fetch gives rebuild_purging
    await waitFor(() =>
      expect(result.current.data?.status).toBe("rebuild_purging"),
    );

    // Should have made at least one call
    expect(callCount).toBeGreaterThanOrEqual(1);

    // Manually trigger a refetch to simulate polling
    await qc.refetchQueries({ queryKey: ["sources", 5, "rebuild-progress"] });
    await waitFor(() => expect(callCount).toBeGreaterThanOrEqual(2));

    // Simulate the final "idle" response by doing one more refetch
    await qc.refetchQueries({ queryKey: ["sources", 5, "rebuild-progress"] });
    await waitFor(() => expect(result.current.data?.status).toBe("idle"));

    unmount();
  });

  test("invalidates the sources list when the poll flips to idle (I1)", async () => {
    // The progress poll observes the rebuild finishing (status -> idle). The hook
    // must invalidate sourceKeys.list ONCE on that transition so the stale
    // `rebuild_rescanning` row refetches its real status without a manual reload.
    let callCount = 0;
    const responses = [
      {
        status: "rebuild_rescanning",
        op_job_id: 42,
        videos_total: 10,
        videos_ready: 5,
        paused_reason: null,
      },
      {
        status: "idle",
        op_job_id: null,
        videos_total: 10,
        videos_ready: 10,
        paused_reason: null,
      },
    ];
    server.use(
      http.get("/api/sources/8/rebuild", () => {
        const data = responses[Math.min(callCount, responses.length - 1)];
        callCount++;
        return HttpResponse.json({ ok: true, data });
      }),
    );

    const qc = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const invalidateSpy = vi.spyOn(qc, "invalidateQueries");
    const testWrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );

    const { result, unmount } = renderHook(
      () => useRebuildProgress(8, { enabled: true }),
      { wrapper: testWrapper },
    );

    // First poll: still rescanning — must NOT invalidate the list yet.
    await waitFor(() =>
      expect(result.current.data?.status).toBe("rebuild_rescanning"),
    );
    expect(
      invalidateSpy.mock.calls.filter(
        (c) => c[0]?.queryKey === sourceKeys.list,
      ),
    ).toHaveLength(0);

    // Next poll returns idle -> the list must be invalidated exactly once.
    await qc.refetchQueries({ queryKey: ["sources", 8, "rebuild-progress"] });
    await waitFor(() => expect(result.current.data?.status).toBe("idle"));
    await waitFor(() =>
      expect(
        invalidateSpy.mock.calls.filter(
          (c) => c[0]?.queryKey === sourceKeys.list,
        ),
      ).toHaveLength(1),
    );

    // A further refetch that stays idle must NOT invalidate again (once-only).
    await qc.refetchQueries({ queryKey: ["sources", 8, "rebuild-progress"] });
    await new Promise((r) => setTimeout(r, 50));
    expect(
      invalidateSpy.mock.calls.filter(
        (c) => c[0]?.queryKey === sourceKeys.list,
      ),
    ).toHaveLength(1);

    unmount();
  });

  test("disabled when enabled:false — makes no fetch calls", async () => {
    let callCount = 0;
    server.use(
      http.get("/api/sources/6/rebuild", () => {
        callCount++;
        return HttpResponse.json({
          ok: true,
          data: {
            status: "idle",
            op_job_id: null,
            videos_total: 0,
            videos_ready: 0,
            paused_reason: null,
          },
        });
      }),
    );

    const { unmount } = renderHook(
      () => useRebuildProgress(6, { enabled: false }),
      { wrapper },
    );

    // Give a tick; no fetch should happen
    await new Promise((r) => setTimeout(r, 100));
    expect(callCount).toBe(0);
    unmount();
  });

  test("returns RebuildProgress fields correctly", async () => {
    server.use(
      http.get("/api/sources/7/rebuild", () =>
        HttpResponse.json({
          ok: true,
          data: {
            status: "rebuild_rescanning",
            op_job_id: 55,
            videos_total: 20,
            videos_ready: 5,
            paused_reason: null,
          },
        }),
      ),
    );

    const { result, unmount } = renderHook(
      () => useRebuildProgress(7, { enabled: true }),
      { wrapper },
    );

    await waitFor(() => expect(result.current.data?.status).toBeDefined());
    expect(result.current.data).toMatchObject({
      status: "rebuild_rescanning",
      op_job_id: 55,
      videos_total: 20,
      videos_ready: 5,
      paused_reason: null,
    });
    unmount();
  });

  test("refetchInterval returns 3000 while rebuild_purging", () => {
    // Pure unit tests of rebuildPollInterval — no network needed.
    expect(
      rebuildPollInterval({
        status: "rebuild_purging",
        op_job_id: 10,
        videos_total: 5,
        videos_ready: 0,
        paused_reason: null,
      }),
    ).toBe(3000);

    expect(
      rebuildPollInterval({
        status: "idle",
        op_job_id: null,
        videos_total: 5,
        videos_ready: 5,
        paused_reason: null,
      }),
    ).toBe(false);

    expect(rebuildPollInterval(undefined)).toBe(false);
  });
});
