import { Badge } from "@/components/ui/badge";
import { artifactUrl } from "../lib/format";

export interface HeroCardProps {
  heroSha: string | null;
  fallbackSha: string | null;
  faces: number;
  videos: number;
  onExpand: () => void;
  disabled?: boolean;
}

/** The Review landing portrait — click (or Enter, handled by the page) expands
 *  into the full review screen. */
export function HeroCard({
  heroSha,
  fallbackSha,
  faces,
  videos,
  onExpand,
  disabled,
}: HeroCardProps) {
  const src =
    artifactUrl("hero_crops", heroSha) ?? artifactUrl("crops", fallbackSha);
  return (
    <button
      type="button"
      data-testid="hero-card"
      onClick={onExpand}
      disabled={disabled}
      aria-label="Review and name this group"
      className="relative mx-auto block w-full max-w-sm overflow-hidden rounded-xl border bg-card shadow-lg transition hover:-translate-y-1 hover:shadow-xl focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
    >
      {src ? (
        <img
          src={src}
          alt="Best face of this group"
          className="aspect-[3/4] w-full object-cover"
        />
      ) : (
        <div className="aspect-[3/4] w-full bg-muted" />
      )}
      <Badge
        variant="secondary"
        className="absolute bottom-3 left-1/2 -translate-x-1/2"
      >
        {faces} face{faces === 1 ? "" : "s"} · {videos} video
        {videos === 1 ? "" : "s"}
      </Badge>
    </button>
  );
}
