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
  selectedCount, total, onSelectAll, onDeselectAll, onInvert, disabled = false,
}: ReviewToolbarProps) {
  const btn =
    "px-2.5 py-1 text-xs rounded border border-white/15 bg-surface " +
    "hover:ring-1 hover:ring-accent disabled:opacity-40";
  return (
    <div data-testid="review-toolbar" className="flex flex-wrap items-center gap-2">
      <button type="button" className={btn} disabled={disabled} onClick={onSelectAll}>
        Select all
      </button>
      <button type="button" className={btn} disabled={disabled} onClick={onDeselectAll}>
        Deselect all
      </button>
      <button type="button" className={btn} disabled={disabled} onClick={onInvert}>
        Invert
      </button>
      <span data-testid="selection-count" className="text-xs opacity-70 ml-auto" aria-live="polite">
        {selectedCount} of {total} selected
      </span>
    </div>
  );
}
