import { Check } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { ClusterReviewItem } from "../lib/api/models";
import { CandidateTile } from "./CandidateTile";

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
  // Prefer the hero sha (full-face hero) over the first sample crop.
  const imgSha = item.hero_sha ?? item.sample_crops[0] ?? "";
  // The count badge shows both face count and video count for the review grid.
  const countLabel = `${item.size} face${item.size === 1 ? "" : "s"} · ${item.videos} video${item.videos === 1 ? "" : "s"}`;

  return (
    <div className="relative">
      {/* Suggestion badge — review-grid-only, not part of CandidateTile */}
      {item.suggestions && item.suggestions.length > 0 && (
        <Badge
          variant="secondary"
          data-testid="suggestion-hint"
          className="pointer-events-none absolute left-1 top-1 z-20 text-[13px]"
        >
          {HINT_LABEL[item.suggestions[0].confidence]}{" "}
          {item.suggestions[0].name}
        </Badge>
      )}

      {/* Separate selection button overlay (bulk-name flow) */}
      {selectable && (
        <button
          type="button"
          data-testid="review-tile-select"
          aria-pressed={selected}
          aria-label={selected ? "Deselect group" : "Select group"}
          disabled={disabled}
          onClick={() => onToggleSelect?.(item.cluster_id)}
          className={cn(
            "absolute right-1.5 top-1.5 z-20 flex size-6 items-center justify-center rounded-md border shadow-sm transition",
            "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50",
            selected
              ? "border-primary bg-primary text-primary-foreground"
              : "border-border bg-background/90 hover:bg-background",
          )}
        >
          {selected && <Check className="size-4" />}
        </button>
      )}

      {/*
       * CandidateTile provides the shared image + count + corner-check shell.
       * In the review grid, clicking the tile opens the review flow (not a
       * select-toggle), so onToggle = onOpen. The selectable check above is a
       * separate overlay for bulk-name — CandidateTile's own corner check is
       * hidden via selected=false when not in selectable mode.
       *
       * data-testid="review-tile" is forwarded so existing tests keep working.
       */}
      <CandidateTile
        imgSha={imgSha}
        kind={item.hero_sha ? "hero_crops" : "crops"}
        count={item.size}
        selected={false}
        onToggle={() => onOpen(item.cluster_id)}
        label={countLabel}
        aria-label={`Review group of ${item.size} face${item.size === 1 ? "" : "s"} across ${item.videos} video${item.videos === 1 ? "" : "s"}`}
        data-testid="review-tile"
        disabled={disabled}
      />
    </div>
  );
}
