import type { InfiniteData } from "@tanstack/react-query";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useCallback, useEffect, useMemo } from "react";
import type { NamePick } from "../../components/NameCombobox";
import type { NameResult, ReviewSort } from "../../lib/api/client";
import {
  bulkAssignClusters,
  fetchClusterFaces,
  fetchClusterHero,
  fetchClusterVideos,
  fetchReviewQueue,
  fetchReviewSummary,
  nameCluster,
  notAPerson,
  undoAction,
} from "../../lib/api/client";
import type {
  ClusterFace,
  ClusterReviewItem,
  ReviewQueueResponse,
  VideoCard,
} from "../../lib/api/models";
import { invalidateIdentityQueries } from "./identity";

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

export type ReviewQueueOptions = {
  person?: number;
  sort?: ReviewSort;
  enabled?: boolean;
};

const flatten = (data: InfiniteData<ReviewQueueResponse> | undefined) =>
  data?.pages.flatMap((page) => page.items) ?? [];

/** Incrementally loaded review queue. Pages are only fetched through the
 * explicit helpers, so consumers control when the backlog grows. */
export function useReviewQueue({
  person,
  sort,
  enabled = true,
}: ReviewQueueOptions = {}): {
  items: ClusterReviewItem[];
  firstPageItems: ClusterReviewItem[];
  total: number;
  isLoading: boolean;
  isError: boolean;
  hasNextPage: boolean;
  isFetchingNextPage: boolean;
  isFetchNextPageError: boolean;
  refetch: () => Promise<void>;
  fetchNextPage: () => Promise<ClusterReviewItem[]>;
  loadAll: () => Promise<ClusterReviewItem[]>;
} {
  const queueQ = useInfiniteQuery({
    queryKey: [...reviewKeys.queue, { person, sort }],
    queryFn: ({ pageParam }) =>
      fetchReviewQueue({ cursor: pageParam, suggestedPerson: person, sort }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled,
  });
  const items = useMemo(() => flatten(queueQ.data), [queueQ.data]);
  const firstPageItems = queueQ.data?.pages[0]?.items ?? [];
  const total = queueQ.data?.pages[0]?.total ?? items.length;
  const refetch = useCallback(async () => {
    await queueQ.refetch();
  }, [queueQ.refetch]);
  const fetchNextPage = useCallback(async () => {
    const result = await queueQ.fetchNextPage();
    return flatten(result.data);
  }, [queueQ.fetchNextPage]);
  const loadAll = useCallback(async () => {
    let result = queueQ.data;
    while (result?.pages.at(-1)?.next_cursor) {
      const next = await queueQ.fetchNextPage({ throwOnError: true });
      result = next.data;
    }
    return flatten(result);
  }, [queueQ.data, queueQ.fetchNextPage]);

  return {
    items,
    firstPageItems,
    total,
    isLoading: queueQ.isLoading,
    isError: queueQ.isError && queueQ.data == null,
    hasNextPage: queueQ.hasNextPage,
    isFetchingNextPage: queueQ.isFetchingNextPage,
    isFetchNextPageError: queueQ.isFetchNextPageError,
    refetch,
    fetchNextPage,
    loadAll,
  };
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
    queryFn: fetchReviewSummary,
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
    invalidateIdentityQueries(qc);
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
      invalidateIdentityQueries(qc, vars.personId);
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
