import { Link } from "react-router-dom";
import { useContinueWatching } from "../hooks/queries/library";
import { artifactUrl } from "../lib/format";
import { FaceDots } from "./FaceDots";

export function ContinueCard() {
  const { data } = useContinueWatching();
  const item = data?.item;
  if (!item) return null;
  const thumb = artifactUrl("thumbnails", item.thumb_sha);
  const pct = item.duration
    ? Math.min(100, Math.round((item.position_s / item.duration) * 100))
    : 0;
  return (
    <Link
      to={`/library/${item.id}`}
      data-testid="continue-card"
      className="group relative block aspect-[16/10] overflow-hidden rounded-2xl border border-border bg-tile"
    >
      {thumb && (
        <img
          src={thumb}
          alt={item.filename}
          className="absolute inset-0 h-full w-full object-cover"
        />
      )}
      <div className="absolute inset-0 bg-gradient-to-b from-transparent to-background/80" />
      <span className="absolute right-4 top-4 grid h-11 w-11 place-items-center rounded-full bg-primary text-primary-foreground">
        ▶
      </span>
      <div className="absolute inset-x-5 bottom-5">
        <div className="text-eyebrow text-primary">Continue watching</div>
        <div className="font-display text-xl font-bold tracking-tight">
          {item.filename}
        </div>
        <div className="mt-2">
          <FaceDots people={item.people} />
        </div>
      </div>
      <div className="absolute inset-x-0 bottom-0 h-1 bg-foreground/15">
        <div className="h-full bg-primary" style={{ width: `${pct}%` }} />
      </div>
    </Link>
  );
}
