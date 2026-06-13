import type { ProgressVideo, ProgressStep } from "../lib/api/models";
import { artifactUrl, formatBytes, formatDuration } from "../lib/format";

/** Friendly labels for the five pipeline steps, in pipeline order. */
const STEP_LABELS: Record<ProgressStep["name"], string> = {
  PROBE: "Probe",
  THUMBNAIL: "Thumbnail",
  SAMPLE_FRAMES: "Frames",
  DETECT_FACES: "Detect",
  CLUSTER: "Cluster",
};

/** seconds -> "Xs" or "Xm Ys"; null/NaN/negative -> "". */
function shortDuration(s: number | null | undefined): string {
  if (s == null || Number.isNaN(s) || s < 0) return "";
  if (s < 60) return `${Math.round(s)}s`;
  const m = Math.floor(s / 60);
  const sec = Math.round(s % 60);
  return sec > 0 ? `${m}m ${sec}s` : `${m}m`;
}

/** Per-step bar colour by state. Done/running are filled with the primary accent
 *  (running additionally pulses), failed is destructive, pending is muted. */
function barClass(state: ProgressStep["state"]): string {
  switch (state) {
    case "done":
      return "bg-primary/70";
    case "running":
      return "bg-primary animate-pulse";
    case "failed":
      return "bg-destructive";
    default:
      return "bg-muted";
  }
}

export function VideoProgressCard({ video: v }: { video: ProgressVideo }) {
  const thumb = artifactUrl("thumbnails", v.thumbnail_sha);
  const invalid = v.valid === false;
  const active = !!v.current_step;
  const allDone = v.steps.length > 0 && v.steps.every((s) => s.state === "done");
  // Prefer the file extension (clean, e.g. "MKV") over ffprobe's raw, comma-listed
  // format_name; fall back to the container's first token when there's no extension.
  const ext = v.filename.includes(".") ? v.filename.split(".").pop() ?? null : null;
  const format = (ext || v.container?.split(",")[0] || null)?.toUpperCase() ?? null;
  const meta = [
    format,
    v.size != null ? formatBytes(v.size) : null,
    v.duration != null ? formatDuration(v.duration) : null,
    v.height != null ? `${v.height}p` : null,
  ].filter(Boolean) as string[];

  return (
    <div className="bg-card border border-border rounded-[10px] p-3">
      {/* Top: preview + title / metadata */}
      <div className="flex gap-3">
        <div className="aspect-video w-32 shrink-0 overflow-hidden rounded-md bg-muted">
          {thumb ? (
            <img src={thumb} alt={v.filename} loading="lazy" className="h-full w-full object-cover" />
          ) : (
            <div className="grid h-full w-full place-items-center text-[13px] text-muted-foreground">
              no preview
            </div>
          )}
        </div>

        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-semibold tracking-tight" title={v.filename}>
            {v.filename}
          </div>
          {meta.length > 0 && (
            <div className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-meta">
              {meta.map((m) => <span key={m}>{m}</span>)}
            </div>
          )}
          <div className="mt-1 text-[13px]">
            {invalid ? (
              <span className="text-destructive">invalid</span>
            ) : allDone ? (
              <span className="text-primary">done</span>
            ) : active ? (
              <span className="text-muted-foreground">
                {STEP_LABELS[v.current_step as ProgressStep["name"]] ?? v.current_step}
                {v.eta_seconds > 0 ? ` · ~${shortDuration(v.eta_seconds)} left` : ""}
              </span>
            ) : (
              <span className="text-muted-foreground">pending</span>
            )}
          </div>
        </div>
      </div>

      {/* Bottom: full-width segmented stepper (the progress bar) */}
      <div className="mt-3 flex gap-2">
        {v.steps.map((st) => {
          const filled = st.state === "done" || st.state === "running";
          const dur = shortDuration(st.duration_s);
          return (
            <div key={st.name} className="flex min-w-0 flex-1 flex-col gap-1">
              <div className={`h-1.5 w-full rounded-full transition-colors ${barClass(st.state)}`} />
              <div className="flex items-baseline justify-between gap-1">
                <span
                  className={`truncate text-eyebrow text-[13px] tracking-wide ${
                    st.state === "failed"
                      ? "text-destructive"
                      : filled
                      ? "text-foreground"
                      : "text-muted-foreground"
                  }`}
                >
                  {STEP_LABELS[st.name]}
                </span>
                {dur && (
                  <span className="shrink-0 text-[13px] text-muted-foreground tabular-nums">{dur}</span>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
