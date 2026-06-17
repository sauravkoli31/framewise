import { Badge } from "@/components/ui/badge";
import { artifactUrl } from "../lib/format";

export interface FilmstripItem {
  cluster_id: number;
  hero_sha: string | null;
  sample: string | null;
}

export interface HeroFilmstripProps {
  items: FilmstripItem[];
  overflow: number;
  onJump: (clusterId: number) => void;
  disabled?: boolean;
}

export function HeroFilmstrip({
  items,
  overflow,
  onJump,
  disabled,
}: HeroFilmstripProps) {
  if (items.length === 0) return null;
  return (
    <div
      data-testid="hero-filmstrip"
      className="flex items-center justify-center gap-2"
    >
      <span className="text-eyebrow">Up next</span>
      {items.map((it) => {
        const src =
          artifactUrl("hero_crops", it.hero_sha) ??
          artifactUrl("crops", it.sample);
        return (
          <button
            key={it.cluster_id}
            type="button"
            disabled={disabled}
            aria-label={`Jump to group ${it.cluster_id}`}
            onClick={() => onJump(it.cluster_id)}
            className="w-12 overflow-hidden rounded-md border opacity-60 transition hover:opacity-100 focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none"
          >
            {src ? (
              <img
                src={src}
                alt=""
                className="aspect-[3/4] w-full object-cover"
              />
            ) : (
              <div className="aspect-[3/4] w-full bg-muted" />
            )}
          </button>
        );
      })}
      {overflow > 0 && <Badge variant="outline">+{overflow}</Badge>}
    </div>
  );
}
