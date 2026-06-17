import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { expect, test } from "vitest";
import { server } from "../../../mocks/server";
import { useContinueWatching, useLibraryStats } from "../library";

function wrapper({ children }: { children: ReactNode }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={qc}>{children}</QueryClientProvider>;
}

test("useLibraryStats returns the stat counts", async () => {
  server.use(
    http.get("*/api/library/stats", () =>
      HttpResponse.json({
        ok: true,
        data: { videos: 248, faces: 1204, people: 37 },
      }),
    ),
  );
  const { result } = renderHook(() => useLibraryStats(), { wrapper });
  await waitFor(() => expect(result.current.data?.faces).toBe(1204));
});

test("useContinueWatching unwraps the item", async () => {
  server.use(
    http.get("*/api/library/continue", () =>
      HttpResponse.json({
        ok: true,
        data: {
          item: {
            id: 5,
            filename: "x.mp4",
            thumb_sha: null,
            duration: 100,
            position_s: 42,
            people: [],
          },
        },
      }),
    ),
  );
  const { result } = renderHook(() => useContinueWatching(), { wrapper });
  await waitFor(() => expect(result.current.data?.item?.id).toBe(5));
});
