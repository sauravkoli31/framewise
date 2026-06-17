import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchPeople, renamePerson } from "../../lib/api/client";

/** Canonical people query key — moved verbatim from client.ts `qk.people`. */
export const peopleKeys = {
  list: ["people"] as const,
};

export function usePeople() {
  return useQuery({ queryKey: peopleKeys.list, queryFn: fetchPeople });
}

export function useRenamePerson(opts?: {
  onSuccess?: () => void;
  onError?: (e: unknown) => void;
}) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) =>
      renamePerson(id, name),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: peopleKeys.list });
      opts?.onSuccess?.();
    },
    onError: opts?.onError,
  });
}
