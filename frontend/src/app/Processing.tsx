import { useCallback } from "react";
import { useSearchParams } from "react-router-dom";
import { useProgressStream } from "../hooks/queries/progress";
import { useProcessingView } from "../hooks/useProcessingView";
import { ProcessingViewToggle } from "../components/ProcessingViewToggle";
import { SourceSection } from "../components/SourceSection";
import { Pagination } from "../components/Pagination";
import { pageCount, pageSlice } from "../lib/pagination";
import type { ProgressSource, ProgressVideo } from "../lib/api/models";

const PAGE_SIZE = 24;

export default function Processing() {
  const { data, isLoading } = useProgressStream();
  const [view, setView] = useProcessingView();
  const [params, setParams] = useSearchParams();

  const setPage = useCallback(
    (next: number) => {
      setParams(
        (prev) => {
          const p = new URLSearchParams(prev);
          if (next > 1) p.set("page", String(next));
          else p.delete("page");
          return p;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  if (isLoading || !data) return <div className="py-6 text-muted-foreground">Loading…</div>;

  const t = data.totals;
  const active = data.sources.some((s) => s.videos.some((v) => v.current_step));

  // Flatten: source order preserved, videos in snapshot order.
  const flat: { video: ProgressVideo; source: ProgressSource }[] = [];
  for (const s of data.sources) for (const v of s.videos) flat.push({ video: v, source: s });

  const pages = pageCount(flat.length, PAGE_SIZE);
  const page = Math.min(Math.max(1, Math.floor(Number(params.get("page")) || 1)), pages);
  const slice = pageSlice(flat, page, PAGE_SIZE);

  // Group the page slice into consecutive same-source runs.
  const groups: { source: ProgressSource; videos: ProgressVideo[] }[] = [];
  for (const { video, source } of slice) {
    const last = groups[groups.length - 1];
    if (last && last.source.id === source.id) last.videos.push(video);
    else groups.push({ source, videos: [video] });
  }

  const start = flat.length === 0 ? 0 : (page - 1) * PAGE_SIZE + 1;
  const end = Math.min(page * PAGE_SIZE, flat.length);

  return (
    <div className="space-y-6 py-6 mx-[calc(50%_-_50vw)] px-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-eyebrow mb-1">Scan</p>
          <h1 className="font-display text-2xl font-semibold tracking-tight">Processing</h1>
        </div>
        <div className="flex items-center gap-4">
          <span className="text-meta">
            {t.done}/{t.videos} done · {t.invalid} invalid
            {!data.rates.calibrated && active ? " · estimating…" : ""}
            {active
              ? ` · ~${t.eta_seconds < 60 ? `${Math.max(0, Math.round(t.eta_seconds))}s` : `${Math.round(t.eta_seconds / 60)}m`} left`
              : " · idle"}
          </span>
          <ProcessingViewToggle value={view} onChange={setView} />
        </div>
      </div>

      <div className="flex items-center gap-3">
        <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
          <div className="h-full bg-primary transition-[width] duration-300" style={{ width: `${t.percent_done}%` }} />
        </div>
        <span className="text-[12px] text-muted-foreground tabular-nums">{Math.round(t.percent_done)}%</span>
      </div>

      {data.sources.length === 0 ? (
        <div className="text-muted-foreground">No sources yet.</div>
      ) : (
        <>
          <div className="space-y-7">
            {groups.map((g, i) => (
              <SourceSection key={`${g.source.id}-${i}`} source={g.source} videos={g.videos} view={view} />
            ))}
          </div>
          {flat.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span className="text-[12px] text-muted-foreground tabular-nums">
                Showing {start}–{end} of {flat.length} videos
              </span>
              <Pagination page={page} pages={pages} onPageChange={setPage} />
            </div>
          )}
        </>
      )}
    </div>
  );
}
