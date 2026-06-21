import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  attachReference,
  attachReferences,
  createPersonFromReference,
  createSearch,
  deleteReference,
  fetchPeople,
  fetchPerson,
  fetchReference,
  fetchReferenceMatches,
  fetchSearch,
  renamePerson,
  uploadReference,
} from "../../lib/api/client";
import type {
  PersonDetail,
  ReferenceDetail,
  ReferenceMatch,
  SearchStatus,
} from "../../lib/api/models";
import { reviewKeys } from "./review";
import { videoKeys } from "./videos";

/** Canonical people query key — moved verbatim from client.ts `qk.people`. */
export const peopleKeys = {
  list: ["people"] as const,
  detail: (id: number) => ["people", id] as const,
};

/** Reference query key factory. */
export const referenceKeys = {
  detail: (id: number) => ["references", id] as const,
  matches: (id: number, personId?: number) =>
    ["references", id, "matches", { personId }] as const,
};

/** Fast poll interval while a reference is still embedding. */
const REFERENCE_POLL_ACTIVE_MS = 2000;

/** Poll interval while a search is still processing. */
export const SEARCH_POLL_MS = 1500;

/** Search query key factory. */
export const searchKeys = {
  detail: (id: number) => ["searches", id] as const,
};

/** Shared post-confirm invalidations for all reference confirm mutations. */
function useInvalidateAfterConfirm() {
  const qc = useQueryClient();
  return (personId?: number) => {
    void qc.invalidateQueries({ queryKey: peopleKeys.list });
    void qc.invalidateQueries({ queryKey: reviewKeys.queue });
    void qc.invalidateQueries({ queryKey: reviewKeys.summary });
    void qc.invalidateQueries({ queryKey: ["videos"] });
    if (personId != null) {
      void qc.invalidateQueries({ queryKey: peopleKeys.detail(personId) });
    }
  };
}

export function usePeople() {
  return useQuery({ queryKey: peopleKeys.list, queryFn: fetchPeople });
}

export function usePerson(id: number) {
  return useQuery<PersonDetail>({
    queryKey: peopleKeys.detail(id),
    queryFn: () => fetchPerson(id),
    enabled: id > 0,
  });
}

export function useRenamePerson(opts?: {
  onSuccess?: () => void;
  onError?: (e: unknown) => void;
}) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, name }: { id: number; name: string }) =>
      renamePerson(id, name),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: peopleKeys.list });
      opts?.onSuccess?.();
    },
    onError: opts?.onError,
  });
}

/** Upload a reference photo. Returns { reference_id, status }. */
export function useUploadReference() {
  return useMutation({
    mutationFn: (form: FormData) => uploadReference(form),
  });
}

/**
 * Poll a reference's embed status. Polls at REFERENCE_POLL_ACTIVE_MS while
 * status === "pending"; stops (refetchInterval: false) once ready or failed.
 */
export function useReference(id: number, opts?: { enabled?: boolean }) {
  return useQuery<ReferenceDetail>({
    queryKey: referenceKeys.detail(id),
    queryFn: () => fetchReference(id),
    enabled: (opts?.enabled ?? true) && id > 0,
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status === "ready" || status === "failed") return false;
      return REFERENCE_POLL_ACTIVE_MS;
    },
  });
}

/** Kick off a new reference-image search. */
export function useCreateSearch() {
  return useMutation({ mutationFn: createSearch });
}

/**
 * Poll a search until it reaches "ready" or "failed". Polls at SEARCH_POLL_MS
 * while status is pending; stops once it settles. Pass `enabled: false` to
 * suspend fetching (e.g. while the reference is still embedding).
 */
export function useSearch(id: number | null, opts?: { enabled?: boolean }) {
  return useQuery<SearchStatus>({
    queryKey: searchKeys.detail(id ?? -1),
    queryFn: () => fetchSearch(id as number),
    enabled: (opts?.enabled ?? true) && id != null && id > 0,
    refetchInterval: (q) => {
      const s = q.state.data?.status;
      return s === "ready" || s === "failed" ? false : SEARCH_POLL_MS;
    },
  });
}

/** Attach multiple references (array form) to an existing person. */
export function useAttachReferences() {
  const qc = useQueryClient();
  const invalidate = useInvalidateAfterConfirm();
  return useMutation({
    mutationFn: ({
      personId,
      ...body
    }: {
      personId: number;
      reference_ids: number[];
      cluster_ids: number[];
      versions: number[];
      set_cover: boolean;
    }) => attachReferences(personId, body),
    onSuccess: (_r, vars) => {
      invalidate(vars.personId);
      // Broadly invalidate search queries so any open search result refreshes
      void qc.invalidateQueries({ queryKey: ["searches"] });
    },
  });
}

/**
 * Ranked cluster matches for a ready reference. Gated on `enabled` (should be
 * true only when the reference status === "ready").
 */
export function useReferenceMatches(
  id: number,
  opts: { personId?: number; enabled?: boolean },
) {
  return useQuery<{ items: ReferenceMatch[] }>({
    queryKey: referenceKeys.matches(id, opts.personId),
    queryFn: () => fetchReferenceMatches(id, opts.personId),
    enabled: (opts.enabled ?? true) && id > 0,
  });
}

/** Create a new person from a reference + confirm clusters. */
export function useCreatePersonFromReference(opts: {
  onSuccess: (
    r: { id: number; name: string; undo_token: string },
    vars: {
      name: string;
      reference_ids: number[];
      cluster_ids: number[];
      versions: number[];
      set_cover: boolean;
    },
  ) => void;
  onError: (e: unknown) => void;
}) {
  const invalidate = useInvalidateAfterConfirm();
  return useMutation({
    mutationFn: (vars: {
      name: string;
      reference_ids: number[];
      cluster_ids: number[];
      versions: number[];
      set_cover: boolean;
    }) => createPersonFromReference(vars),
    onSuccess: (r, vars) => {
      invalidate(r.id);
      opts.onSuccess(r, vars);
    },
    onError: opts.onError,
  });
}

/** Attach a reference to an existing person + confirm clusters. */
export function useAttachReference(opts: {
  onSuccess: (
    r: { undo_token: string },
    vars: {
      person_id: number;
      ref_id: number;
      cluster_ids: number[];
      versions: number[];
      set_cover: boolean;
    },
  ) => void;
  onError: (e: unknown) => void;
}) {
  const invalidate = useInvalidateAfterConfirm();
  return useMutation({
    mutationFn: (vars: {
      person_id: number;
      ref_id: number;
      cluster_ids: number[];
      versions: number[];
      set_cover: boolean;
    }) =>
      attachReference(vars.person_id, vars.ref_id, {
        cluster_ids: vars.cluster_ids,
        versions: vars.versions,
        set_cover: vars.set_cover,
      }),
    onSuccess: (r, vars) => {
      invalidate(vars.person_id);
      opts.onSuccess(r, vars);
    },
    onError: opts.onError,
  });
}

/** Delete a reference from a person. */
export function useDeleteReference(opts: {
  onSuccess: (
    r: { deleted: boolean },
    vars: { person_id: number; ref_id: number },
  ) => void;
  onError: (e: unknown) => void;
}) {
  const invalidate = useInvalidateAfterConfirm();
  return useMutation({
    mutationFn: (vars: { person_id: number; ref_id: number }) =>
      deleteReference(vars.person_id, vars.ref_id),
    onSuccess: (r, vars) => {
      invalidate(vars.person_id);
      opts.onSuccess(r, vars);
    },
    onError: opts.onError,
  });
}

// Re-export videoKeys so tests can reference it without importing videos
export { videoKeys };
