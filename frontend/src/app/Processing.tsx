import { useProgressStream } from "../hooks/queries/progress";
import { SourceProgressCard } from "../components/SourceProgressCard";

export default function Processing() {
  const { data, isLoading } = useProgressStream();
  if (isLoading || !data) return <div className="p-6 text-muted-foreground">Loading…</div>;
  const t = data.totals;
  const active = data.sources.some((s) => s.videos.some((v) => v.current_step));
  return (
    <div className="space-y-6 p-6">
      <div className="flex items-baseline justify-between">
        <div>
          <p className="text-eyebrow mb-1">Scan</p>
          <h1 className="font-display text-2xl font-semibold tracking-tight">Processing</h1>
        </div>
        <span className="text-meta">
          {t.done}/{t.videos} videos · {t.invalid} invalid
          {!data.rates.calibrated && active ? " · estimating…" : ""}
          {active ? ` · ~${Math.max(0, Math.round(t.eta_seconds / 60))}m left` : " · idle"}
        </span>
      </div>
      {data.sources.length === 0
        ? <div className="text-muted-foreground">No sources yet.</div>
        : data.sources.map((s) => <SourceProgressCard key={s.id} source={s} />)}
    </div>
  );
}
