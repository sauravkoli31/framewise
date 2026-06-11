import type { ClusterFace } from "../lib/api/models";
import { artifactUrl } from "../lib/format";

/**
 * Dense, keyboard-operable face grid for the deselect-non-matching model
 * (spec §F2). Faces default to SELECTED in the parent; clicking toggles.
 * Deselected faces are visibly dimmed with a small "↩ unsorted" hint to
 * signal they'll return to the unsorted pool on confirm.
 *
 * We render every face passed in (the parent pages through ALL faces via
 * the cluster-faces cursor) so the rendered set always matches the header
 * count — no silent 50-cap, and the denser tiles keep large clusters usable.
 */
export function FaceGrid({ faces, selected, onToggle, tileMin = 72 }: {
  faces: ClusterFace[]; selected: Set<number>; onToggle: (id: number) => void;
  /** Min tile width in px (driven by the image-size slider). */
  tileMin?: number;
}) {
  return (
    <div
      data-testid="face-grid"
      // Auto-fill as many tiles as the available width allows, so the grid fills
      // the full page on wide screens; the per-tile min width is user-adjustable.
      className="grid gap-1.5"
      style={{ gridTemplateColumns: `repeat(auto-fill,minmax(${tileMin}px,1fr))` }}
    >
      {faces.map((f) => {
        const on = selected.has(f.id);
        return (
          <button
            key={f.id}
            type="button"
            aria-pressed={on}
            aria-label={on ? `face ${f.id} (selected)` : `face ${f.id} (unsorted)`}
            onClick={() => onToggle(f.id)}
            className={`group relative aspect-square rounded overflow-hidden border-2 transition
              focus:outline-hidden focus-visible:ring-2 focus-visible:ring-accent ${
                on
                  ? "border-accent"
                  : "border-transparent opacity-40 hover:opacity-70 hover:border-white/30"
              }`}
          >
            <img
              src={artifactUrl("crops", f.crop_sha) ?? ""}
              alt={`face ${f.id}`}
              loading="lazy"
              className="w-full h-full object-cover"
            />
            {on ? (
              <span className="absolute top-0.5 right-0.5 text-[10px] bg-accent text-black px-1 rounded leading-none py-0.5">
                ✓
              </span>
            ) : (
              <span className="absolute inset-x-0 bottom-0 text-[9px] bg-black/70 text-white/90 text-center leading-tight py-0.5">
                ↩ unsorted
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
