import { Check } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { ClusterReviewItem } from "../lib/api/models";
import { CandidateTile } from "./CandidateTile";
import { SuggestionEvidence } from "./review/SuggestionEvidence";
import { VirtualGrid } from "./VirtualGrid";

export interface ReviewGroupGridProps {
  items: ClusterReviewItem[];
  onOpen: (clusterId: number) => void;
  disabled?: boolean;
  /** When set, each tile shows a selection checkbox (bulk-name flow). */
  selectable?: boolean;
  selectedIds?: Set<number>;
  onToggleSelect?: (clusterId: number) => void;
  hasMore?: boolean;
  loadingMore?: boolean;
  loadError?: boolean;
  onLoadMore?: () => void;
}

/**
 * The Review landing: a scannable grid of every untagged group's hero
 * thumbnail. Clicking a tile opens the full review flow for that group.
 * When `selectable`, a corner checkbox lets the user pick multiple groups to
 * bulk-name (the Library person-filter flow) — the tile body still opens.
 *
 * Heroes use the row's own `hero_sha` when present, else the first
 * `sample_crops` — NEVER a per-tile lazy fetch (that would be N requests).
 *
 * Layout is delegated to VirtualGrid (windowed rows via page scroll, mirroring
 * FaceGrid/People) so a large backlog (thousands of unreviewed groups) only
 * mounts the tiles currently in the viewport instead of every cluster at
 * once. `minColWidth`/`gap` reproduce the previous CSS grid's
 * `auto-fill, minmax(140px, 1fr)` column sizing; `aspect` mirrors
 * CandidateTile's `aspect-[3/4]` image (the tile's overlays are absolutely
 * positioned, so the tile's total height is just the image height).
 */
export function ReviewGroupGrid({
  items,
  onOpen,
  disabled,
  selectable,
  selectedIds,
  onToggleSelect,
  hasMore,
  loadingMore,
  loadError,
  onLoadMore,
}: ReviewGroupGridProps) {
  return (
    <div data-testid="review-grid">
      <VirtualGrid
        items={items}
        columns={4}
        minColWidth={140}
        aspect={3 / 4}
        gap={12}
        window
        onEndReached={hasMore && !loadingMore ? onLoadMore : undefined}
        renderItem={(it) => (
          <ReviewGroupTile
            key={it.cluster_id}
            item={it}
            onOpen={onOpen}
            disabled={disabled}
            selectable={selectable}
            selected={selectedIds?.has(it.cluster_id) ?? false}
            onToggleSelect={onToggleSelect}
          />
        )}
      />
      {loadingMore && <p role="status">Loading more groups…</p>}
      {loadError && (
        <div role="alert">
          <span>Couldn’t load more groups.</span>{" "}
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onLoadMore}
          >
            Retry
          </Button>
        </div>
      )}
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
  // The tile's headline metric is the number of distinct videos this group is
  // seen in — faces are the selection mechanism, not the metric users care about.

  return (
    <div className="relative">
      {/* Suggestion badge — review-grid-only, not part of CandidateTile */}
      {item.suggestions && item.suggestions.length > 0 && (
        <div
          data-testid="suggestion-hint"
          className="pointer-events-none absolute left-1 top-1 z-20 flex max-w-[calc(100%_-_2.5rem)] flex-col items-start gap-1"
        >
          <Badge
            variant="secondary"
            className="max-w-full truncate text-[12px]"
          >
            {item.suggestions[0].name}
          </Badge>
          <SuggestionEvidence suggestion={item.suggestions[0]} compact />
        </div>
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
        count={item.videos}
        countNoun="video"
        selected={false}
        onToggle={() => onOpen(item.cluster_id)}
        aria-label={`Review group seen in ${item.videos} video${item.videos === 1 ? "" : "s"}`}
        data-testid="review-tile"
        disabled={disabled}
      />
    </div>
  );
}
