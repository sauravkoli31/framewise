import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useCallback, useEffect, useMemo } from "react";
import type { NamePick } from "../../components/NameCombobox";
import type { NameResult } from "../../lib/api/client";
import {
  bulkAssignClusters,
  fetchClusterFaces,
  fetchClusterHero,
  fetchClusterVideos,
  fetchReviewQueue,
  nameCluster,
  notAPerson,
  undoAction,
} from "../../lib/api/client";
import type {
  ClusterFace,
  ClusterReviewItem,
  VideoCard,
} from "../../lib/api/models";
import { peopleKeys } from "./people";

/** Canonical review query keys — values moved verbatim from client.ts `qkReview`
 *  (and the inline `cluster-hero` key from Review.tsx). */
export const reviewKeys = {
  queue: ["clusters", "review"] as const,
  // Lightweight "first page + total" read for the nav badge / People banner /
  // Library people-strip. MUST be a distinct key from `queue` (which Review uses
  // as an infinite query) so the two result shapes never share a cache entry —
  // it's still prefix-matched by invalidations of `queue`.
  summary: ["clusters", "review", "summary"] as const,
  clusterFaces: (cid: number) => ["clusters", cid, "faces"] as const,
  clusterVideos: (cid: number) => ["clusters", cid, "videos"] as const,
  clusterHero: (cid: number) => ["cluster-hero", cid] as const,
};

/**
 * Whole-backlog review queue: loads EVERY page via the cursor (the auto-page-all
 * effect lives here) so prev/next/skip stays a local pointer move in the
 * component. Returns the flattened items + the backlog total + isLoading.
 */
export function useReviewQueue(person?: number): {
  items: ClusterReviewItem[];
  total: number;
  isLoading: boolean;
} {
  const queueQ = useInfiniteQuery({
    queryKey:
      person != null ? [...reviewKeys.queue, { person }] : reviewKeys.queue,
    queryFn: ({ pageParam }) => fetchReviewQueue(pageParam, person),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
  });
  const { fetchNextPage, hasNextPage, isFetchingNextPage } = queueQ;
  useEffect(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage();
  }, [hasNextPage, isFetchingNextPage, fetchNextPage]);

  const items: ClusterReviewItem[] = useMemo(
    () => queueQ.data?.pages.flatMap((p) => p.items) ?? [],
    [queueQ.data],
  );
  const total = queueQ.data?.pages[0]?.total ?? items.length;
  return { items, total, isLoading: queueQ.isLoading };
}

/**
 * ALL faces of a cluster, paged to exhaustion while `enabled` — so the rendered
 * set matches the header count (fixes the silent 50-cap). The auto-page-all
 * effect lives here. `loaded === !!data && !hasNextPage`.
 */
