import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { expect, test } from "vitest";
import { server } from "../../../mocks/server";
import { useReviewQueue } from "../review";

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
  const { result } = renderHook(() => useReviewQueue(7), { wrapper });
  await waitFor(() => expect(result.current.total).toBe(4));
  expect(seenUrl).toContain("suggested_person=7");
});
