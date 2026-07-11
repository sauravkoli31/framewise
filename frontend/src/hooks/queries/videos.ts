import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useCallback } from "react";
import {
  fetchFeed,
  fetchVideo,
  fetchVideoGroupFaces,
  fetchVideoPeople,
  fetchVideos,
  saveWatch,
  undoAction,
  untagFromVideo,
} from "../../lib/api/client";
import type { VideoFilters } from "../../lib/api/models";
import { peopleKeys } from "./people";
import { reviewKeys } from "./review";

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
  /** Face groups present in a video (VideoDetail people strip). */
  people: (id: number) => ["video", id, "people"] as const,
  /** A group's faces within a video (review/tag modal). */
  groupFaces: (id: number, sel: { person_id?: number; cluster_id?: number }) =>
    ["video", id, "group-faces", sel] as const,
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

/** All face groups (named + unnamed) present in a video. */
export function useVideoPeople(id: number, opts?: { enabled?: boolean }) {
  return useQuery({
    queryKey: videoKeys.people(id),
    queryFn: () => fetchVideoPeople(id),
    enabled: opts?.enabled,
  });
}

/** One group's faces within a video (review/tag modal). */
export function useVideoGroupFaces(
  id: number,
  sel: { person_id?: number; cluster_id?: number },
  opts?: { enabled?: boolean },
) {
  return useQuery({
    queryKey: videoKeys.groupFaces(id, sel),
    queryFn: () => fetchVideoGroupFaces(id, sel),
    enabled: opts?.enabled,
  });
}

export type UntagSel = { person_id?: number; cluster_id?: number };

/** Untag a person/group from a video; refreshes the video's people + detail. */
export function useUntagFromVideo(
  id: number,
  opts: {
    onSuccess: (
      r: { undo_token: string; untagged: number },
      sel: UntagSel,
    ) => void;
    onError: (e: unknown) => void;
  },
) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (sel: UntagSel) => untagFromVideo(id, sel),
    onSuccess: (r, sel) => {
      void qc.invalidateQueries({ queryKey: videoKeys.people(id) });
      void qc.invalidateQueries({ queryKey: videoKeys.video(id) });
      // Untag changes the person's face/video counts and the review queue —
      // same membership-change bundle every other confirm/assign mutation uses.
      void qc.invalidateQueries({ queryKey: peopleKeys.list });
      void qc.invalidateQueries({ queryKey: reviewKeys.queue });
      void qc.invalidateQueries({ queryKey: reviewKeys.summary });
      opts.onSuccess(r, sel);
    },
    onError: opts.onError,
  });
}

/** Undo any review/untag action by token, then refresh a video's people. */
export function useVideoUndo(id: number) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (token: string) => undoAction(token),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: videoKeys.people(id) });
      void qc.invalidateQueries({ queryKey: videoKeys.video(id) });
      // Undo restores membership — refresh person counts + review queue too.
      void qc.invalidateQueries({ queryKey: peopleKeys.list });
      void qc.invalidateQueries({ queryKey: reviewKeys.queue });
      void qc.invalidateQueries({ queryKey: reviewKeys.summary });
    },
  });
}
