import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";

/**
 * Generic dropdown trigger + popover used by the Library/Home top bar to host
 * Type / Size / Sort controls. Shows a small active/count badge next to the
 * label when `badge` is set. Closes on outside-click and Escape.
 */
export function FilterMenu({
  label,
  badge,
  testid,
  children,
  align = "right",
}: {
  label: string;
  /** Active indicator: a number renders a count pill; `true` renders a dot. */
  badge?: number | boolean;
  testid?: string;
  children: ReactNode | ((close: () => void) => ReactNode);
  align?: "left" | "right";
}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    function onDocClick(e: MouseEvent) {
      if (rootRef.current && !rootRef.current.contains(e.target as Node))
        setOpen(false);
    }
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const hasBadge = badge === true || (typeof badge === "number" && badge > 0);

  return (
    <div className="relative" ref={rootRef} data-testid={testid}>
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md border text-[14px]
                    transition ${hasBadge ? "border-ring text-ring" : "border-border bg-card hover:bg-accent hover:text-accent-foreground"}`}
      >
        {label}
        {hasBadge && (
          <span
            data-testid={testid ? `${testid}-badge` : undefined}
            className="min-w-[1.1rem] h-[1.1rem] px-1 grid place-items-center rounded-full
                       bg-primary text-primary-foreground text-[13px] font-semibold leading-none"
          >
            {typeof badge === "number" ? badge : ""}
          </span>
        )}
        <span className="opacity-50 text-[10px]">▾</span>
      </button>
      {open && (
        <div
          role="menu"
          className="absolute z-20 mt-1 min-w-[12rem] rounded-md bg-popover text-popover-foreground border border-border
                     shadow-md p-3 space-y-2"
          style={align === "right" ? { right: 0 } : { left: 0 }}
        >
          {typeof children === "function"
            ? children(() => setOpen(false))
            : children}
        </div>
      )}
    </div>
  );
}
