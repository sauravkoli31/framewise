import type { ProcessingView } from "../hooks/useProcessingView";
import type { ProgressSource, ProgressVideo } from "../lib/api/models";
import { VideoProgressPoster } from "./VideoProgressPoster";
import { VideoProgressRow } from "./VideoProgressRow";

/**
 * One source rendered as a quiet divider (no card border) plus its videos in
 * the active view. `videos` is the already-paged subset; `source.counts`
 * supplies the full-source totals shown in the header.
 */
export function SourceSection({
  source,
  videos,
  view,
}: {
  source: ProgressSource;
  videos: ProgressVideo[];
  view: ProcessingView;
}) {
  const c = source.counts;
  return (
    <section className="space-y-3">
      <div className="flex items-center gap-3">
        <h2 className="text-eyebrow shrink-0">{source.label}</h2>
        <div className="h-px flex-1 bg-border" />
        <span className="shrink-0 text-[12px] text-muted-foreground tabular-nums">
          {c.detected === c.done &&
          c.done > 0 &&
          c.detected + c.invalid + c.pending >= c.discovered
            ? `${c.done}/${c.discovered} done`
            : `${c.detected}/${c.discovered} detected`}
        </span>
      </div>

      {source.invalid_files.length > 0 && (
        <div className="text-[13px] text-warning">
          <p className="mb-1">
            ⚠ {source.invalid_files.length} invalid file
            {source.invalid_files.length === 1 ? "" : "s"}
          </p>
          <ul
            data-testid="invalid-files"
            className="max-h-36 space-y-0.5 overflow-y-auto rounded-[10px] border border-border bg-card px-3 py-2"
          >
            {source.invalid_files.map((f) => (
              <li key={f.filename}>
                {f.filename} — {f.reason}
              </li>
            ))}
          </ul>
        </div>
      )}

      {view === "list" ? (
        <div className="flex flex-col">
          {videos.map((v) => (
            <VideoProgressRow key={v.id} video={v} />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(212px,1fr))] gap-4">
          {videos.map((v) => (
            <VideoProgressPoster key={v.id} video={v} />
          ))}
        </div>
      )}
    </section>
  );
}
