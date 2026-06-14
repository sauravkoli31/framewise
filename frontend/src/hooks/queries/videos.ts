import { useCallback } from "react";
import {
  keepPreviousData,
  useQuery,
} from "@tanstack/react-query";
import {
  fetchFeed,
  fetchVideo,
  fetchVideos,
  saveWatch,
} from "../../lib/api/client";
import type { VideoFilters } from "../../lib/api/models";

/** Canonical video query keys. */
export const videoKeys = {
  feed: ["discovery", "feed"] as const,
  video: (id: number) => ["video", id] as const,
  videosByIds: (ids: number[]) => ["videos", "ids", ids] as const,
  /** Results key — cursor excluded (paging is carried by `page`, see below). */
  results: (filters: VideoFilters) => {
    const keyable: VideoFilters = { ...filters, cursor: undefined };
    return ["videos", "results", keyable] as const;
  },
  /** A single numbered page of results. */
  page: (filters: VideoFilters, page: number) =>
    [...videoKeys.results(filters), "page", page] as const,
};

/**
 * One numbered page of video results driven by the full filter set.
 * `placeholderData: keepPreviousData` keeps the current page on screen while
 * the next page (or a filter change) loads, so the grid never flashes empty.
 */
export function useVideosPage(filters: VideoFilters, page: number) {
  return useQuery({
    queryKey: videoKeys.page(filters, page),
    queryFn: () => fetchVideos({ ...filters, page }),
    placeholderData: keepPreviousData,
  });
}

/** Home feed (curated discovery rows). */
export function useFeed() {
  return useQuery({ queryKey: videoKeys.feed, queryFn: fetchFeed });
}

/** Single video detail. */
export function useVideoDetail(id: number, opts?: { enabled?: boolean }) {
  return useQuery({
    queryKey: videoKeys.video(id),
    queryFn: () => fetchVideo(id),
    retry: false,
    enabled: opts?.enabled,
  });
}

/** Batch-fetch videos by id list (used for related-video strips). */
export function useVideosByIds(ids: number[]) {
  return useQuery({
    queryKey: videoKeys.videosByIds(ids),
    queryFn: () => fetchVideos({ ids }),
    enabled: ids.length > 0,
  });
}

/** Fire-and-forget watch-position save. Deliberately NOT a useMutation and
 *  with NO invalidation — the Player calls this on timeupdate/pause/unmount
 *  and today's behavior performs no cache refresh (the resume position is
 *  re-read on the next detail fetch). Behavior-identical to the previous
 *  direct `saveWatch` calls. */
export function useSaveWatch() {
  return useCallback((id: number, position_s: number, completed = false) => {
    void saveWatch(id, position_s, completed);
  }, []);
}
