import { useState } from "react";
import { Link } from "react-router-dom";
import { useHoverPreview } from "../hooks/useHoverPreview";
import type { VideoCard as Card } from "../lib/api/models";
import { artifactUrl, formatBytes, formatDuration } from "../lib/format";
import { FaceDots } from "./FaceDots";
import { StatusChip } from "./StatusChip";

export function VideoCard({ card }: { card: Card }) {
  const thumb = artifactUrl("thumbnails", card.thumb_sha);
  const dur = formatDuration(card.duration);
  const size = formatBytes(card.size);
  const { active, handlers } = useHoverPreview();
  const [loaded, setLoaded] = useState(false);
  const onMouseLeave = () => {
    setLoaded(false);
    handlers.onMouseLeave();
  };
  return (
    <Link
      to={`/library/${card.id}`}
      className="group block"
      onMouseEnter={handlers.onMouseEnter}
      onMouseLeave={onMouseLeave}
    >
      <div className="relative aspect-video overflow-hidden rounded-[10px] border border-border bg-tile transition group-hover:-translate-y-1 group-hover:border-hair2">
        {thumb ? (
          <img
            src={thumb}
            alt={card.filename}
            loading="lazy"
            className="h-full w-full object-cover"
          />
        ) : (
          <div className="grid h-full w-full place-items-center text-[13px] text-muted-foreground">
            no preview
          </div>
        )}
        {/* Overlay only while hovering. No onError needed: it stays opacity-0
            until onLoad, so a 404/"not ready" preview just leaves the thumbnail
            showing. */}
        {active && (
          <img
            data-testid="hover-preview"
            src={`/api/videos/${card.id}/preview`}
            alt=""
            aria-hidden="true"
            decoding="async"
            onLoad={() => setLoaded(true)}
            className={`absolute inset-0 h-full w-full object-cover transition-opacity duration-300 ${loaded ? "opacity-100" : "opacity-0"}`}
          />
        )}
        <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-transparent to-background/40" />
        {card.people?.length ? (
          <div className="absolute bottom-2 left-2">
            <FaceDots people={card.people} />
          </div>
        ) : null}
        {dur && (
          <span className="text-meta absolute bottom-2 right-2 rounded-md bg-background/70 px-1.5 py-0.5 text-foreground">
            {dur}
          </span>
        )}
        {card.status !== "ready" && (
          <span className="absolute left-2 top-2">
            <StatusChip status={card.status} />
          </span>
        )}
      </div>
      <div className="mt-2.5">
        <div className="truncate text-base font-medium">{card.filename}</div>
        {size && <div className="text-meta mt-0.5">{size}</div>}
      </div>
    </Link>
  );
}
