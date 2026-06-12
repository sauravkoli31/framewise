import { useState } from "react";
import type { ProgressSource } from "../lib/api/models";
import { VideoProgressCard } from "./VideoProgressCard";

const fmt = (s: number) => (s <= 0 ? "done" : s < 60 ? `~${Math.round(s)}s left`
  : `~${Math.floor(s / 60)}m ${Math.round(s % 60)}s left`);

export function SourceProgressCard({ source }: { source: ProgressSource }) {
  const [open, setOpen] = useState(true);
  const c = source.counts;
  return (
    <div className="rounded-lg border bg-card p-4">
      <div className="flex items-center justify-between">
        <button className="font-medium" onClick={() => setOpen((v) => !v)}>{source.label}</button>
        <span className="text-sm text-muted-foreground">
          {c.done}/{c.discovered} done · {c.valid} valid · {c.invalid} invalid · {fmt(source.eta_seconds)}
        </span>
      </div>
      <div className="mt-2 h-2 w-full overflow-hidden rounded bg-muted">
        <div className="h-full bg-brand transition-[width]" style={{ width: `${source.percent_done}%` }} />
      </div>
      {source.invalid_files.length > 0 && (
        <ul className="mt-2 text-xs text-red-500">
          {source.invalid_files.map((f) => <li key={f.filename}>⚠ {f.filename} — {f.reason}</li>)}
        </ul>
      )}
      {open && source.videos.length > 0 && (
        <div className="mt-3 grid gap-3 [grid-template-columns:repeat(auto-fill,minmax(min(100%,30rem),1fr))]">
          {source.videos.map((v) => <VideoProgressCard key={v.id} video={v} />)}
        </div>
      )}
    </div>
  );
}
