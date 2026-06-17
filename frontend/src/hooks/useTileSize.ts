import { useCallback, useState } from "react";

/**
 * A numeric UI preference (e.g. a grid tile's min pixel size) persisted to
 * localStorage so it sticks across visits. Keyed per-surface (Review, People).
 * Reads lazily on first render; writes through on every change. Falls back to
 * `fallback` when storage is unavailable or holds a non-number.
 */
export function useTileSize(
  key: string,
  fallback: number,
): [number, (n: number) => void] {
  const [size, setSize] = useState<number>(() => {
    try {
      const raw = localStorage.getItem(key);
      const n = raw == null ? NaN : Number(raw);
      return Number.isFinite(n) ? n : fallback;
    } catch {
      return fallback;
    }
  });
  const set = useCallback(
    (n: number) => {
      setSize(n);
      try {
        localStorage.setItem(key, String(n));
      } catch {
        /* ignore quota/denied */
      }
    },
    [key],
  );
  return [size, set];
}
