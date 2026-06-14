import type { ProgressStep, ProgressVideo } from "./api/models";

export type VideoState = "running" | "done" | "pending" | "failed" | "invalid";

/** Short labels for the per-step UI (CLUSTER kept for type completeness). */
export const STEP_LABELS: Record<ProgressStep["name"], string> = {
  PROBE: "Probe",
  THUMBNAIL: "Thumbnail",
  SAMPLE_FRAMES: "Frames",
  DETECT_FACES: "Detect",
  CLUSTER: "Cluster",
};

/** Present-tense verb shown in the status line while a step runs. */
export const STEP_VERB: Record<ProgressStep["name"], string> = {
  PROBE: "Probing",
  THUMBNAIL: "Thumbnailing",
  SAMPLE_FRAMES: "Sampling frames",
  DETECT_FACES: "Detecting faces",
  CLUSTER: "Clustering",
};

/** CLUSTER is a sub-second bookkeeping pass — hidden from the Processing UI. */
export const HIDDEN_STEPS: ReadonlySet<ProgressStep["name"]> = new Set(["CLUSTER"]);

export function visibleSteps(v: ProgressVideo): ProgressStep[] {
  return v.steps.filter((s) => !HIDDEN_STEPS.has(s.name));
}

/** Collapse a video's steps into a single overall state. Priority order. */
export function videoState(v: ProgressVideo): VideoState {
  if (v.valid === false) return "invalid";
  const steps = visibleSteps(v);
  if (steps.some((s) => s.state === "failed")) return "failed";
  const current = v.current_step as ProgressStep["name"] | null;
  const runningCurrent = !!current && !HIDDEN_STEPS.has(current);
  if (runningCurrent || steps.some((s) => s.state === "running")) return "running";
  if (steps.length > 0 && steps.every((s) => s.state === "done")) return "done";
  return "pending";
}

/** Plain-English status: the running step verb, or a terminal word. */
export function statusLabel(v: ProgressVideo): string {
  switch (videoState(v)) {
    case "invalid": return "Invalid";
    case "failed": return "Failed";
    case "done": return "Done";
    case "pending": return "Queued";
    default: {
      const current = v.current_step as ProgressStep["name"] | null;
      return current ? STEP_VERB[current] : "Working";
    }
  }
}

/** 0–100 fill for the single progress track. */
export function progressPercent(v: ProgressVideo): number {
  const steps = visibleSteps(v);
  const total = steps.length;
  if (total === 0) return 0;
  switch (videoState(v)) {
    case "done": return 100;
    case "pending":
    case "invalid": return 0;
    default: {
      const done = steps.filter((s) => s.state === "done").length;
      return Math.round((100 * done) / total);
    }
  }
}

/** Tailwind text-color class per state. */
export function stateTextClass(st: VideoState): string {
  switch (st) {
    case "running": return "text-success";
    case "done": return "text-primary";
    case "failed": return "text-destructive";
    case "invalid": return "text-warning";
    default: return "text-muted-foreground";
  }
}

/** seconds -> "Xs" / "Xm Ys"; null/NaN/negative -> "". */
export function shortDuration(s: number | null | undefined): string {
  if (s == null || Number.isNaN(s) || s < 0) return "";
  if (s < 60) return `${Math.round(s)}s`;
  const m = Math.floor(s / 60);
  const sec = Math.round(s % 60);
  return sec > 0 ? `${m}m ${sec}s` : `${m}m`;
}

/** seconds -> "~Xs" / "~Xm Ys"; empty when not a positive duration. */
export function formatEta(s: number | null | undefined): string {
  const d = shortDuration(s);
  return d ? `~${d}` : "";
}
