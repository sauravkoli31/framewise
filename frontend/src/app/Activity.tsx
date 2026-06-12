import { useState } from "react";
import { useActivityStream } from "../lib/useActivityStream";
import { formatDuration } from "../lib/format";
import { VirtualList } from "../components/VirtualList";
import { Badge } from "@/components/ui/badge";

const LEVEL = { error: "text-red-400", warn: "text-amber-300", info: "opacity-80" } as Record<string, string>;

function elapsed(startedAt: string | null): string {
  if (!startedAt) return "";
  const s = (Date.now() - new Date(startedAt).getTime()) / 1000;
  return s >= 0 ? formatDuration(s) : "";
}

export function Activity() {
  const { totals, running, recent, logs, connected } = useActivityStream();
  const [autoscroll, setAutoscroll] = useState(true);

  return (
    <div data-testid="activity" className="space-y-6 max-w-5xl">
      <div className="flex items-center gap-3">
        <h1 className="text-xl font-bold">Activity</h1>
        <Badge variant={connected ? "default" : "secondary"} className={connected ? "bg-brand text-black" : "opacity-60"}>
          {connected ? "live" : "polling"}
        </Badge>
        <span className="ml-auto text-xs opacity-70">
          {totals.running} running · {totals.queued} queued · {totals.done} done · <span className={totals.failed ? "text-red-400" : ""}>{totals.failed} failed</span>
        </span>
      </div>

      <section>
        <h2 className="text-sm font-semibold mb-2 opacity-80">Now processing</h2>
        {running.length === 0 ? <p className="text-sm opacity-50">Idle.</p> : (
          <ul className="space-y-1">
            {running.map((j) => (
              <li key={j.id} className="flex items-center gap-3 bg-card border rounded px-3 py-2 text-sm">
                <span className="inline-block w-2 h-2 rounded-full bg-brand animate-pulse" />
                <span className="font-medium">{j.type}</span>
                <span className="truncate opacity-80">{j.filename ?? (j.video_id ? `video ${j.video_id}` : "—")}</span>
                <span className="ml-auto opacity-50">{elapsed(j.started_at)}</span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h2 className="text-sm font-semibold mb-2 opacity-80">Recent</h2>
        <div className="text-sm divide-y divide-white/5">
          {recent.map((j) => (
            <div key={j.id} className="flex items-center gap-3 py-1.5">
              <span className="w-28 shrink-0">{j.type}</span>
              <span className="truncate flex-1 opacity-80">{j.filename ?? "—"}</span>
              <span className={`w-16 shrink-0 ${j.status === "failed" ? "text-red-400" : "opacity-60"}`}>{j.status}</span>
              {j.error && <span className="truncate max-w-[40%] text-red-400/80" title={j.error}>{j.error}</span>}
            </div>
          ))}
          {recent.length === 0 && <p className="opacity-50 py-1.5">No finished jobs yet.</p>}
        </div>
      </section>

      <section>
        <div className="flex items-center gap-2 mb-2">
          <h2 className="text-sm font-semibold opacity-80">Raw logs</h2>
          <label className="ml-auto text-xs flex items-center gap-1 opacity-70">
            <input type="checkbox" checked={autoscroll} onChange={(e) => setAutoscroll(e.target.checked)} />
            auto-scroll
          </label>
        </div>
        {/* VirtualList provides its own scroll container (height:100%), so the
            panel keeps the fixed height/visuals but no longer scrolls itself —
            only the visible window of log lines is mounted. */}
        <div data-testid="log-panel"
          className="h-72 bg-black/50 rounded p-2 font-mono text-xs leading-relaxed">
          {logs.length === 0 ? <p className="opacity-40">Waiting for activity…</p> : (
            <VirtualList items={logs} estimateSize={18} followOutput={autoscroll}
              renderItem={(l) => (
                <div key={l.id} className={LEVEL[l.level] ?? "opacity-80"}>
                  <span className="opacity-40">{l.created_at?.slice(11, 19) ?? ""}</span>{" "}
                  <span className="text-brand">{l.kind}</span>{" "}
                  {l.video_id ? <span className="opacity-50">v{l.video_id} </span> : null}
                  {l.message}
                </div>
              )} />
          )}
        </div>
      </section>
    </div>
  );
}
