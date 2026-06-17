import type { ProgressVideo } from "../lib/api/models";
import {
  artifactUrl,
  formatBytes,
  formatContainer,
  formatDuration,
} from "../lib/format";
import {
  formatEta,
  progressPercent,
  stateTextClass,
  statusLabel,
  videoState,
} from "../lib/progress";

/** One video as a compact full-width row (List view). */
export function VideoProgressRow({ video: v }: { video: ProgressVideo }) {
  const thumb = artifactUrl("thumbnails", v.thumbnail_sha);
  const st = videoState(v);
  const pct = progressPercent(v);
  const showBar = st !== "pending" && st !== "invalid";
  const fillClass =
    st === "running"
      ? "fw-run-fill"
      : st === "failed"
        ? "bg-destructive"
        : "bg-primary";
  const meta = [
    formatContainer(v.filename, v.container),
    v.height != null ? `${v.height}p` : null,
    v.size != null ? formatBytes(v.size) : null,
    formatDuration(v.duration) || null,
  ].filter(Boolean) as string[];
  const right =
    st === "running"
      ? formatEta(v.eta_seconds)
      : st === "failed"
        ? "retry"
        : st === "done"
          ? "·"
          : "—";

  return (
    <div
      data-testid="progress-row"
      className="flex items-center gap-4 py-2.5 [&+&]:border-t [&+&]:border-border"
    >
      <div className="aspect-video w-14 shrink-0 overflow-hidden rounded-md bg-muted">
        {thumb ? (
          <img
            src={thumb}
            alt={v.filename}
            loading="lazy"
            className="h-full w-full object-cover"
          />
        ) : (
          <div className="grid h-full w-full place-items-center text-[11px] text-muted-foreground">
            —
          </div>
        )}
      </div>

      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium" title={v.filename}>
          {v.filename}
        </div>
        {meta.length > 0 && (
          <div className="mt-0.5 truncate text-[12px] text-muted-foreground">
            {meta.join(" · ")}
          </div>
        )}
      </div>

      <div className="flex w-[150px] shrink-0 flex-col gap-1.5 sm:w-[220px]">
        <div
          className={`flex items-center gap-1.5 text-[12px] font-semibold ${stateTextClass(st)}`}
        >
          <span
            className={`h-1.5 w-1.5 rounded-full bg-current ${st === "running" ? "animate-blink" : ""}`}
          />
          {statusLabel(v)}
        </div>
        <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
          {showBar && (
            <div
              className={`h-full rounded-full ${fillClass}`}
              style={{ width: `${pct}%` }}
            />
          )}
        </div>
      </div>

      <div
        className={`hidden w-16 shrink-0 text-right text-[12px] tabular-nums sm:block ${st === "running" ? "text-success" : "text-muted-foreground"}`}
      >
        {right}
      </div>
    </div>
  );
}
