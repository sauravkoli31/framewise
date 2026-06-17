import { useVideosPage } from "../hooks/queries/videos";
import type { VideoFilters } from "../lib/api/models";
import { EmptyState } from "./EmptyState";
import { Pagination } from "./Pagination";
import { VideoCard } from "./VideoCard";
import { VirtualGrid } from "./VirtualGrid";

/**
 * Shared results grid for Library and Home-when-searching. Driven by a
 * `VideoFilters` object → `fetchVideos`, with a numbered pager. The current
 * page is owned by the caller (it lives in the URL) via `page`/`onPageChange`.
 * Distinguishes the three terminal states: error ("couldn't load"),
 * empty ("no matches"), and populated.
 */
export function VideoResults({
  filters,
  page,
  onPageChange,
}: {
  filters: VideoFilters;
  page: number;
  onPageChange: (page: number) => void;
}) {
  // Always request people so VideoCard can render face-dots. Merging here means
  // both Library and Home-search get face-dots without callers having to repeat it.
  const filtersWithPeople: VideoFilters = { ...filters, include_people: true };
  const { data, isLoading, isError, refetch, isPlaceholderData } =
    useVideosPage(filtersWithPeople, page);

  const items = data?.items ?? [];
  const pages = data?.pages ?? 1;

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
        <EmptyState
          title="Couldn’t load videos"
          hint="Is the Framewise server running?"
        />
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
          hint={
            hasFilters
              ? "Try removing a filter or changing your search."
              : "Add a source to get started."
          }
        />
      </div>
    );
  }

  return (
    <div data-testid="video-results" className="space-y-4">
      <div
        className={
          isPlaceholderData ? "opacity-60 transition-opacity" : undefined
        }
      >
        <VirtualGrid
          items={items}
          columns={4}
          minColWidth={240}
          rowHeight={215}
          window
          renderItem={(c) => <VideoCard card={c} />}
        />
      </div>
      <Pagination page={page} pages={pages} onPageChange={onPageChange} />
    </div>
  );
}
