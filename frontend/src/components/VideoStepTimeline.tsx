import type { ProgressVideo } from "../lib/api/models";

const STATE_CLASS: Record<string, string> = {
  done: "bg-brand text-white",
  running: "bg-amber-500 text-white animate-pulse",
  failed: "bg-red-600 text-white",
  pending: "bg-muted text-muted-foreground",
};
const fmt = (s: number) => (s < 60 ? `${Math.round(s)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`);

export function VideoStepTimeline({ video }: { video: ProgressVideo }) {
  return (
    <div className="flex items-center gap-3 py-1.5">
      <span className="w-48 truncate text-sm" title={video.filename}>{video.filename}</span>
      <div className="flex flex-1 flex-wrap gap-1">
        {video.steps.map((st) => (
          <span key={st.name}
                className={`rounded px-2 py-0.5 text-[11px] ${STATE_CLASS[st.state] ?? STATE_CLASS.pending}`}>
            {st.name.replace("_", " ").toLowerCase()}
            {st.duration_s != null ? ` ${fmt(st.duration_s)}` : ""}
          </span>
        ))}
      </div>
      <span className="w-20 text-right text-xs text-muted-foreground">
        {video.current_step ? `~${fmt(video.eta_seconds)} left` : video.valid === false ? "invalid" : ""}
      </span>
    </div>
  );
}
