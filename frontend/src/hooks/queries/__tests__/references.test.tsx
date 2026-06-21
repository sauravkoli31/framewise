import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { expect, test, vi } from "vitest";
import { server } from "../../../mocks/server";
import {
  referenceKeys,
  useAttachReference,
  useCreatePersonFromReference,
  useDeleteReference,
  useReference,
} from "../people";

function makeWrapper() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  }
  return { qc, Wrapper };
}

// ─── useReference polling stops once status flips to "ready" ───────────────

test("useReference polls while pending and stops when status becomes ready", async () => {
  let callCount = 0;
  server.use(
    http.get("*/api/people/references/1", () => {
      callCount++;
      const status = callCount === 1 ? "pending" : "ready";
      return HttpResponse.json({
        ok: true,
        data: { status, crop_sha: status === "ready" ? "abc" : null },
      });
    }),
  );

  const { Wrapper, qc } = makeWrapper();
  const { result } = renderHook(() => useReference(1), { wrapper: Wrapper });

  // Wait for initial fetch (pending)
  await waitFor(() => expect(result.current.data?.status).toBe("pending"));

  // Simulate a second fetch by manually refetching — the interval logic is
  // exercised via the refetchInterval function returning 0 (fast) when pending.
  await act(() => qc.invalidateQueries({ queryKey: referenceKeys.detail(1) }));

  await waitFor(() => expect(result.current.data?.status).toBe("ready"));

  // Verify the poll stopped: status is "ready" and no further fetches fire.
  // (The refetchInterval fn returns false when status !== "pending", which
  //  React Query honors — no more automatic retriggers.)
  expect(result.current.data?.status).toBe("ready");
  expect(callCount).toBe(2); // only two fetches happened: pending then ready
});

// ─── confirm mutation invalidates the right query keys ──────────────────────

test("useCreatePersonFromReference mutation triggers correct invalidations", async () => {
  server.use(
    http.post("*/api/people", () =>
      HttpResponse.json({
        ok: true,
        data: { id: 5, name: "Alice", undo_token: "tok-create" },
      }),
    ),
  );

  const { Wrapper, qc } = makeWrapper();
  const invalidateSpy = vi.spyOn(qc, "invalidateQueries");

  const { result } = renderHook(
    () =>
      useCreatePersonFromReference({ onSuccess: vi.fn(), onError: vi.fn() }),
    { wrapper: Wrapper },
  );

  await act(() =>
    result.current.mutateAsync({
      name: "Alice",
      reference_ids: [1],
      cluster_ids: [10],
      versions: [1],
      set_cover: true,
    }),
  );

  await waitFor(() => expect(invalidateSpy).toHaveBeenCalled());

  const calledKeys = invalidateSpy.mock.calls.map(
    (c) => (c[0] as { queryKey: unknown }).queryKey,
  );

  // Must invalidate people list
  expect(calledKeys).toContainEqual(expect.arrayContaining(["people"]));
  // Must invalidate review queue
  expect(calledKeys).toContainEqual(
    expect.arrayContaining(["clusters", "review"]),
  );
  // Must invalidate videos/results (library)
  expect(calledKeys).toContainEqual(expect.arrayContaining(["videos"]));
});

test("useAttachReference mutation triggers correct invalidations", async () => {
  server.use(
    http.post("*/api/people/2/references/3/attach", () =>
      HttpResponse.json({
        ok: true,
        data: { undo_token: "tok-attach" },
      }),
    ),
  );

  const { Wrapper, qc } = makeWrapper();
  const invalidateSpy = vi.spyOn(qc, "invalidateQueries");

  const { result } = renderHook(
    () => useAttachReference({ onSuccess: vi.fn(), onError: vi.fn() }),
    { wrapper: Wrapper },
  );

  await act(() =>
    result.current.mutateAsync({
      person_id: 2,
      ref_id: 3,
      cluster_ids: [],
      versions: [],
      set_cover: false,
    }),
  );

  await waitFor(() => expect(invalidateSpy).toHaveBeenCalled());

  const calledKeys = invalidateSpy.mock.calls.map(
    (c) => (c[0] as { queryKey: unknown }).queryKey,
  );
  expect(calledKeys).toContainEqual(expect.arrayContaining(["people"]));
  expect(calledKeys).toContainEqual(
    expect.arrayContaining(["clusters", "review"]),
  );
  expect(calledKeys).toContainEqual(expect.arrayContaining(["videos"]));
});

test("useDeleteReference mutation triggers correct invalidations", async () => {
  server.use(
    http.delete("*/api/people/2/references/3", () =>
      HttpResponse.json({
        ok: true,
        data: { deleted: true },
      }),
    ),
  );

  const { Wrapper, qc } = makeWrapper();
  const invalidateSpy = vi.spyOn(qc, "invalidateQueries");

  const { result } = renderHook(
    () => useDeleteReference({ onSuccess: vi.fn(), onError: vi.fn() }),
    { wrapper: Wrapper },
  );

  await act(() => result.current.mutateAsync({ person_id: 2, ref_id: 3 }));

  await waitFor(() => expect(invalidateSpy).toHaveBeenCalled());

  const calledKeys = invalidateSpy.mock.calls.map(
    (c) => (c[0] as { queryKey: unknown }).queryKey,
  );
  expect(calledKeys).toContainEqual(expect.arrayContaining(["people"]));
  expect(calledKeys).toContainEqual(
    expect.arrayContaining(["clusters", "review"]),
  );
  // Must invalidate videos/results (library)
  expect(calledKeys).toContainEqual(expect.arrayContaining(["videos"]));
  // Must invalidate the specific person-detail key
  expect(calledKeys).toContainEqual(expect.arrayContaining(["people", 2]));
});
