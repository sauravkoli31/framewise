import { Link } from "react-router-dom";
import type { VideoCard as Card } from "../lib/api/models";
import { artifactUrl, formatBytes, formatDuration } from "../lib/format";
import { FaceDots } from "./FaceDots";
import { StatusChip } from "./StatusChip";

export function VideoCard({ card }: { card: Card }) {
  const thumb = artifactUrl("thumbnails", card.thumb_sha);
  const dur = formatDuration(card.duration);
  const size = formatBytes(card.size);
  return (
    <Link to={`/library/${card.id}`} className="group block">
      <div className="relative aspect-[3/4] overflow-hidden rounded-[10px] border border-border bg-tile transition group-hover:-translate-y-1 group-hover:border-hair2">
        {thumb
          ? <img src={thumb} alt={card.filename} loading="lazy" className="h-full w-full object-cover" />
          : <div className="grid h-full w-full place-items-center text-[13px] text-muted-foreground">no preview</div>}
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-transparent to-background/40" />
        {card.people?.length ? (
          <div className="absolute bottom-2 left-2"><FaceDots people={card.people} /></div>
        ) : null}
        {dur && (
          <span className="text-meta absolute bottom-2 right-2 rounded-md bg-background/70 px-1.5 py-0.5 text-foreground">
            {dur}
          </span>
        )}
        {card.status !== "ready" && (
          <span className="absolute left-2 top-2"><StatusChip status={card.status} /></span>
        )}
      </div>
      <div className="mt-2.5">
        <div className="truncate text-base font-medium">{card.filename}</div>
        {size && <div className="text-meta mt-0.5">{size}</div>}
      </div>
    </Link>
  );
}
