import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { expect, test } from "vitest";
import { server } from "../../mocks/server";
import {
  RecentActionsProvider,
  useRecentActions,
} from "../RecentActionsContext";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return (
    <QueryClientProvider client={client}>
      <RecentActionsProvider>{children}</RecentActionsProvider>
    </QueryClientProvider>
  );
}

test("keeps the ten newest actions in newest-first order", () => {
  const { result } = renderHook(useRecentActions, { wrapper });
  act(() => {
    for (let index = 0; index < 12; index += 1)
      result.current.addAction({
        message: `Action ${index}`,
        detail: `${index} faces`,
        undoToken: `token-${index}`,
      });
  });
  expect(result.current.actions).toHaveLength(10);
  expect(result.current.actions[0]?.message).toBe("Action 11");
  expect(result.current.actions[9]?.message).toBe("Action 2");
});

test("marks a successful undo as undone", async () => {
  const { result } = renderHook(useRecentActions, { wrapper });
  let id = "";
  act(() => {
    id = result.current.addAction({
      message: "Mom confirmed",
      detail: "4 faces",
      undoToken: "undo-1",
    });
  });
  await act(() => result.current.undoActionById(id));
  expect(result.current.actions[0]?.state).toBe("undone");
});

test("keeps a rejected undo visible as unavailable", async () => {
  server.use(
    http.post("*/api/actions/undo", () =>
      HttpResponse.json(
        { ok: false, error: { code: "expired", message: "Undo expired" } },
        { status: 409 },
      ),
    ),
  );
  const { result } = renderHook(useRecentActions, { wrapper });
  let id = "";
  act(() => {
    id = result.current.addAction({
      message: "Dad confirmed",
      detail: "2 faces",
      undoToken: "undo-2",
    });
  });
  await act(() => result.current.undoActionById(id));
  expect(result.current.actions[0]?.state).toBe("unavailable");
  expect(result.current.actions[0]?.error).toBe("Undo expired");
});
