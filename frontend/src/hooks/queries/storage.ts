import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchSystemStorage } from "../../lib/api/client";

export const storageKeys = {
  snapshot: ["system", "storage"] as const,
};

/** Serve the persisted snapshot immediately and poll only while it refreshes. */
export function useSystemStorage() {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: storageKeys.snapshot,
    queryFn: () => fetchSystemStorage(),
    refetchInterval: ({ state }) =>
      state.data?.status === "refreshing" ? 1_000 : false,
    staleTime: Number.POSITIVE_INFINITY,
  });
  const refreshMutation = useMutation({
    mutationFn: () => fetchSystemStorage(true),
    onSuccess: (data) => queryClient.setQueryData(storageKeys.snapshot, data),
  });

  return {
    ...query,
    isFetching: query.isFetching || refreshMutation.isPending,
    refresh: refreshMutation.mutate,
  };
}
