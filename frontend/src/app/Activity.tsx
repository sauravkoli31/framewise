import { useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { VirtualList } from "../components/VirtualList";
import { useRetryFailedJobs } from "../hooks/queries/jobs";
import { formatDuration } from "../lib/format";
import { useActivityStream } from "../lib/useActivityStream";

const LEVEL = {
  error: "text-destructive",
  warn: "text-amber-400",
  info: "opacity-80",
} as Record<string, string>;

function elapsed(startedAt: string | null): string {
  if (!startedAt) return "";
  const s = (Date.now() - new Date(startedAt).getTime()) / 1000;
  return s >= 0 ? formatDuration(s) : "";
}

export function Activity() {
  const { totals, running, recent, logs, connected } = useActivityStream();
  const [autoscroll, setAutoscroll] = useState(true);
  const retry = useRetryFailedJobs({
    onSuccess: (n) =>
      toast.success(
        n > 0
          ? `Requeued ${n} failed job${n === 1 ? "" : "s"}`
          : "No failed jobs to retry",
      ),
    onError: (e) => toast.error(`Retry failed: ${(e as Error).message}`),
  });

  return (
    <div data-testid="activity" className="space-y-8 max-w-5xl">
      {/* Page header */}
      <div>
        <p className="text-eyebrow mb-1">Monitor</p>
        <div className="flex items-center gap-3">
          <h1 className="font-display text-2xl font-semibold tracking-tight">
            Activity
          </h1>
          <Badge
            variant="outline"
            className={
              connected
                ? "bg-primary/15 text-primary border-primary/30"
                : "bg-muted text-muted-foreground"
            }
          >
            {connected ? "live" : "polling"}
          </Badge>
          <span className="ml-auto text-meta tabular-nums">
            {totals.running} running &middot; {totals.queued} queued &middot;{" "}
            {totals.done} done &middot;{" "}
            <span className={totals.failed ? "text-destructive" : ""}>
              {totals.failed} failed
            </span>
          </span>
          {totals.failed > 0 && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => retry.mutate()}
              disabled={retry.isPending}
            >
              {retry.isPending ? "Retrying…" : `Retry ${totals.failed} failed`}
            </Button>
          )}
        </div>
      </div>

      {/* Now processing */}
      <section>
        <h2 className="text-eyebrow mb-3">Now processing</h2>
        {running.length === 0 ? (
          <p className="text-sm text-muted-foreground">Idle.</p>
        ) : (
          <ul className="bg-card border border-border rounded-[10px] divide-y divide-border overflow-hidden">
            {running.map((j) => (
              <li
                key={j.id}
                className="flex items-center gap-3 px-4 py-2.5 text-sm"
              >
                <span className="inline-block w-2 h-2 rounded-full bg-primary animate-pulse shrink-0" />
                <span className="font-medium">{j.type}</span>
                <span className="truncate text-muted-foreground">
                  {j.filename ?? (j.video_id ? `video ${j.video_id}` : "—")}
                </span>
                <span className="ml-auto text-meta shrink-0">
                  {elapsed(j.started_at)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* Recent */}
      <section>
        <h2 className="text-eyebrow mb-3">Recent</h2>
        <div className="bg-card border border-border rounded-[10px] overflow-hidden">
          {recent.length === 0 ? (
            <p className="text-sm text-muted-foreground px-4 py-3">
              No finished jobs yet.
            </p>
          ) : (
            <div className="text-sm divide-y divide-border">
              {recent.map((j) => (
                <div key={j.id} className="flex items-center gap-3 px-4 py-2.5">
                  <span className="w-28 shrink-0 font-medium">{j.type}</span>
                  <span className="truncate flex-1 text-muted-foreground">
                    {j.filename ?? "—"}
                  </span>
                  <span
                    className={`w-16 shrink-0 text-meta ${j.status === "failed" ? "text-destructive" : ""}`}
                  >
                    {j.status}
                  </span>
                  {j.error && (
                    <span
                      className="truncate max-w-[40%] text-destructive/80"
                      title={j.error}
                    >
                      {j.error}
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </section>

      {/* Raw logs */}
      <section>
        <div className="flex items-center gap-2 mb-3">
          <h2 className="text-eyebrow">Raw logs</h2>
          <label className="ml-auto text-meta flex items-center gap-1.5 cursor-pointer">
            <input
              type="checkbox"
              checked={autoscroll}
              onChange={(e) => setAutoscroll(e.target.checked)}
            />
            auto-scroll
          </label>
        </div>
        {/* VirtualList provides its own scroll container (height:100%), so the
            panel keeps the fixed height/visuals but no longer scrolls itself —
            only the visible window of log lines is mounted. */}
        <div
          data-testid="log-panel"
          className="h-72 bg-card border border-border rounded-[10px] p-3 font-sans tabular-nums text-[13px] leading-relaxed overflow-hidden"
        >
          {logs.length === 0 ? (
            <p className="text-muted-foreground opacity-60">
              Waiting for activity…
            </p>
          ) : (
            <VirtualList
              items={logs}
              estimateSize={18}
              followOutput={autoscroll}
              renderItem={(l) => (
                <div key={l.id} className={LEVEL[l.level] ?? "opacity-80"}>
                  <span className="text-meta">
                    {l.created_at?.slice(11, 19) ?? ""}
                  </span>{" "}
                  <span className="text-primary">{l.kind}</span>{" "}
                  {l.video_id ? (
                    <span className="text-muted-foreground">
                      v{l.video_id}{" "}
                    </span>
                  ) : null}
                  {l.message}
                </div>
              )}
            />
          )}
        </div>
      </section>
    </div>
  );
}
