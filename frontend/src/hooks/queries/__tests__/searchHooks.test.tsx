import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { expect, test } from "vitest";
import { server } from "../../../mocks/server";
import { useCreateSearch, useSearch } from "../people";

function makeWrapper() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
  }
  return { qc, Wrapper };
}

// ─── useSearch calls fetchSearch(id) ────────────────────────────────────────

test("useSearch(3) calls fetchSearch(3) — GET /people/searches/3", async () => {
  let fetchedPath: string | null = null;
  server.use(
    http.get("*/api/people/searches/3", ({ request }) => {
      fetchedPath = new URL(request.url).pathname;
      return HttpResponse.json({
        ok: true,
        data: {
          status: "ready",
          scanned: 10,
          total: 10,
          percent: 100,
          person_id: null,
          failure_reason: null,
          result: null,
        },
      });
    }),
  );

  const { Wrapper } = makeWrapper();
  const { result } = renderHook(() => useSearch(3), { wrapper: Wrapper });

  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  expect(fetchedPath).toContain("/api/people/searches/3");
  expect(result.current.data?.status).toBe("ready");
});

// ─── useCreateSearch calls createSearch ─────────────────────────────────────

test("useCreateSearch().mutateAsync({reference_ids:[1,2]}) calls POST /people/searches", async () => {
  let capturedBody: unknown = null;
  server.use(
    http.post("*/api/people/searches", async ({ request }) => {
      capturedBody = await request.json();
      return HttpResponse.json({
        ok: true,
        data: { search_id: 7, status: "pending", deduped: false },
      });
    }),
  );

  const { Wrapper } = makeWrapper();
  const { result } = renderHook(() => useCreateSearch(), { wrapper: Wrapper });

  await act(() => result.current.mutateAsync({ reference_ids: [1, 2] }));

  await waitFor(() => expect(result.current.isSuccess).toBe(true));
  expect(capturedBody).toEqual({ reference_ids: [1, 2] });
  expect(result.current.data?.search_id).toBe(7);
});

// ─── useSearch with null id does NOT fetch ───────────────────────────────────

test("useSearch(null) is disabled — no fetch fires", async () => {
  let fetchCount = 0;
  server.use(
    http.get("*/api/people/searches/*", () => {
      fetchCount++;
      return HttpResponse.json({ ok: true, data: {} });
    }),
  );

  const { Wrapper } = makeWrapper();
  const { result } = renderHook(() => useSearch(null), { wrapper: Wrapper });

  // Give it a tick to fire if it were going to
  await new Promise((r) => setTimeout(r, 50));
  expect(fetchCount).toBe(0);
  expect(result.current.fetchStatus).toBe("idle");
});

// ─── useSearch stops polling when status is "ready" ──────────────────────────

test("useSearch stops polling once status becomes ready", async () => {
  let callCount = 0;
  server.use(
    http.get("*/api/people/searches/5", () => {
      callCount++;
      const status = callCount === 1 ? "pending" : "ready";
      return HttpResponse.json({
        ok: true,
        data: {
          status,
          scanned: callCount === 1 ? 0 : 10,
          total: 10,
          percent: callCount === 1 ? 0 : 100,
          person_id: null,
          failure_reason: null,
          result: null,
        },
      });
    }),
  );

  const { Wrapper, qc } = makeWrapper();
  const { result } = renderHook(() => useSearch(5), { wrapper: Wrapper });

  await waitFor(() => expect(result.current.data?.status).toBe("pending"));

  // Trigger second fetch
  await act(() => qc.invalidateQueries({ queryKey: ["searches", 5] }));
  await waitFor(() => expect(result.current.data?.status).toBe("ready"));

  expect(callCount).toBe(2);
});
