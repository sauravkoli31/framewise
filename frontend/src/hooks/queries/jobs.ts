import { useQuery } from "@tanstack/react-query";
import { apiGet } from "../../lib/api/client";

interface JobsSummary {
  totals: { queued: number; running: number; done: number; failed: number };
}

/** Canonical jobs query keys — moved verbatim from client.ts `qk.jobsSummary`. */
export const jobKeys = {
  summary: ["jobs", "summary"] as const,
};

/** Jobs summary with 3-second polling — preserves the exact refetchInterval from JobsIndicator.tsx. */
export function useJobsSummary() {
  return useQuery({
    queryKey: jobKeys.summary,
    queryFn: () => apiGet<JobsSummary>("/jobs/summary"),
    refetchInterval: 3000,
  });
}
