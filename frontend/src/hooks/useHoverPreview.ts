import { useCallback, useEffect, useRef, useState } from "react";

const DELAY_MS = 400;

function prefersReducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    window.matchMedia?.("(prefers-reduced-motion: reduce)").matches === true
  );
}

/**
 * Hover-intent for card previews. `active` flips true only after the pointer
 * rests on the element for DELAY_MS (so a mouse-sweep across a grid never fires),
 * and never under prefers-reduced-motion. Spread `handlers` onto the card.
 */
export function useHoverPreview() {
  const [active, setActive] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clear = useCallback(() => {
    if (timer.current) {
      clearTimeout(timer.current);
      timer.current = null;
    }
  }, []);

  const onMouseEnter = useCallback(() => {
    if (prefersReducedMotion()) return;
    clear();
    timer.current = setTimeout(() => setActive(true), DELAY_MS);
  }, [clear]);

  const onMouseLeave = useCallback(() => {
    clear();
    setActive(false);
  }, [clear]);

  useEffect(() => clear, [clear]);

  return { active, handlers: { onMouseEnter, onMouseLeave } };
}
