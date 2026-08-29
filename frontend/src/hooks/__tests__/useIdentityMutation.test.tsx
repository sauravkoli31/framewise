import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { expect, test, vi } from "vitest";
import {
  RecentActionsProvider,
  useRecentActions,
} from "../../state/RecentActionsContext";
import { useIdentityMutation } from "../useIdentityMutation";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { mutations: { retry: false } },
  });
  return (
    <QueryClientProvider client={client}>
      <RecentActionsProvider>{children}</RecentActionsProvider>
    </QueryClientProvider>
  );
}

test("adds a recoverable action after success", async () => {
  const mutationFn = vi.fn(async (vars: { faceIds: number[] }) => ({
    undo_token: "undo-1",
    person_id: 1,
    vars,
  }));
  const { result } = renderHook(
    () => ({
      mutation: useIdentityMutation({
        mutationFn,
        describe: (_result, vars) => ({
          message: "Mom confirmed",
          detail: `${vars.faceIds.length} faces`,
        }),
        affectedPersonId: () => 1,
      }),
      recent: useRecentActions(),
    }),
    { wrapper },
  );
  await act(() => result.current.mutation.mutateAsync({ faceIds: [1, 2] }));
  expect(result.current.recent.actions[0]).toMatchObject({
    message: "Mom confirmed",
    detail: "2 faces",
    undoToken: "undo-1",
  });
});

test("preserves exact failed variables and retries them", async () => {
  const variables = { faceIds: [7, 8] };
  const mutationFn = vi
    .fn<(vars: typeof variables) => Promise<{ undo_token: string }>>()
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce({ undo_token: "undo-2" });
  const { result } = renderHook(
    () =>
      useIdentityMutation({
        mutationFn,
        describe: () => ({ message: "Confirmed", detail: "2 faces" }),
      }),
    { wrapper },
  );
  await act(async () => {
    await result.current.mutateAsync(variables).catch(() => undefined);
  });
  expect(result.current.lastVariables).toBe(variables);
  act(() => result.current.retryLast());
  await waitFor(() => expect(mutationFn).toHaveBeenCalledTimes(2));
  expect(mutationFn.mock.calls[1]?.[0]).toBe(variables);
});
