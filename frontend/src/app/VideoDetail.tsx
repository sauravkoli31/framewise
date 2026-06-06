import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import { Player } from "../components/Player";
import { VideoCard } from "../components/VideoCard";
import { fetchVideo, fetchVideos, qk } from "../lib/api/client";
import { artifactUrl, formatDuration } from "../lib/format";

function RelatedStrip({ title, ids }: { title: string; ids: number[] }) {
  const { data } = useQuery({
    queryKey: qk.videosByIds(ids), queryFn: () => fetchVideos({ ids }), enabled: ids.length > 0,
  });
  if (!ids.length || !data?.items.length) return null;
  return (
    <section>
      <h3 className="text-sm font-semibold mb-2 opacity-80">{title}</h3>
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
  const { data: v, isLoading, isError } = useQuery({
    queryKey: qk.video(videoId), queryFn: () => fetchVideo(videoId), retry: false,
    enabled: validId,   // don't fire a request for a non-numeric route param
  });

  if (validId && isLoading) return <div className="opacity-60">Loading…</div>;
  if (!validId || isError || !v) {
    return (
      <div data-testid="detail-error" className="text-center py-16 opacity-70">
        <p>That video isn&apos;t available.</p>
        <Link to="/library" className="text-accent">Back to Library</Link>
      </div>
    );
  }
  return (
    <div className="space-y-6 max-w-5xl">
      <Player videoId={v.id} resumeAt={v.watch_position_s} />
      <div>
        <h1 className="text-xl font-bold">{v.filename}</h1>
        <p className="text-sm opacity-60">
          {[v.video_codec, v.container, v.width && v.height ? `${v.width}×${v.height}` : null,
            formatDuration(v.duration)].filter(Boolean).join(" · ")}
        </p>
      </div>
      {v.people.length > 0 && (
        <div className="flex flex-wrap gap-3">
          {v.people.map((p) => {
            const crop = artifactUrl("crops", p.cover_crop_sha);
            return (
              <Link key={p.id} to={`/library?people=${p.id}`}
                className="flex flex-col items-center w-20 shrink-0 group">
                <div className="w-16 h-16 rounded-full overflow-hidden bg-surface ring-1 ring-white/10 group-hover:ring-accent">
                  {crop
                    ? <img src={crop} alt={p.name} className="w-full h-full object-cover" />
                    : <div className="w-full h-full grid place-items-center text-white/30 text-xs">
                        {p.name.slice(0, 1)}
                      </div>}
                </div>
                <span className="mt-1 text-xs truncate max-w-full group-hover:text-accent">{p.name}</span>
              </Link>
            );
          })}
        </div>
      )}
      <RelatedStrip title="From the same folder" ids={v.same_folder} />
      <RelatedStrip title="Shares people" ids={v.similar} />
    </div>
  );
}