export function useClusterFaces(
  cid: number,
  opts: { enabled: boolean },
): { faces: ClusterFace[]; loaded: boolean } {
  const facesQ = useInfiniteQuery({
    queryKey: reviewKeys.clusterFaces(cid),
    queryFn: ({ pageParam }) => fetchClusterFaces(cid, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: opts.enabled,
  });
  const facesHasNext = facesQ.hasNextPage;
  const facesFetchingNext = facesQ.isFetchingNextPage;
  const facesFetchNext = facesQ.fetchNextPage;
  useEffect(() => {
    if (opts.enabled && facesHasNext && !facesFetchingNext)
      void facesFetchNext();
  }, [opts.enabled, facesHasNext, facesFetchingNext, facesFetchNext]);

  const faces = useMemo(
    () => facesQ.data?.pages.flatMap((p) => p.faces) ?? [],
    [facesQ.data],
  );
  const loaded = !!facesQ.data && !facesHasNext;
  return { faces, loaded };
}

/**
 * Distinct videos the cluster's faces appear in (most-seen-in first). Loaded
 * only while `enabled` (expanded review) — the grid never pays for it. Cleared
 * by the shared post-action invalidation bundle (see useInvalidateReview).
 */
export function useClusterVideos(
  cid: number,
  opts: { enabled: boolean },
): { videos: VideoCard[]; isLoading: boolean } {
  const q = useQuery({
    queryKey: reviewKeys.clusterVideos(cid),
    queryFn: () => fetchClusterVideos(cid),
    enabled: opts.enabled && cid > 0,
    staleTime: 60_000,
  });
  return { videos: q.data?.videos ?? [], isLoading: q.isLoading };
}

/**
 * Lazy hero for queue rows whose `hero_sha` is null: enabled only when the
 * current row has no hero (and there IS a current row — cid is 0 when none).
 * The result is the row's own sha if present, else the server-computed one.
 */
export function useClusterHero(
  cid: number,
  heroSha: string | null | undefined,
): { heroSha: string | null } {
  const heroQ = useQuery({
    queryKey: reviewKeys.clusterHero(cid),
    queryFn: () => fetchClusterHero(cid),
    enabled: heroSha == null && cid > 0,
    staleTime: Infinity,
  });
  return { heroSha: heroSha ?? heroQ.data?.hero_sha ?? null };
}

/**
 * First-page+total summary for the nav badge / People banner / Library strip.
 * Returns the queue items (named groups list) + the backlog total. Built on the
 * distinct `summary` key (see reviewKeys.summary) — moved verbatim from
 * Shell.tsx's inline `useReviewTotal`.
 */
export function useReviewSummary(): {
  items: ClusterReviewItem[];
  total: number;
  isLoading: boolean;
  isError: boolean;
} {
  const { data, isLoading, isError } = useQuery({
    queryKey: reviewKeys.summary,
    queryFn: () => fetchReviewQueue(),
  });
  return {
    items: data?.items ?? [],
    total: data?.total ?? 0,
    isLoading,
    isError,
  };
}

/** Convenience: just the backlog total (nav badge). Built on useReviewSummary. */
export function useReviewTotal(): number {
  return useReviewSummary().total;
}

/**
 * The shared post-action invalidation bundle (today's `reloadAfterAction`
 * invalidations, MINUS the component-local `selKeyRef` reset which stays in the
 * component). Exposed so the 409 path in Review.tsx can trigger it without
 * duplicating the key literals.
 */
export function useInvalidateReview(cid: number): () => void {
  const qc = useQueryClient();
  return useCallback(() => {
    void qc.invalidateQueries({ queryKey: reviewKeys.queue });
    void qc.invalidateQueries({ queryKey: peopleKeys.list });
    void qc.invalidateQueries({ queryKey: reviewKeys.clusterFaces(cid) });
    void qc.invalidateQueries({ queryKey: reviewKeys.clusterVideos(cid) });
  }, [qc, cid]);
}

export type NameClusterVars = {
  pick: NamePick;
  version: number;
  face_ids?: number[];
};

/**
 * Name (or merge) a cluster. The component owns the face_ids decision
 * (expanded && facesLoaded) and passes the already-built payload. Runs the
 * shared invalidation bundle, then the caller's onSuccess(result, vars).
 */
export function useNameCluster(
  cid: number,
  opts: {
    onSuccess: (r: NameResult, vars: NameClusterVars) => void;
    onError: (e: unknown) => void;
  },
) {
  const invalidate = useInvalidateReview(cid);
  return useMutation({
    mutationFn: ({ pick, version, face_ids }: NameClusterVars) =>
      nameCluster(cid, version, face_ids ? { ...pick, face_ids } : pick),
    onSuccess: (r, vars) => {
      invalidate();
      opts.onSuccess(r, vars);
    },
    onError: opts.onError,
  });
}

export type BulkAssignVars = {
  clusterIds: number[];
  versions: number[];
  personId: number;
};

/**
 * Bulk-assign several whole clusters to one existing person in a single
 * undo-logged action (the Library person-filter "confirm these groups" flow).
 * Invalidates the queue + people so the named groups drop out of review.
 */
export function useBulkAssign(opts: {
  onSuccess: (r: { undo_token: string }, vars: BulkAssignVars) => void;
  onError: (e: unknown) => void;
}) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ clusterIds, versions, personId }: BulkAssignVars) =>
      bulkAssignClusters(clusterIds, versions, personId),
    onSuccess: (r, vars) => {
      void qc.invalidateQueries({ queryKey: reviewKeys.queue });
      void qc.invalidateQueries({ queryKey: peopleKeys.list });
      opts.onSuccess(r, vars);
    },
    onError: opts.onError,
  });
}

/** Mark a cluster as "not a person". mutate({ version }). */
export function useNotAPerson(
  cid: number,
  opts: {
    onSuccess: (r: { undo_token: string }) => void;
    onError: (e: unknown) => void;
  },
) {
  const invalidate = useInvalidateReview(cid);
  return useMutation({
    mutationFn: ({ version }: { version: number }) => notAPerson(cid, version),
    onSuccess: (r) => {
      invalidate();
      opts.onSuccess(r);
    },
    onError: opts.onError,
  });
}

/** Undo a prior action by its token. mutate(token). */
export function useUndoAction(
  cid: number,
  opts: { onSuccess: () => void; onError: (e: unknown) => void },
) {
  const invalidate = useInvalidateReview(cid);
  return useMutation({
    mutationFn: (token: string) => undoAction(token),
    onSuccess: () => {
      invalidate();
      opts.onSuccess();
    },
    onError: opts.onError,
  });
}
