import { Button } from "@/components/ui/button";

/**
 * Bulk-selection tools for the Review face grid (spec §F2).
 *
 * Select all · Deselect all · Invert, plus a live
 * "{selected} of {total} selected" count. The keyboard shortcut `A`
 * (select all) is wired at the Review screen level so it stays active
 * regardless of focus; this component owns the click affordances + count.
 */
export interface ReviewToolbarProps {
  selectedCount: number;
  total: number;
  onSelectAll: () => void;
  onDeselectAll: () => void;
  onInvert: () => void;
  disabled?: boolean;
}

export function ReviewToolbar({
  selectedCount,
  total,
  onSelectAll,
  onDeselectAll,
  onInvert,
  disabled = false,
}: ReviewToolbarProps) {
  return (
    <div
      data-testid="review-toolbar"
      className="flex flex-wrap items-center gap-2"
    >
      <Button
        variant="outline"
        size="sm"
        type="button"
        disabled={disabled}
        onClick={onSelectAll}
      >
        Select all
      </Button>
      <Button
        variant="outline"
        size="sm"
        type="button"
        disabled={disabled}
        onClick={onDeselectAll}
      >
        Deselect all
      </Button>
      <Button
        variant="outline"
        size="sm"
        type="button"
        disabled={disabled}
        onClick={onInvert}
      >
        Invert
      </Button>
      <span
        data-testid="selection-count"
        className="text-meta ml-auto"
        aria-live="polite"
      >
        {selectedCount} of {total} selected
      </span>
    </div>
  );
}
