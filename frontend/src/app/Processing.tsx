import { useCallback } from "react";
import { useSearchParams } from "react-router-dom";
import { Pagination } from "../components/Pagination";
import { ProcessingViewToggle } from "../components/ProcessingViewToggle";
import { SourceSection } from "../components/SourceSection";
import { useProgressStream } from "../hooks/queries/progress";
import { useProcessingView } from "../hooks/useProcessingView";
import type { ProgressSource, ProgressVideo } from "../lib/api/models";
import { pageCount, pageSlice } from "../lib/pagination";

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

  if (isLoading || !data)
    return <div className="py-6 text-muted-foreground">Loading…</div>;

  const t = data.totals;
  const active = data.sources.some((s) => s.videos.some((v) => v.current_step));

  // Two phases: per-video detection (climbs steadily) then a single global
  // clustering pass (flips everything to READY at once). Detection is complete
  // at `detected`; `done` is the count the cluster pass has finalized.
  const detectTotal = t.detect_total;
  const detecting = detectTotal > 0 && t.detected < detectTotal;
  const clusterPending = t.detected - t.done; // videos sitting in CLUSTERING
  const clustering = !detecting && clusterPending > 0;
  const phase: "idle" | "detect" | "cluster" | "done" =
    detectTotal === 0
      ? "idle"
      : detecting
        ? "detect"
        : clustering
          ? "cluster"
          : "done";
  const detectPct =
    detectTotal > 0
      ? Math.round((100 * t.detected) / detectTotal)
      : phase === "done"
        ? 100
        : 0;
  const clusterPct =
    phase === "done" || clustering
      ? 100
      : detectTotal > 0
        ? Math.round((100 * t.done) / detectTotal)
        : 0;
  const etaText =
    t.eta_seconds < 60
      ? `${Math.max(0, Math.round(t.eta_seconds))}s`
      : `${Math.round(t.eta_seconds / 60)}m`;
  const phaseText =
    phase === "detect"
      ? `Detecting ${t.detected}/${detectTotal}`
      : phase === "cluster"
        ? `Clustering ${clusterPending} video${clusterPending === 1 ? "" : "s"}…`
        : phase === "done"
          ? `Done · ${t.done}/${detectTotal}`
          : "No videos";

  // Flatten: source order preserved, videos in snapshot order.
  const flat: { video: ProgressVideo; source: ProgressSource }[] = [];
  for (const s of data.sources)
    for (const v of s.videos) flat.push({ video: v, source: s });

  const pages = pageCount(flat.length, PAGE_SIZE);
  const page = Math.min(
    Math.max(1, Math.floor(Number(params.get("page")) || 1)),
    pages,
  );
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
          <h1 className="font-display text-2xl font-semibold tracking-tight">
            Processing
          </h1>
        </div>
        <div className="flex items-center gap-4">
          <span className="text-meta">
            {phaseText}
            {t.invalid > 0 ? ` · ${t.invalid} invalid` : ""}
            {!data.rates.calibrated && active ? " · estimating…" : ""}
            {active ? ` · ~${etaText} left` : phase === "done" ? "" : " · idle"}
          </span>
          <ProcessingViewToggle value={view} onChange={setView} />
        </div>
      </div>

      <div className="space-y-2">
        <div className="flex items-center gap-3">
          <span className="text-eyebrow w-14 shrink-0">Detect</span>
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
            <div
              className="h-full bg-primary transition-[width] duration-300"
              style={{ width: `${detectPct}%` }}
            />
          </div>
          <span className="w-20 text-right text-[12px] text-muted-foreground tabular-nums">
            {t.detected}/{detectTotal}
          </span>
        </div>
        <div className="flex items-center gap-3">
          <span className="text-eyebrow w-14 shrink-0">Cluster</span>
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-muted">
            <div
              className={`h-full bg-primary transition-[width] duration-300${clustering ? " animate-pulse" : ""}`}
              style={{ width: `${clusterPct}%` }}
            />
          </div>
          <span className="w-20 text-right text-[12px] text-muted-foreground tabular-nums">
            {phase === "done"
              ? "done"
              : clustering
                ? t.clustering_active
                  ? "clustering…"
                  : "queued"
                : "—"}
          </span>
        </div>
      </div>

      {data.sources.length === 0 ? (
        <div className="text-muted-foreground">No sources yet.</div>
      ) : (
        <>
          <div className="space-y-7">
            {groups.map((g) => (
              <SourceSection
                key={g.source.id}
                source={g.source}
                videos={g.videos}
                view={view}
              />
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
