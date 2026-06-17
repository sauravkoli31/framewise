import type { ProgressStep, ProgressVideo } from "../lib/api/models";
import { artifactUrl, formatDuration } from "../lib/format";
import {
  formatEta,
  progressPercent,
  STEP_VERB,
  stateTextClass,
  statusLabel,
  videoState,
} from "../lib/progress";

/** One video as a thumbnail-forward poster card (Grid view). */
export function VideoProgressPoster({ video: v }: { video: ProgressVideo }) {
  const thumb = artifactUrl("thumbnails", v.thumbnail_sha);
  const st = videoState(v);
  const pct = progressPercent(v);
  const showBar = st !== "pending" && st !== "invalid";
  const fill =
    st === "running"
      ? "bg-success"
      : st === "failed"
        ? "bg-destructive"
        : "bg-primary";
  const dur = formatDuration(v.duration);
  const current = v.current_step as ProgressStep["name"] | null;
  const sub =
    st === "running" && current
      ? `${STEP_VERB[current] ?? "Working"} · ${formatEta(v.eta_seconds)}`
      : statusLabel(v);

  return (
    <div
      data-testid="progress-poster"
      className="group overflow-hidden rounded-[12px] border border-border bg-card transition hover:-translate-y-[3px] hover:border-hair2"
    >
      <div className="relative aspect-video bg-tile">
        {thumb ? (
          <img
            src={thumb}
            alt={v.filename}
            loading="lazy"
            className="h-full w-full object-cover"
          />
        ) : (
          <div className="grid h-full w-full place-items-center text-[13px] text-muted-foreground">
            no preview
          </div>
        )}
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-background/80 to-transparent" />
        <span
          className={`absolute left-2 top-2 inline-flex items-center gap-1.5 rounded-md bg-background/70 px-2 py-1 text-[11px] font-bold uppercase tracking-wide backdrop-blur-sm ${stateTextClass(st)}`}
        >
          <span
            className={`h-1.5 w-1.5 rounded-full bg-current ${st === "running" ? "animate-blink" : ""}`}
          />
          {statusLabel(v)}
        </span>
        {dur && (
          <span className="absolute bottom-2 right-2 rounded-md bg-background/70 px-1.5 py-0.5 text-[11px] font-medium tabular-nums">
            {dur}
          </span>
        )}
        {showBar && (
          <div className="absolute inset-x-0 bottom-0 h-1 bg-white/15">
            <div className={`h-full ${fill}`} style={{ width: `${pct}%` }} />
          </div>
        )}
      </div>
      <div className="p-3">
        <div className="truncate text-sm font-medium" title={v.filename}>
          {v.filename}
        </div>
        <div
          className={`mt-1 flex items-center gap-1.5 text-[12px] ${stateTextClass(st)}`}
        >
          <span
            className={`h-1.5 w-1.5 rounded-full bg-current ${st === "running" ? "animate-blink" : ""}`}
          />
          {sub}
        </div>
      </div>
    </div>
  );
}
