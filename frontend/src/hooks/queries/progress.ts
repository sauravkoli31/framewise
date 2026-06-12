import { useQuery } from "@tanstack/react-query";
import { fetchProgress } from "../../lib/api/client";

export const progressKeys = { snapshot: ["system", "progress"] as const };

export function useProgress() {
  return useQuery({
    queryKey: progressKeys.snapshot,
    queryFn: fetchProgress,
    refetchInterval: 1500,
  });
}
