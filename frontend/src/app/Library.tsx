import { useInfiniteQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { EmptyState } from "../components/EmptyState";
import { PeopleFilter } from "../components/PeopleFilter";
import { VideoCard } from "../components/VideoCard";
import { VirtualGrid } from "../components/VirtualGrid";
import { fetchVideos, qk } from "../lib/api/client";
import type { MatchMode } from "../lib/api/models";

function parsePeople(raw: string | null): number[] {
  return raw ? raw.split(",").map(Number).filter((n) => Number.isFinite(n)) : [];
}

export function Library() {
  const [params, setParams] = useSearchParams();
  const people = parsePeople(params.get("people"));
  const match = (params.get("match") === "OR" ? "OR" : "AND") as MatchMode;

  const { data, isLoading, fetchNextPage, hasNextPage, isFetchingNextPage } = useInfiniteQuery({
    queryKey: qk.videos(people.join(","), match),
    queryFn: ({ pageParam }) => fetchVideos({ people, match, cursor: pageParam }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
  const items = data?.pages.flatMap((p) => p.items) ?? [];

  function applyFilter(sel: number[], m?: MatchMode) {
    const next = new URLSearchParams(params);
    if (sel.length) next.set("people", sel.join(",")); else next.delete("people");
    if (sel.length >= 2) next.set("match", m ?? match); else next.delete("match");
    setParams(next);
  }

  return (
    <div data-testid="library" className="space-y-4">
      <PeopleFilter selected={people} match={match} onChange={applyFilter} />
      {isLoading ? (
        <div className="opacity-60">Loading…</div>
      ) : items.length === 0 ? (
        <EmptyState title="No videos match"
          hint={people.length ? "Try removing a person or switching AND/OR." : "Add a source to get started."} />
      ) : (
        <div style={{ height: "70vh" }}>
          <VirtualGrid items={items} columns={4} minColWidth={180} rowHeight={170}
            renderItem={(c) => <VideoCard card={c} />} />
        </div>
      )}
      {hasNextPage && (
        <button type="button" onClick={() => fetchNextPage()} disabled={isFetchingNextPage}
          className="px-3 py-2 bg-surface rounded hover:ring-1 hover:ring-accent disabled:opacity-40">
          {isFetchingNextPage ? "Loading…" : "Load more"}
        </button>
      )}
    </div>
  );
}
