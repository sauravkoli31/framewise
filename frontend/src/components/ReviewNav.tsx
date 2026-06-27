import { useState } from "react";
import { Button } from "@/components/ui/button";

/** Minimal shape ReviewNav needs to label a skipped cluster in the jump menu. */
export interface SkippedItem {
  cluster_id: number;
  /** Position (1-based) shown in the menu, e.g. "Group 3 · 2 videos". */
  position: number;
  /** Distinct videos this group is seen in (the surfaced metric). */
  videos: number;
}

/**
 * Review navigation (spec §F2): ← prev / → next over the loaded queue, plus a
 * "Skipped ({k}) ▾" menu that lists skipped clusters to jump back to.
 *
 * Skip itself is client-side and lives in the Review screen (a pointer + a
 * skip Set over the infinitely-loaded queue); this component only renders the
 * controls and reports intent. Arrow-key shortcuts are wired at the screen
 * level so they work without focusing these buttons.
 */
export interface ReviewNavProps {
  /** 1-based position of the current cluster within the loaded queue. */
  position: number;
  /** Total unreviewed clusters (ReviewQueueResponse.total). */
  total: number;
  canPrev: boolean;
  canNext: boolean;
  onPrev: () => void;
  onNext: () => void;
  skipped: SkippedItem[];
  onJump: (clusterId: number) => void;
  disabled?: boolean;
}

export function ReviewNav({
  position,
  total,
  canPrev,
  canNext,
  onPrev,
  onNext,
  skipped,
  onJump,
  disabled = false,
}: ReviewNavProps) {
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <div data-testid="review-nav" className="flex items-center gap-2">
      <Button
        variant="outline"
        size="sm"
        type="button"
        disabled={disabled || !canPrev}
        onClick={onPrev}
        aria-label="Previous group"
      >
        ←
      </Button>
      <span className="text-meta min-w-[7rem] text-center">
        Group {position} of {total}
      </span>
      <Button
        variant="outline"
        size="sm"
        type="button"
        disabled={disabled || !canNext}
        onClick={onNext}
        aria-label="Next group"
      >
        →
      </Button>

      {skipped.length > 0 && (
        <div className="relative">
          <Button
            variant="outline"
            size="sm"
            type="button"
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((o) => !o)}
          >
            Skipped ({skipped.length}) ▾
          </Button>
          {menuOpen && (
            <div
              role="menu"
              className="absolute right-0 mt-1 z-20 min-w-[12rem] max-h-72 overflow-auto
                         bg-popover text-popover-foreground border rounded-md shadow-md"
            >
              {skipped.map((s) => (
                <div key={s.cluster_id} role="none">
                  <button
                    type="button"
                    role="menuitem"
                    className="w-full text-left px-3 py-1.5 text-sm hover:bg-accent hover:text-accent-foreground"
                    onClick={() => {
                      setMenuOpen(false);
                      onJump(s.cluster_id);
                    }}
                  >
                    Group {s.position} · {s.videos} video
                    {s.videos === 1 ? "" : "s"}
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
