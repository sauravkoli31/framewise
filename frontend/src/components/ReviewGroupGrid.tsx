import { Check } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { ClusterReviewItem } from "../lib/api/models";
import { artifactUrl } from "../lib/format";

const HINT_LABEL: Record<"strong" | "likely" | "possible", string> = {
  strong: "Likely",
  likely: "Likely",
  possible: "Maybe",
};

export interface ReviewGroupGridProps {
  items: ClusterReviewItem[];
  onOpen: (clusterId: number) => void;
  disabled?: boolean;
  /** When set, each tile shows a selection checkbox (bulk-name flow). */
  selectable?: boolean;
  selectedIds?: Set<number>;
  onToggleSelect?: (clusterId: number) => void;
}

/**
 * The Review landing: a scannable grid of every untagged group's hero
 * thumbnail. Clicking a tile opens the full review flow for that group.
 * When `selectable`, a corner checkbox lets the user pick multiple groups to
 * bulk-name (the Library person-filter flow) — the tile body still opens.
 *
 * Heroes use the row's own `hero_sha` when present, else the first
 * `sample_crops` — NEVER a per-tile lazy fetch (that would be N requests).
 */
export function ReviewGroupGrid({
  items,
  onOpen,
  disabled,
  selectable,
  selectedIds,
  onToggleSelect,
}: ReviewGroupGridProps) {
  return (
    <div
      data-testid="review-grid"
      className="grid gap-3 [grid-template-columns:repeat(auto-fill,minmax(140px,1fr))]"
    >
      {items.map((it) => (
        <ReviewGroupTile
          key={it.cluster_id}
          item={it}
          onOpen={onOpen}
          disabled={disabled}
          selectable={selectable}
          selected={selectedIds?.has(it.cluster_id) ?? false}
          onToggleSelect={onToggleSelect}
        />
      ))}
    </div>
  );
}

interface ReviewGroupTileProps {
  item: ClusterReviewItem;
  onOpen: (clusterId: number) => void;
  disabled?: boolean;
  selectable?: boolean;
  selected?: boolean;
  onToggleSelect?: (clusterId: number) => void;
}

function ReviewGroupTile({
  item,
  onOpen,
  disabled,
  selectable,
  selected,
  onToggleSelect,
}: ReviewGroupTileProps) {
  const src =
    artifactUrl("hero_crops", item.hero_sha) ??
    artifactUrl("crops", item.sample_crops[0] ?? null);
  return (
    <div className="relative">
      {selectable && (
        <button
          type="button"
          data-testid="review-tile-select"
          aria-pressed={selected}
          aria-label={selected ? "Deselect group" : "Select group"}
          disabled={disabled}
          onClick={() => onToggleSelect?.(item.cluster_id)}
          className={cn(
            "absolute right-1.5 top-1.5 z-10 flex size-6 items-center justify-center rounded-md border shadow-sm transition",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50",
            selected
              ? "border-primary bg-primary text-primary-foreground"
              : "border-border bg-background/90 hover:bg-background",
          )}
        >
          {selected && <Check className="size-4" />}
        </button>
      )}
      <button
        type="button"
        data-testid="review-tile"
        onClick={() => onOpen(item.cluster_id)}
        disabled={disabled}
        aria-label={`Review group of ${item.size} face${item.size === 1 ? "" : "s"} across ${item.videos} video${item.videos === 1 ? "" : "s"}`}
        className={cn(
          "group relative block w-full overflow-hidden rounded-lg border bg-card shadow-sm transition hover:-translate-y-1 hover:shadow-lg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 disabled:pointer-events-none",
          selected && "ring-2 ring-primary",
        )}
      >
        {src ? (
          <img src={src} alt="" className="aspect-[3/4] w-full object-cover" />
        ) : (
          <div className="aspect-[3/4] w-full bg-muted" />
        )}
        {item.suggestions && item.suggestions.length > 0 && (
          <Badge
            variant="secondary"
            data-testid="suggestion-hint"
            className="pointer-events-none absolute left-1 top-1 text-[13px]"
          >
            {HINT_LABEL[item.suggestions[0].confidence]}{" "}
            {item.suggestions[0].name}
          </Badge>
        )}
        <div className="pointer-events-none absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/70 to-transparent p-2 pt-6">
          <Badge variant="secondary" className="text-[13px]">
            {item.size} face{item.size === 1 ? "" : "s"} · {item.videos} video
            {item.videos === 1 ? "" : "s"}
          </Badge>
        </div>
      </button>
    </div>
  );
}
