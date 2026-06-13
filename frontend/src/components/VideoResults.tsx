import { useVideos } from "../hooks/queries/videos";
import type { VideoFilters } from "../lib/api/models";
import { EmptyState } from "./EmptyState";
import { VideoCard } from "./VideoCard";
import { VirtualGrid } from "./VirtualGrid";

/**
 * Shared results grid for Library and Home-when-searching. Driven by a
 * `VideoFilters` object → `fetchVideos`, with infinite "Load more" paging.
 * Distinguishes the three terminal states: error ("couldn't load"),
 * empty ("no matches"), and populated.
 */
export function VideoResults({
  filters,
  height = "70vh",
}: {
  filters: VideoFilters;
  height?: string;
}) {
  // Always request people so VideoCard can render face-dots. Merging here means
  // both Library and Home-search get face-dots without callers having to repeat it.
  const filtersWithPeople: VideoFilters = { ...filters, include_people: true };
  const {
    data,
    isLoading,
    isError,
    refetch,
    fetchNextPage,
    hasNextPage,
    isFetchingNextPage,
  } = useVideos(filtersWithPeople);

  const items = data?.pages.flatMap((p) => p.items) ?? [];

  if (isLoading) {
    return (
      <div data-testid="video-results" className="opacity-60">
        Loading…
      </div>
    );
  }

  if (isError) {
    return (
      <div data-testid="video-results">
        <EmptyState title="Couldn’t load videos" hint="Is the Framewise server running?" />
        <div className="text-center">
          <button
            type="button"
            onClick={() => refetch()}
            className="px-3 py-2 bg-card border border-border rounded-md hover:ring-1 hover:ring-ring text-sm"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  if (items.length === 0) {
    const hasFilters =
      !!filters.q ||
      !!filters.people?.length ||
      !!filters.clusters?.length ||
      !!filters.filetype?.length ||
      filters.size_min != null ||
      filters.size_max != null;
    return (
      <div data-testid="video-results">
        <EmptyState
          title="No videos match"
          hint={hasFilters ? "Try removing a filter or changing your search." : "Add a source to get started."}
        />
      </div>
    );
  }

  return (
    <div data-testid="video-results" className="space-y-4">
      <div style={{ height }}>
        <VirtualGrid
          items={items}
          columns={4}
          minColWidth={240}
          rowHeight={215}
          renderItem={(c) => <VideoCard card={c} />}
        />
      </div>
      {hasNextPage && (
        <button
          type="button"
          onClick={() => fetchNextPage()}
          disabled={isFetchingNextPage}
          className="px-3 py-2 bg-card border border-border rounded-md hover:ring-1 hover:ring-ring disabled:opacity-40"
        >
          {isFetchingNextPage ? "Loading…" : "Load more"}
        </button>
      )}
    </div>
  );
}
