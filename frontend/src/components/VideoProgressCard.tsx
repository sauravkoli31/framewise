import type { ProgressVideo, ProgressStep } from "../lib/api/models";
import { artifactUrl } from "../lib/format";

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

/** Per-step bar colour by state. Done/running are filled with the brand accent
 *  (running additionally pulses), failed is red, pending is muted. */
function barClass(state: ProgressStep["state"]): string {
  switch (state) {
    case "done":
      return "bg-brand";
    case "running":
      return "bg-brand animate-pulse";
    case "failed":
      return "bg-red-600";
    default:
      return "bg-border";
  }
}

export function VideoProgressCard({ video: v }: { video: ProgressVideo }) {
  const thumb = artifactUrl("thumbnails", v.thumbnail_sha);
  const invalid = v.valid === false;
  const active = !!v.current_step;
  const allDone = v.steps.length > 0 && v.steps.every((s) => s.state === "done");

  return (
    <div className="flex gap-3 rounded-lg border bg-card p-3">
      {/* Thumbnail anchor (16:9) */}
      <div className="aspect-video w-40 shrink-0 overflow-hidden rounded bg-muted">
        {thumb ? (
          <img
            src={thumb}
            alt={v.filename}
            loading="lazy"
            className="h-full w-full object-cover"
          />
        ) : (
          <div className="grid h-full w-full place-items-center text-[11px] text-muted-foreground">
            no preview
          </div>
        )}
      </div>

      {/* Right column: name, stepper, status line */}
      <div className="flex min-w-0 flex-1 flex-col justify-between gap-2 py-0.5">
        <div className="truncate text-sm font-medium" title={v.filename}>
          {v.filename}
        </div>

        {/* Segmented stepper — one thin bar + label per step */}
        <div className="flex gap-2">
          {v.steps.map((st) => {
            const filled = st.state === "done" || st.state === "running";
            const dur = shortDuration(st.duration_s);
            return (
              <div key={st.name} className="flex min-w-0 flex-1 flex-col gap-1">
                <div
                  className={`h-1 w-full rounded-full transition-colors ${barClass(st.state)}`}
                />
                <div className="flex items-baseline justify-between gap-1">
                  <span
                    className={`truncate text-xs ${
                      st.state === "failed"
                        ? "text-red-500"
                        : filled
                        ? "text-foreground"
                        : "text-muted-foreground"
                    }`}
                  >
                    {STEP_LABELS[st.name]}
                  </span>
                  {dur && (
                    <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                      {dur}
                    </span>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {/* Per-video status / ETA line */}
        <div className="text-xs text-muted-foreground">
          {invalid ? (
            <span className="text-red-500">invalid</span>
          ) : allDone ? (
            <span className="text-brand">done</span>
          ) : active ? (
            <span>
              {STEP_LABELS[v.current_step as ProgressStep["name"]] ?? v.current_step}
              {v.eta_seconds > 0 ? ` · ~${shortDuration(v.eta_seconds)} left` : ""}
            </span>
          ) : (
            <span>pending</span>
          )}
        </div>
      </div>
    </div>
  );
}
