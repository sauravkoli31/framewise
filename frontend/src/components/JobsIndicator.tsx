import { useQuery } from "@tanstack/react-query";
import { Badge } from "@/components/ui/badge";
import { apiGet, qk } from "../lib/api/client";

interface Summary { totals: { queued: number; running: number; done: number; failed: number }; }

export function JobsIndicator() {
  const { data } = useQuery({
    queryKey: qk.jobsSummary,
    queryFn: () => apiGet<Summary>("/jobs/summary"),
    refetchInterval: 3000,
  });
  const t = data?.totals;
  const active = (t?.queued ?? 0) + (t?.running ?? 0);
  return (
    <span data-testid="jobs-indicator" className="ml-auto flex items-center gap-2">
      {active > 0
        ? <Badge variant="default" className="bg-brand text-black">● {active} processing</Badge>
        : <Badge variant="secondary" className="opacity-50">● idle</Badge>}
      {t && t.failed > 0 && <Badge variant="destructive">{t.failed} failed</Badge>}
    </span>
  );
}
