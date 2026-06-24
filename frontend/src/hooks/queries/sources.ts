import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import {
  addSource,
  deleteSource,
  fetchRebuildProgress,
  fetchSources,
  rebuildSource,
  rescanSource,
} from "../../lib/api/client";
import type { RebuildProgress } from "../../lib/api/models";

/** Canonical sources query key — moved verbatim from client.ts `qkSources`. */
export const sourceKeys = {
  list: ["sources"] as const,
};

export function useSources() {
  return useQuery({ queryKey: sourceKeys.list, queryFn: fetchSources });
}

export function useAddSource(opts?: {
  onSuccess?: () => void;
  onError?: (e: unknown) => void;
}) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ sub_path, label }: { sub_path: string; label: string }) =>
      addSource(sub_path, label),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: sourceKeys.list });
      opts?.onSuccess?.();
    },
    onError: opts?.onError,
  });
}

export function useRescanSource(opts?: {
  onSuccess?: () => void;
  onError?: (e: unknown) => void;
}) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => rescanSource(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: sourceKeys.list });
      opts?.onSuccess?.();
    },
    onError: opts?.onError,
  });
}

export const rebuildProgressKeys = {
  progress: (id: number) => ["sources", id, "rebuild-progress"] as const,
};

export function useRebuildSource(opts?: {
  onSuccess?: (result: {
    job_id: number;
    status: string;
    already?: boolean;
  }) => void;
  onError?: (e: unknown) => void;
}) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, confirm }: { id: number; confirm: string }) =>
      rebuildSource(id, confirm),
    onSuccess: (result) => {
      void qc.invalidateQueries({ queryKey: sourceKeys.list });
      opts?.onSuccess?.(result);
    },
    onError: opts?.onError,
  });
}

/** Poll interval for rebuild progress: fast while actively rebuilding, stop otherwise. */
export function rebuildPollInterval(data?: RebuildProgress): number | false {
  if (data?.status.startsWith("rebuild_")) return 3000;
  return false;
}

/**
 * Poll GET /sources/:id/rebuild while a rebuild is in flight.
 * `enabled` gates the query (set to true once a rebuild is confirmed active).
 *
 * When the polled status transitions from a `rebuild_*` phase to `idle` (the
 * rebuild finished), invalidate `sourceKeys.list` ONCE so the source row — which
 * `useSources` does not poll — refetches its real status instead of showing a stale
 * `rebuild_rescanning` until a manual reload (I1).
 */
export function useRebuildProgress(id: number, opts?: { enabled?: boolean }) {
  const qc = useQueryClient();
  const query = useQuery({
    queryKey: rebuildProgressKeys.progress(id),
    queryFn: () => fetchRebuildProgress(id),
    enabled: opts?.enabled ?? true,
    refetchInterval: (q) => rebuildPollInterval(q.state.data),
  });

  const prevStatus = useRef<string | undefined>(undefined);
  const status = query.data?.status;
  useEffect(() => {
    const wasRebuilding = prevStatus.current?.startsWith("rebuild_") ?? false;
    if (wasRebuilding && status === "idle") {
      void qc.invalidateQueries({ queryKey: sourceKeys.list });
    }
    prevStatus.current = status;
  }, [status, qc]);

  return query;
}

export function useDeleteSource(opts?: {
  onSuccess?: () => void;
  onError?: (e: unknown) => void;
}) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => deleteSource(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: sourceKeys.list });
      opts?.onSuccess?.();
    },
    onError: opts?.onError,
  });
}
