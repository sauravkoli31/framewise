import { Check } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { artifactUrl } from "../lib/format";

export interface CandidateTileProps {
  /** SHA of the image to display. */
  imgSha: string;
  /**
   * Artifact kind the sha belongs to. Cluster heroes live under "hero_crops";
   * aligned sample crops under "crops". Defaults to "crops".
   */
  kind?: "crops" | "hero_crops";
  /** Face / sample count shown in the badge. */
  count: number;
  /** Noun for the count badge: "face" -> "7 faces", "video" -> "7 videos".
   *  Defaults to "face" so existing callers are unchanged. */
  countNoun?: string;
  /** Whether this tile is currently selected. */
  selected: boolean;
  /** Called when the tile button is clicked. */
  onToggle: () => void;
  /** Optional label overlaid on the tile (e.g. tier name). */
  label?: string;
  /** Optional aria-label for the button. */
  "aria-label"?: string;
  /** Optional data-testid for the button (for test selectors). */
  "data-testid"?: string;
  /** Optional disabled state. */
  disabled?: boolean;
}

/**
 * Shared presentational tile: crop image + count badge + selectable corner
 * check. No business logic — the caller owns selection state and the onToggle
 * handler.
 *
 * Used by ReviewGroupGrid (where it shares image+count+select-check) and by
 * the ReviewMatchesModal candidate list.
 */
export function CandidateTile({
  imgSha,
  kind = "crops",
  count,
  countNoun = "face",
  selected,
  onToggle,
  label,
  "aria-label": ariaLabel,
  "data-testid": testId,
  disabled,
}: CandidateTileProps) {
  const src = artifactUrl(kind, imgSha);
  return (
    <button
      type="button"
      aria-pressed={selected}
      aria-label={
        ariaLabel ?? (selected ? "Deselect candidate" : "Select candidate")
      }
      data-testid={testId}
      disabled={disabled}
      onClick={onToggle}
      className={cn(
        "group relative block w-full overflow-hidden rounded-lg border bg-card shadow-sm transition hover:-translate-y-1 hover:shadow-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
        selected && "ring-2 ring-primary",
      )}
    >
      {src ? (
        <img
          src={src}
          alt={`Candidate face — ${count} ${countNoun}${count === 1 ? "" : "s"}`}
          loading="lazy"
          className="aspect-[3/4] w-full object-cover"
        />
      ) : (
        <div className="aspect-[3/4] w-full bg-muted" />
      )}

      {/* Corner check */}
      <span
        className={cn(
          "absolute right-1.5 top-1.5 z-10 flex size-6 items-center justify-center rounded-md border shadow-sm",
          selected
            ? "border-primary bg-primary text-primary-foreground"
            : "border-border bg-background/90",
        )}
      >
        {selected && <Check className="size-4" />}
      </span>

      {/* Optional label */}
      {label && (
        <span className="pointer-events-none absolute left-1 top-1 z-10 rounded bg-black/60 px-1 py-0.5 text-[11px] text-white">
          {label}
        </span>
      )}

      {/* Count badge */}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/70 to-transparent p-2 pt-6">
        <Badge variant="secondary" className="text-[13px]">
          {count} {countNoun}
          {count === 1 ? "" : "s"}
        </Badge>
      </div>
    </button>
  );
}
