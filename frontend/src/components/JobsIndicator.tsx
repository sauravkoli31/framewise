import { Badge } from "@/components/ui/badge";
import { useJobsSummary } from "../hooks/queries/jobs";

export function JobsIndicator() {
  const { data } = useJobsSummary();
  const t = data?.totals;
  const active = (t?.queued ?? 0) + (t?.running ?? 0);
  return (
    <span
      data-testid="jobs-indicator"
      className="ml-auto flex items-center gap-2"
    >
      {active > 0 ? (
        <Badge variant="default" className="bg-primary text-primary-foreground">
          ● {active} processing
        </Badge>
      ) : (
        <Badge variant="secondary" className="opacity-50">
          ● idle
        </Badge>
      )}
      {t && t.failed > 0 && (
        <Badge variant="destructive">{t.failed} failed</Badge>
      )}
    </span>
  );
}
