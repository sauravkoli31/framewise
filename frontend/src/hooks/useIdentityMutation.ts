import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { invalidateIdentityQueries } from "./queries/identity";
import { useRecentActions } from "../state/RecentActionsContext";

interface UndoResult {
  undo_token: string;
}

export function useIdentityMutation<TData extends UndoResult, TVariables>({
  mutationFn,
  describe,
  affectedPersonId,
  onSuccess,
  onError,
}: {
  mutationFn: (variables: TVariables) => Promise<TData>;
  describe: (
    result: TData,
    variables: TVariables,
  ) => { message: string; detail: string };
  affectedPersonId?: (
    result: TData,
    variables: TVariables,
  ) => number | undefined;
  onSuccess?: (result: TData, variables: TVariables) => void;
  onError?: (error: unknown, variables: TVariables) => void;
}) {
  const queryClient = useQueryClient();
  const { addAction } = useRecentActions();
  const [lastVariables, setLastVariables] = useState<TVariables | null>(null);
  const mutation = useMutation({
    mutationFn,
    onMutate: (variables) => setLastVariables(variables),
    onSuccess: (result, variables) => {
      const description = describe(result, variables);
      addAction({ ...description, undoToken: result.undo_token });
      invalidateIdentityQueries(
        queryClient,
        affectedPersonId?.(result, variables),
      );
      onSuccess?.(result, variables);
    },
    onError,
  });

  const retryLast = useCallback(() => {
    if (lastVariables != null) mutation.mutate(lastVariables);
  }, [lastVariables, mutation]);

  return { ...mutation, lastVariables, retryLast };
}
