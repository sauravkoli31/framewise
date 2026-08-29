import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { expect, test, vi } from "vitest";
import { server } from "../../../mocks/server";
import {
  identityKeys,
  invalidateIdentityQueries,
  useIdentityAttention,
} from "../identity";

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

test("useIdentityAttention returns the likely people lane", async () => {
  server.use(
    http.get("*/api/identity/attention", () =>
      HttpResponse.json({
        ok: true,
        data: {
          summary: {
            review_total: 2,
            confident_total: 1,
            people_missing_references: 0,
          },
          likely_people: [
            {
              person_id: 1,
              name: "Mom",
              cover_crop_sha: "aa",
              group_count: 1,
              top_confidence: "strong",
            },
          ],
          missing_references: [],
        },
      }),
    ),
  );
  const { result } = renderHook(() => useIdentityAttention(), { wrapper });
  await waitFor(() =>
    expect(result.current.data?.likely_people[0]?.name).toBe("Mom"),
  );
});

test("invalidateIdentityQueries refreshes all identity consumers", () => {
  const qc = new QueryClient();
  const spy = vi.spyOn(qc, "invalidateQueries");
  invalidateIdentityQueries(qc, 7);
  const keys = spy.mock.calls.map((call) => call[0]?.queryKey);
  expect(keys).toContainEqual(identityKeys.attention);
  expect(keys).toContainEqual(["clusters", "review"]);
  expect(keys).toContainEqual(["clusters", "review", "summary"]);
  expect(keys).toContainEqual(["people"]);
  expect(keys).toContainEqual(["people", 7]);
});
