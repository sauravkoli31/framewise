import type { MatchMode, SortMode, VideoFilters } from "./api/models";

/* ── URL <-> filter mapping (spec §7) ─────────────────────────────────────
 * The full filter set lives in the URL so the view is bookmarkable and
 * survives refresh:
 *   people    csv ints   -> people[]
 *   clusters  csv ints   -> clusters[]
 *   match     AND|OR      -> match            (only meaningful with 2+ entities)
 *   q         string      -> q
 *   filetype  csv strings -> filetype[]
 *   size_min  int (bytes) -> size_min
 *   size_max  int (bytes) -> size_max
 *   sort      SortMode    -> sort             (omitted when "newest" default)
 */

export const SORT_OPTIONS: { value: SortMode; label: string }[] = [
  { value: "newest", label: "Newest" },
  { value: "oldest", label: "Oldest" },
  { value: "longest", label: "Longest" },
  { value: "recent_watch", label: "Recently watched" },
  { value: "largest", label: "Largest file" },
];

export const DEFAULT_SORT: SortMode = "newest";

const SORT_VALUES: SortMode[] = SORT_OPTIONS.map((o) => o.value);

function parseInts(raw: string | null): number[] {
  return raw
    ? raw
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean)
        .map(Number)
        .filter((n) => Number.isFinite(n))
    : [];
}
function parseStrings(raw: string | null): string[] {
  return raw
    ? raw
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean)
    : [];
}
function parseNum(raw: string | null): number | undefined {
  if (raw == null || raw.trim() === "") return undefined;
  const n = Number(raw);
  return Number.isFinite(n) ? n : undefined;
}
function parseSort(raw: string | null): SortMode {
  return SORT_VALUES.includes(raw as SortMode)
    ? (raw as SortMode)
    : DEFAULT_SORT;
}

/** Read the full filter set out of the URLSearchParams. */
export function filtersFromParams(params: URLSearchParams): VideoFilters {
  const people = parseInts(params.get("people"));
  const clusters = parseInts(params.get("clusters"));
  const match: MatchMode = params.get("match") === "OR" ? "OR" : "AND";
  return {
    people,
    clusters,
    match,
    q: params.get("q") ?? "",
    filetype: parseStrings(params.get("filetype")),
    size_min: parseNum(params.get("size_min")),
    size_max: parseNum(params.get("size_max")),
    sort: parseSort(params.get("sort")),
  };
}
