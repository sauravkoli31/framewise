import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { PeopleStrip } from "../components/PeopleStrip";
import { PersonReviewBanner } from "../components/PersonReviewBanner";
import { SearchBar } from "../components/SearchBar";
import { SizeFilter } from "../components/SizeFilter";
import { SortMenu } from "../components/SortMenu";
import { TypeFilter } from "../components/TypeFilter";
import { VideoResults } from "../components/VideoResults";
import type { VideoFilters } from "../lib/api/models";
import { DEFAULT_SORT, filtersFromParams } from "../lib/videoFilters";

export function Library() {
  const [params, setParams] = useSearchParams();
  const filters = useMemo(() => filtersFromParams(params), [params]);
  const page = Math.max(1, Number(params.get("page")) || 1);

  // Jump to a numbered page. Page 1 is the default, so it stays out of the URL.
  const setPage = useCallback(
    (next: number) => {
      setParams(
        (prev) => {
          const p = new URLSearchParams(prev);
          if (next > 1) p.set("page", String(next));
          else p.delete("page");
          return p;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  // Merge a partial change into the URL, pruning empties so the URL stays clean.
  const update = useCallback(
    (patch: Partial<VideoFilters>) => {
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev);
          const cur = filtersFromParams(prev);
          const merged: VideoFilters = { ...cur, ...patch };
          // Any filter/search/sort change restarts results at page 1.
          next.delete("page");

          const setCsv = (k: string, v: number[] | string[] | undefined) =>
            v?.length ? next.set(k, v.join(",")) : next.delete(k);
          const setNum = (k: string, v: number | undefined) =>
            v != null ? next.set(k, String(v)) : next.delete(k);

          setCsv("people", merged.people);
          setCsv("clusters", merged.clusters);
          setCsv("filetype", merged.filetype);
          setNum("size_min", merged.size_min);
          setNum("size_max", merged.size_max);

          if (merged.q) next.set("q", merged.q);
          else next.delete("q");

          if (merged.sort && merged.sort !== DEFAULT_SORT)
            next.set("sort", merged.sort);
          else next.delete("sort");

          // match only matters when 2+ entities are selected.
          const entityCount =
            (merged.people?.length ?? 0) + (merged.clusters?.length ?? 0);
          if (entityCount >= 2 && merged.match) next.set("match", merged.match);
          else next.delete("match");

          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  return (
    <div data-testid="library" className="space-y-6">
      {/* Page header */}
      <div className="space-y-0.5">
        <p className="text-eyebrow">Video library</p>
        <h1 className="font-display text-3xl font-bold tracking-tight">
          Library
        </h1>
      </div>

      {/* Toolbar row: search + filter/sort chips */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="w-full max-w-[340px]">
          <SearchBar value={filters.q ?? ""} onChange={(q) => update({ q })} />
        </div>
        <div className="flex items-center gap-2 ml-auto">
          <TypeFilter
            selected={filters.filetype ?? []}
            onChange={(filetype) => update({ filetype })}
          />
          <SizeFilter
            sizeMin={filters.size_min}
            sizeMax={filters.size_max}
            onChange={({ size_min, size_max }) =>
              update({ size_min, size_max })
            }
          />
          <SortMenu
            value={filters.sort ?? DEFAULT_SORT}
            onChange={(sort) => update({ sort })}
          />
        </div>
      </div>

      <PeopleStrip
        people={filters.people ?? []}
        clusters={filters.clusters ?? []}
        match={filters.match ?? "AND"}
        onChange={({ people, clusters, match }) =>
          update({ people, clusters, match })
        }
      />

      {filters.people?.length === 1 && !filters.clusters?.length && (
        <PersonReviewBanner personId={filters.people[0]} />
      )}

      <VideoResults filters={filters} page={page} onPageChange={setPage} />
    </div>
  );
}
