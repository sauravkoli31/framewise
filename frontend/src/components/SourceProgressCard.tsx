import { useState } from "react";
import type { ProgressSource } from "../lib/api/models";
import { VideoProgressCard } from "./VideoProgressCard";

const fmt = (s: number) => (s <= 0 ? "done" : s < 60 ? `~${Math.round(s)}s left`
  : `~${Math.floor(s / 60)}m ${Math.round(s % 60)}s left`);

export function SourceProgressCard({ source }: { source: ProgressSource }) {
  const [open, setOpen] = useState(true);
  const c = source.counts;
  return (
    <div className="bg-card border border-border rounded-[10px] p-4">
      <div className="flex items-center justify-between gap-4">
        <button
          type="button"
          className="font-display font-semibold tracking-tight hover:text-primary transition-colors"
          onClick={() => setOpen((v) => !v)}
        >
          {source.label}
        </button>
        <span className="text-meta shrink-0">
          {c.done}/{c.discovered} done · {c.valid} valid · {c.invalid} invalid · {fmt(source.eta_seconds)}
        </span>
      </div>
      <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-muted">
        <div className="h-full bg-primary transition-[width] duration-300" style={{ width: `${source.percent_done}%` }} />
      </div>
      {source.invalid_files.length > 0 && (
        <ul className="mt-2 text-[13px] text-destructive">
          {source.invalid_files.map((f) => <li key={f.filename}>⚠ {f.filename} — {f.reason}</li>)}
        </ul>
      )}
      {open && source.videos.length > 0 && (
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-4">
          {source.videos.map((v) => <VideoProgressCard key={v.id} video={v} />)}
        </div>
      )}
    </div>
  );
}
