import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { expect, test } from "vitest";
import type { ClusterReviewItem } from "@/lib/api/models";
import { server } from "../../../mocks/server";
import { useReviewQueue } from "../review";

type ReviewPage = {
  items: ClusterReviewItem[];
  next_cursor: string | null;
  total: number;
};

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

test("useReviewQueue passes suggested_person to the API and returns its total", async () => {
  let seenUrl = "";
  server.use(
    http.get("*/api/clusters/review", ({ request }) => {
      seenUrl = request.url;
      return HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 4 },
      });
    }),
  );
  const { result } = renderHook(
    () => useReviewQueue({ person: 7, sort: "match" }),
    { wrapper },
  );
  await waitFor(() => expect(result.current.total).toBe(4));
  expect(seenUrl).toContain("suggested_person=7");
  expect(seenUrl).toContain("sort=match");
});

test("useReviewQueue exposes a stable helper that retries an initial failure", async () => {
  let attempts = 0;
  server.use(
    http.get("*/api/clusters/review", () => {
      attempts += 1;
      if (attempts === 1) {
        return HttpResponse.json(
          { ok: false, error: { code: "load_failed", message: "failed" } },
          { status: 500 },
        );
      }
      return HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 0 },
      });
    }),
  );

  const { result, rerender } = renderHook(() => useReviewQueue({}), {
    wrapper,
  });
  await waitFor(() => expect(result.current.isError).toBe(true));
  const refetch = result.current.refetch;
  rerender();
  expect(result.current.refetch).toBe(refetch);

  await refetch();

  await waitFor(() => expect(result.current.isError).toBe(false));
  expect(attempts).toBe(2);
});

test("useReviewQueue fetches another page only when explicitly requested", async () => {
  const requests: Array<string | null> = [];
  server.use(
    http.get("*/api/clusters/review", ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      requests.push(cursor);
      const pages: Record<string, ReviewPage> = {
        null: {
          items: [
            {
              cluster_id: 1,
              version: 1,
              size: 4,
              faces: 4,
              status: "ready",
              sample_crops: [],
              hero_sha: null,
              videos: 1,
            },
          ],
          next_cursor: "p2",
          total: 2,
        },
        p2: {
          items: [
            {
              cluster_id: 2,
              version: 1,
              size: 3,
              faces: 3,
              status: "ready",
              sample_crops: [],
              hero_sha: null,
              videos: 1,
            },
          ],
          next_cursor: null,
          total: 2,
        },
      };
      return HttpResponse.json({ ok: true, data: pages[cursor ?? "null"] });
    }),
  );

  const { result } = renderHook(() => useReviewQueue({}), { wrapper });
  await waitFor(() => expect(result.current.items).toHaveLength(1));
  expect(requests).toEqual([null]);
  expect(result.current.firstPageItems.map((item) => item.cluster_id)).toEqual([
    1,
  ]);
  expect(result.current.hasNextPage).toBe(true);

  const items = await result.current.fetchNextPage();

  expect(requests).toEqual([null, "p2"]);
  expect(items.map((item) => item.cluster_id)).toEqual([1, 2]);
  await waitFor(() => expect(result.current.items).toHaveLength(2));
});

test("useReviewQueue loadAll returns every page", async () => {
  const requests: Array<string | null> = [];
  server.use(
    http.get("*/api/clusters/review", ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      requests.push(cursor);
      const pages: Record<string, ReviewPage> = {
        null: {
          items: [
            {
              cluster_id: 1,
              version: 1,
              size: 3,
              faces: 3,
              status: "ready",
              sample_crops: [],
              hero_sha: null,
              videos: 1,
            },
          ],
          next_cursor: "p2",
          total: 3,
        },
        p2: {
          items: [
            {
              cluster_id: 2,
              version: 1,
              size: 2,
              faces: 2,
              status: "ready",
              sample_crops: [],
              hero_sha: null,
              videos: 1,
            },
          ],
          next_cursor: "p3",
          total: 3,
        },
        p3: {
          items: [
            {
              cluster_id: 3,
              version: 1,
              size: 1,
              faces: 1,
              status: "ready",
              sample_crops: [],
              hero_sha: null,
              videos: 1,
            },
          ],
          next_cursor: null,
          total: 3,
        },
      };
      return HttpResponse.json({ ok: true, data: pages[cursor ?? "null"] });
    }),
  );

  const { result } = renderHook(() => useReviewQueue({}), { wrapper });
  await waitFor(() => expect(requests).toEqual([null]));

  const items = await result.current.loadAll();

  expect(requests).toEqual([null, "p2", "p3"]);
  expect(items.map((item) => item.cluster_id)).toEqual([1, 2, 3]);
});

test("useReviewQueue loadAll rejects a later-page failure without losing loaded items", async () => {
  const requests: Array<string | null> = [];
  server.use(
    http.get("*/api/clusters/review", ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      requests.push(cursor);
      if (cursor === "p2") {
        return HttpResponse.json(
          {
            ok: false,
            error: { code: "page_failed", message: "Unable to load page p2" },
          },
          { status: 500 },
        );
      }
      return HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              cluster_id: 1,
              version: 1,
              size: 1,
              faces: 1,
              status: "ready",
              sample_crops: [],
              hero_sha: null,
              videos: 1,
            },
          ],
          next_cursor: "p2",
          total: 2,
        },
      });
    }),
  );

  const { result } = renderHook(() => useReviewQueue({}), { wrapper });
  await waitFor(() => expect(result.current.items).toHaveLength(1));

  await expect(result.current.loadAll()).rejects.toThrow(
    "Unable to load page p2",
  );

  expect(requests).toEqual([null, "p2"]);
  expect(result.current.items.map((item) => item.cluster_id)).toEqual([1]);
  await waitFor(() => expect(result.current.isFetchNextPageError).toBe(true));
});
