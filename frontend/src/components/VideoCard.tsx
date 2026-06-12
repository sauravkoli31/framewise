import { Link } from "react-router-dom";
import type { VideoCard as Card } from "../lib/api/models";
import { artifactUrl, formatDuration } from "../lib/format";
import { StatusChip } from "./StatusChip";

export function VideoCard({ card }: { card: Card }) {
  const thumb = artifactUrl("thumbnails", card.thumb_sha);
  const dur = formatDuration(card.duration);
  return (
    <Link to={`/library/${card.id}`}
          className="block bg-card border border-border rounded-lg overflow-hidden hover:ring-1 hover:ring-ring transition">
      <div className="relative aspect-video bg-black/40">
        {thumb
          ? <img src={thumb} alt={card.filename} loading="lazy"
                 className="w-full h-full object-cover" />
          : <div className="w-full h-full grid place-items-center text-white/30 text-xs">no preview</div>}
        {dur && (
          <span className="absolute bottom-1 right-1 text-[11px] bg-black/70 px-1 rounded">{dur}</span>
        )}
      </div>
      <div className="p-2 flex items-center justify-between gap-2">
        <span className="truncate text-sm">{card.filename}</span>
        <StatusChip status={card.status} />
      </div>
    </Link>
  );
}
