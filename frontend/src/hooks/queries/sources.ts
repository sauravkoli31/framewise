import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  addSource,
  deleteSource,
  fetchSources,
  rebuildSource,
  rescanSource,
} from "../../lib/api/client";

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

export function useRebuildSource(opts?: {
  onSuccess?: () => void;
  onError?: (e: unknown) => void;
}) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => rebuildSource(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: sourceKeys.list });
      opts?.onSuccess?.();
    },
    onError: opts?.onError,
  });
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
