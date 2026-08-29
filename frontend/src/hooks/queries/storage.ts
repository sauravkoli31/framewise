import { useQuery } from "@tanstack/react-query";
import { fetchSystemStorage } from "../../lib/api/client";

export const storageKeys = {
  snapshot: ["system", "storage"] as const,
};

/** Disk traversal is intentionally on-demand: load once, then refresh manually. */
export function useSystemStorage() {
  return useQuery({
    queryKey: storageKeys.snapshot,
    queryFn: fetchSystemStorage,
    staleTime: Number.POSITIVE_INFINITY,
  });
}
