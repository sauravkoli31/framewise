import { useQuery } from "@tanstack/react-query";
import { apiGet, queryKeys } from "../lib/api/client";

interface Summary { totals: { queued: number; running: number; done: number; failed: number }; }

export function JobsIndicator() {
  const { data } = useQuery({
    queryKey: queryKeys.jobsSummary,
    queryFn: () => apiGet<Summary>("/jobs/summary"),
    refetchInterval: 3000,
  });
  const t = data?.totals;
  const active = (t?.queued ?? 0) + (t?.running ?? 0);
  return (
    <span data-testid="jobs-indicator" className="ml-auto text-xs px-2 py-1 rounded bg-surface">
      {active > 0
        ? <span className="text-accent">● {active} processing</span>
        : <span className="opacity-50">● idle</span>}
      {t && t.failed > 0 && <span className="ml-2 text-red-400">{t.failed} failed</span>}
    </span>
  );
}
