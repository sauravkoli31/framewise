import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiGet, retryFailedJobs } from "../../lib/api/client";

interface JobsSummary {
  totals: { queued: number; running: number; done: number; failed: number };
}

/** Canonical jobs query keys — moved verbatim from client.ts `qk.jobsSummary`. */
export const jobKeys = {
  summary: ["jobs", "summary"] as const,
};

/** Poll fast while work is in flight, slowly when the library is settled. */
export const JOBS_POLL_ACTIVE_MS = 3000;
export const JOBS_POLL_IDLE_MS = 15000;

/**
 * Adaptive poll cadence for the jobs summary. The indicator lives in the app
 * shell (always mounted), so a constant 3s poll runs all session even when
 * nothing is processing. Poll fast only while there's queued/running work;
 * otherwise back off to a slow heartbeat that still notices newly-added work.
 */
export function jobsPollInterval(totals?: JobsSummary["totals"]): number {
  const active = (totals?.queued ?? 0) + (totals?.running ?? 0) > 0;
  return active ? JOBS_POLL_ACTIVE_MS : JOBS_POLL_IDLE_MS;
}

/** Jobs summary with adaptive polling (fast while active, slow when idle). */
export function useJobsSummary() {
  return useQuery({
    queryKey: jobKeys.summary,
    queryFn: () => apiGet<JobsSummary>("/jobs/summary"),
    refetchInterval: (query) => jobsPollInterval(query.state.data?.totals),
  });
}

/** Requeue all failed jobs; refresh the summary so the failed count updates. */
export function useRetryFailedJobs(opts?: {
  onSuccess?: (requeued: number) => void;
  onError?: (e: unknown) => void;
}) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: retryFailedJobs,
    onSuccess: (data) => {
      void qc.invalidateQueries({ queryKey: jobKeys.summary });
      opts?.onSuccess?.(data.requeued);
    },
    onError: opts?.onError,
  });
}
