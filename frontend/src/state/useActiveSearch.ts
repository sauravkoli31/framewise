import { useCallback } from "react";
import { useSearchParams } from "react-router-dom";

/**
 * Reads and writes the `?search=<id>` URL param. Returns a stable
 * `setSearchId` callback that replaces the current history entry so the
 * browser back-button is not polluted with intermediate search states.
 */
export function useActiveSearch() {
  const [params, setParams] = useSearchParams();
  const raw = params.get("search");
  const searchId = raw && /^\d+$/.test(raw) ? Number(raw) : null;

  const setSearchId = useCallback(
    (id: number | null) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          if (id == null) next.delete("search");
          else next.set("search", String(id));
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  return { searchId, setSearchId };
}
