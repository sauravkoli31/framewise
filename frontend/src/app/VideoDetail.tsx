import { Link, useParams } from "react-router-dom";
import { Player } from "../components/Player";
import { VideoCard } from "../components/VideoCard";
import { artifactUrl, formatContainer, formatDuration } from "../lib/format";
import { useVideoDetail, useVideosByIds } from "../hooks/queries/videos";

function RelatedStrip({ title, ids }: { title: string; ids: number[] }) {
  const { data } = useVideosByIds(ids);
  if (!ids.length || !data?.items.length) return null;
  return (
    <section>
      <h3 className="text-eyebrow mb-3">{title}</h3>
      <div className="flex gap-3 overflow-x-auto pb-2">
        {data.items.map((c) => <div key={c.id} className="w-44 shrink-0"><VideoCard card={c} /></div>)}
      </div>
    </section>
  );
}

export function VideoDetail() {
  const { id } = useParams();
  const videoId = Number(id);
  const validId = Number.isFinite(videoId);
  // enabled guard: don't fire a request for a non-numeric route param
  const { data: v, isLoading, isError } = useVideoDetail(videoId, { enabled: validId });

  if (validId && isLoading) return <div className="opacity-60">Loading…</div>;
  if (!validId || isError || !v) {
    return (
      <div data-testid="detail-error" className="text-center py-16 opacity-70">
        <p>That video isn&apos;t available.</p>
        <Link to="/library" className="text-primary">Back to Library</Link>
      </div>
    );
  }
  return (
    <div className="space-y-6">
      <Player videoId={v.id} resumeAt={v.watch_position_s} />

      {/* Title + metadata */}
      <div className="bg-card border border-border rounded-[10px] px-5 py-4">
        <h1 className="font-display text-xl font-bold tracking-tight">{v.filename}</h1>
        <p className="text-meta mt-1">
          {[v.video_codec, formatContainer(v.filename, v.container),
            v.width && v.height ? `${v.width}×${v.height}` : null,
            formatDuration(v.duration)].filter(Boolean).join(" · ")}
        </p>
      </div>

      {/* People in this video */}
      {v.people.length > 0 && (
        <section>
          <h2 className="text-eyebrow mb-3">People</h2>
          <div className="flex flex-wrap gap-4">
            {v.people.map((p) => {
              const crop = artifactUrl("crops", p.cover_crop_sha);
              return (
                <Link key={p.id} to={`/library?people=${p.id}`}
                  className="flex flex-col items-center w-20 shrink-0 group">
                  <div className="w-16 h-16 rounded-full overflow-hidden bg-card ring-1 ring-border group-hover:ring-primary transition-shadow">
                    {crop
                      ? <img src={crop} alt={p.name} className="w-full h-full object-cover" />
                      : <div className="w-full h-full grid place-items-center text-white/30 text-[13px]">
                          {p.name.slice(0, 1)}
                        </div>}
                  </div>
                  <span className="mt-1 text-[13px] truncate max-w-full group-hover:text-primary">{p.name}</span>
                </Link>
              );
            })}
          </div>
        </section>
      )}

      <RelatedStrip title="From the same folder" ids={v.same_folder} />
      <RelatedStrip title="Shares people" ids={v.similar} />
    </div>
  );
}
