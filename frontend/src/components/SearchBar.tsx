import { useEffect, useRef, useState } from "react";

/**
 * Debounced search input. Keeps a local draft so typing is responsive, and
 * pushes `value` upward via `onChange` after `delay` ms of quiet. Stays in sync
 * if `value` changes externally (e.g. URL/back-button), without clobbering an
 * in-flight edit.
 */
export function SearchBar({
  value,
  onChange,
  delay = 250,
  placeholder = "Search videos and people…",
  className,
}: {
  value: string;
  onChange: (q: string) => void;
  delay?: number;
  placeholder?: string;
  className?: string;
}) {
  const [draft, setDraft] = useState(value);
  // Re-sync the draft when the canonical value changes from the outside
  // (navigation, clearing filters) — render-phase adjustment, not an effect.
  const [lastValue, setLastValue] = useState(value);
  if (value !== lastValue) {
    setLastValue(value);
    setDraft(value);
  }

  // Latch the latest onChange so the debounce timer doesn't re-subscribe.
  const onChangeRef = useRef(onChange);
  useEffect(() => {
    onChangeRef.current = onChange;
  });

  // Debounce: emit the draft upward after the delay; skip if already in sync.
  useEffect(() => {
    if (draft === value) return;
    const t = setTimeout(() => onChangeRef.current(draft), delay);
    return () => clearTimeout(t);
  }, [draft, value, delay]);

  return (
    <div className={`relative ${className ?? ""}`} data-testid="search-bar">
      <input
        type="search"
        role="searchbox"
        aria-label="Search videos and people"
        value={draft}
        placeholder={placeholder}
        onChange={(e) => setDraft(e.target.value)}
        className="w-full bg-card rounded-lg pl-3 pr-8 py-2 text-sm outline-hidden
                   ring-1 ring-border focus:ring-ring placeholder:text-muted-foreground"
      />
      {draft && (
        <button
          type="button"
          aria-label="Clear search"
          onClick={() => {
            setDraft("");
            onChangeRef.current("");
          }}
          className="absolute right-2 top-1/2 -translate-y-1/2 opacity-50 hover:opacity-100 text-sm"
        >
          ×
        </button>
      )}
    </div>
  );
}
