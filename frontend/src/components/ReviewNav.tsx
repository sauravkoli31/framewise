import { useState } from "react";

/** Minimal shape ReviewNav needs to label a skipped cluster in the jump menu. */
export interface SkippedItem {
  cluster_id: number;
  /** Position (1-based) shown in the menu, e.g. "Group 3 · 5 faces". */
  position: number;
  size: number;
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
  position, total, canPrev, canNext, onPrev, onNext, skipped, onJump, disabled = false,
}: ReviewNavProps) {
  const [menuOpen, setMenuOpen] = useState(false);
  const navBtn =
    "px-2 py-1 text-sm rounded border border-white/15 bg-surface " +
    "hover:ring-1 hover:ring-accent disabled:opacity-40";

  return (
    <div data-testid="review-nav" className="flex items-center gap-2">
      <button
        type="button" className={navBtn} disabled={disabled || !canPrev}
        onClick={onPrev} aria-label="Previous group"
      >
        ←
      </button>
      <span className="text-sm opacity-70 min-w-[7rem] text-center">
        Group {position} of {total}
      </span>
      <button
        type="button" className={navBtn} disabled={disabled || !canNext}
        onClick={onNext} aria-label="Next group"
      >
        →
      </button>

      {skipped.length > 0 && (
        <div className="relative">
          <button
            type="button"
            className={navBtn}
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((o) => !o)}
          >
            Skipped ({skipped.length}) ▾
          </button>
          {menuOpen && (
            <ul
              role="menu"
              className="absolute right-0 mt-1 z-20 min-w-[12rem] max-h-72 overflow-auto
                         bg-surface border border-white/15 rounded shadow-lg"
            >
              {skipped.map((s) => (
                <li key={s.cluster_id} role="none">
                  <button
                    type="button"
                    role="menuitem"
                    className="w-full text-left px-3 py-1.5 text-sm hover:bg-white/5"
                    onClick={() => { setMenuOpen(false); onJump(s.cluster_id); }}
                  >
                    Group {s.position} · {s.size} faces
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
