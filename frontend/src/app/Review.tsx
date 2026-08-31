import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { EmptyState } from "../components/EmptyState";
import { FaceGrid } from "../components/FaceGrid";
import { ImageSizeSlider } from "../components/ImageSizeSlider";
import type { NameComboboxHandle, NamePick } from "../components/NameCombobox";
import { NameCombobox } from "../components/NameCombobox";
import { Pagination } from "../components/Pagination";
import { ReviewGroupGrid } from "../components/ReviewGroupGrid";
import { ReviewNav, type SkippedItem } from "../components/ReviewNav";
import { ReviewToolbar } from "../components/ReviewToolbar";
import { FastMatchLane } from "../components/review/FastMatchLane";
import { SuggestionEvidence } from "../components/review/SuggestionEvidence";
import { Toast } from "../components/Toast";
import { VideoCard } from "../components/VideoCard";
import { usePeople } from "../hooks/queries/people";
import {
  useBulkAssign,
  useClusterFaces,
  useClusterVideos,
  useInvalidateReview,
  useNameCluster,
  useNotAPerson,
  useReviewQueue,
  useUndoAction,
} from "../hooks/queries/review";
import { useIdentityMutation } from "../hooks/useIdentityMutation";
import { useTileSize } from "../hooks/useTileSize";
import {
  ApiError,
  bulkAssignClusters,
  type ReviewSort,
} from "../lib/api/client";
import { pageCount, pageSlice } from "../lib/pagination";
import { mostLikelySimilar } from "../lib/reviewSort";
import { useLiveIdentity } from "../state/LiveIdentityContext";
import { useRecentActions } from "../state/RecentActionsContext";

type ToastState = { message: string; token?: string };
type LastNamed = { id: number; name: string };

/** Client-side page sizes for the expanded (level-2) review screen. Faces are
 *  small scannable tiles; the "Seen in" cards are larger. */
const FACES_PER_PAGE = 48;
const VIDEOS_PER_PAGE = 12;

export function Review() {
  const { addAction } = useRecentActions();
  const { active: processingActive, detectedRevision } = useLiveIdentity();
  const [toast, setToast] = useState<ToastState | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  /** Grid (landing) ⇄ expanded toggle for the current group. */
  const [expanded, setExpanded] = useState(false);
  /** Client-side cursor over the loaded queue (a tile click / prev/next moves this). */
  const [pointer, setPointer] = useState(0);
  /** Cluster ids the user skipped this session (client-side only). */
  const [skipSet, setSkipSet] = useState<Set<number>>(new Set());
  /** Last person named/merged this session — powers the "Same as" quick action. */
  const [lastNamed, setLastNamed] = useState<LastNamed | null>(null);
  const comboRef = useRef<NameComboboxHandle>(null);
  /** Face-tile min width (px), user-adjustable + persisted. */
  const [tile, setTile] = useTileSize("review-tile", 72);
  /** Client-side pager pages for the faces grid and the "Seen in" video strip. */
  const [facesPage, setFacesPage] = useState(1);
  const [videosPage, setVideosPage] = useState(1);
  /** Landing-grid multi-select (person-filter bulk-name flow). */
  const [selectedGroups, setSelectedGroups] = useState<Set<number>>(new Set());
  /** Landing sort (general review only): biggest groups vs. closest person match. */
  const [reviewSort, setReviewSort] = useState<ReviewSort>("largest");
  const [selectingAll, setSelectingAll] = useState(false);
  const [selectAllError, setSelectAllError] = useState(false);

  const [searchParams] = useSearchParams();
  const personParam = searchParams.get("person");
  const personId =
    personParam != null && Number.isFinite(Number(personParam))
      ? Number(personParam)
      : undefined;

  // General review keeps separately ordered server queues so each cursor stays
  // globally ordered. The match queue also supplies the bounded Fast Confirm
  // lane; a person-filtered queue replaces both while its filter is active.
  const largestQueue = useReviewQueue({
    sort: "largest",
    enabled: personId == null,
  });
  const matchQueue = useReviewQueue({
    sort: "match",
    enabled: personId == null,
  });
  const personQueue = useReviewQueue({
    person: personId,
    enabled: personId != null,
  });
  const queueIdentity = personId != null ? `person:${personId}` : reviewSort;
  const activeQueue =
    personId != null
      ? personQueue
      : reviewSort === "match"
        ? matchQueue
        : largestQueue;
  const { items, total, isLoading: queueLoading } = activeQueue;
  const refreshLiveQueues = useCallback(async () => {
    if (personId != null) {
      await personQueue.refetch();
      return;
    }
    await Promise.all([largestQueue.refetch(), matchQueue.refetch()]);
  }, [personId, personQueue.refetch, largestQueue.refetch, matchQueue.refetch]);
  const seenLiveRevisionRef = useRef(detectedRevision);
  const pendingLiveRefreshRef = useRef(false);

  // The live signal comes from the shared EventSource. Refresh immediately on
  // the landing grid, but never replace/reorder a group while it is open. A
  // deferred edge is applied as soon as the reviewer returns to the grid.
  useEffect(() => {
    if (detectedRevision !== seenLiveRevisionRef.current) {
      seenLiveRevisionRef.current = detectedRevision;
      if (expanded) {
        pendingLiveRefreshRef.current = true;
        return;
      }
      void refreshLiveQueues();
      return;
    }
    if (!expanded && pendingLiveRefreshRef.current) {
      pendingLiveRefreshRef.current = false;
      void refreshLiveQueues();
    }
  }, [detectedRevision, expanded, refreshLiveQueues]);
  const pageFetchRef = useRef<{
    identity: string;
    promise: Promise<(typeof items)[number][]>;
  } | null>(null);
  const navigationOperationRef = useRef(0);
  const boundaryTransitionRef = useRef<number | null>(null);

  // All one-page consumers share the same in-flight promise for an ordered
  // queue. A tile can open while the landing grid is fetching; Next/Skip must
  // await that request instead of treating `isFetchingNextPage` as a dead end.
  const fetchOnePage = useCallback(() => {
    const pending = pageFetchRef.current;
    if (pending?.identity === queueIdentity) return pending.promise;

    const promise = activeQueue.fetchNextPage();
    pageFetchRef.current = { identity: queueIdentity, promise };
    void promise.then(
      () => {
        if (pageFetchRef.current?.promise === promise)
          pageFetchRef.current = null;
      },
      () => {
        if (pageFetchRef.current?.promise === promise)
          pageFetchRef.current = null;
      },
    );
    return promise;
  }, [activeQueue.fetchNextPage, queueIdentity]);

  // Pointer state belongs to one ordered queue. Ordinary sort/person changes
  // reset it; Fast Confirm updates this ref before switching queues so its
  // already-loaded match row can open without being reset.
  const queueIdentityRef = useRef(queueIdentity);
  if (queueIdentityRef.current !== queueIdentity) {
    navigationOperationRef.current += 1;
    boundaryTransitionRef.current = null;
    queueIdentityRef.current = queueIdentity;
    if (pointer !== 0) setPointer(0);
    if (expanded) setExpanded(false);
  }

  // Fast Confirm is intentionally bounded to the first globally ranked match
  // page. Its rows are removed from whichever general queue backs the grid.
  const similarItems = useMemo(
    () =>
      personId == null ? mostLikelySimilar(matchQueue.firstPageItems) : [],
    [personId, matchQueue.firstPageItems],
  );
  const gridItems = useMemo(() => {
    if (personId != null) return items;
    if (similarItems.length === 0) return items;
    const banded = new Set(similarItems.map((it) => it.cluster_id));
    return items.filter((it) => !banded.has(it.cluster_id));
  }, [personId, items, similarItems]);

  // Clamp the pointer whenever the queue shrinks (server actions remove items)
  // — render-phase adjustment, not an effect.
  const safePointer =
    items.length === 0 ? 0 : Math.min(pointer, items.length - 1);
  if (pointer !== safePointer) setPointer(safePointer);

  const current = items[safePointer] ?? null;
  const cid = current?.cluster_id ?? 0;

  // When the current cluster changes out from under us (a server action removed
  // the expanded group, so the queue advanced) drop back to the grid —
  // render-phase adjustment keyed on the cid. Opening a tile updates this ref
  // in the same tick so an intentional open isn't bounced back to the grid.
  const cidRef = useRef(cid);
  if (cidRef.current !== cid) {
    cidRef.current = cid;
    if (expanded) setExpanded(false);
  }

  const { data: people } = usePeople();

  // --- Faces: load ALL faces of the current cluster (page through the cursor)
  // so the rendered set matches the header count (fixes the silent 50-cap).
  // Only while expanded — the grid never pays the load-all-faces cost.
  const { faces, loaded: facesLoaded } = useClusterFaces(cid, {
    enabled: !!current && expanded,
  });

  // --- Videos: the distinct videos this cluster's faces appear in, shown as a
  // "Seen in" strip below the faces. Loaded only while expanded.
  const { videos: seenIn } = useClusterVideos(cid, {
    enabled: !!current && expanded,
  });

  // --- Client-side pagination of the loaded faces + videos --------------------
  // Reset both pagers to page 1 whenever the displayed group changes (any nav:
  // prev/next/open/queue-removal) — render-phase, keyed on cid.
  const pageKeyRef = useRef(cid);
  if (pageKeyRef.current !== cid) {
    pageKeyRef.current = cid;
    setFacesPage(1);
    setVideosPage(1);
  }
  // Clamp to valid range as the loaded arrays grow/shrink (faces stream in via
  // the cursor; an action can shrink the set) — mirrors the safePointer pattern.
  const facesPages = pageCount(faces.length, FACES_PER_PAGE);
  const safeFacesPage = Math.min(facesPage, facesPages);
  if (facesPage !== safeFacesPage) setFacesPage(safeFacesPage);
  const videosPages = pageCount(seenIn.length, VIDEOS_PER_PAGE);
  const safeVideosPage = Math.min(videosPage, videosPages);
  if (videosPage !== safeVideosPage) setVideosPage(safeVideosPage);

  const facesOnPage = pageSlice(faces, safeFacesPage, FACES_PER_PAGE);
  const videosOnPage = pageSlice(seenIn, safeVideosPage, VIDEOS_PER_PAGE);

  // --- Default-selected: when a cluster's faces finish loading, select all.
  // Keyed on the cluster id so switching groups re-selects everything.
  const selKeyRef = useRef<string>("");
  useEffect(() => {
    if (!current || !facesLoaded) return;
    const key = `${current.cluster_id}`;
    if (selKeyRef.current === key) return;
    selKeyRef.current = key;
    setSelected(new Set(faces.map((f) => f.id)));
  }, [current, facesLoaded, faces]);

  // Move focus to the combobox on expand (keyboard-continuous), so the letter
  // shortcuts keep working.
  useEffect(() => {
    if (current && expanded) comboRef.current?.focus();
  }, [current, expanded]);

  // --- Selection helpers ----------------------------------------------------
  const toggle = useCallback((id: number) => {
    setSelected((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  }, []);
  const selectAll = useCallback(
    () => setSelected(new Set(faces.map((f) => f.id))),
    [faces],
  );
  const deselectAll = useCallback(() => setSelected(new Set()), []);
  const invert = useCallback(() => {
    setSelected(
      (s) => new Set(faces.filter((f) => !s.has(f.id)).map((f) => f.id)),
    );
  }, [faces]);

  // --- Queue mutations ------------------------------------------------------
  // The hook invalidation bundle (queue + people + this cluster's faces) is the
  // server side of today's `reloadAfterAction`; the `selKeyRef` reset below is
  // the component-local half (re-selects the new head cluster's faces).
  const invalidateReview = useInvalidateReview(cid);

  function onActionError(e: unknown) {
    if (e instanceof ApiError && e.code === "cluster_superseded") {
      setToast({ message: "This group changed — reloaded." });
      selKeyRef.current = "";
      invalidateReview();
    } else {
      setToast({ message: e instanceof Error ? e.message : "Action failed." });
    }
  }

  const nameMut = useNameCluster(cid, {
    onSuccess: (r, { pick, face_ids }) => {
      selKeyRef.current = "";
      setExpanded(false); // return to the grid; the named group is gone from items
      setToast({ message: "Named.", token: r.undo_token });
      // Remember who we just named for the "Same as" quick action.
      if ("person_id" in pick) {
        const p = people?.items.find((pp) => pp.id === pick.person_id);
        if (p) setLastNamed({ id: p.id, name: p.name });
      } else if ("name" in pick) {
        setLastNamed({ id: r.person_id, name: pick.name });
      }
      const actionName =
        "name" in pick
          ? pick.name
          : (people?.items.find((person) => person.id === pick.person_id)
              ?.name ?? "Person");
      const faceCount =
        face_ids?.length ?? current?.faces ?? current?.size ?? 0;
      addAction({
        message: `${actionName} confirmed`,
        detail: `${faceCount} face${faceCount === 1 ? "" : "s"}`,
        undoToken: r.undo_token,
      });
    },
    onError: onActionError,
  });

  const napMut = useNotAPerson(cid, {
    onSuccess: (r) => {
      selKeyRef.current = "";
      setExpanded(false); // return to the grid; the marked group is gone from items
      setToast({ message: "Marked not a person.", token: r.undo_token });
      addAction({
        message: "Marked not a person",
        detail: `${current?.faces ?? current?.size ?? 0} faces reviewed`,
        undoToken: r.undo_token,
      });
    },
    onError: onActionError,
  });

  const undoMut = useUndoAction(cid, {
    onSuccess: () => {
      selKeyRef.current = "";
      setToast(null);
    },
    onError: onActionError,
  });

  // --- Landing bulk-assign (Library person-filter "confirm these groups") ----
  // Clear the selection whenever the person filter changes — render-phase.
  const selPersonRef = useRef(personId);
  if (selPersonRef.current !== personId) {
    selPersonRef.current = personId;
    if (selectedGroups.size) setSelectedGroups(new Set());
  }
  const personName =
    personId != null
      ? (people?.items.find((p) => p.id === personId)?.name ?? null)
      : null;
  const selectedGroupItems = useMemo(
    () => items.filter((it) => selectedGroups.has(it.cluster_id)),
    [items, selectedGroups],
  );

  const bulkMut = useBulkAssign({
    onSuccess: (r, vars) => {
      const n = vars.clusterIds.length;
      setSelectedGroups(new Set());
      setToast({
        message: `Named ${n} group${n === 1 ? "" : "s"}.`,
        token: r.undo_token,
      });
      addAction({
        message: `${personName ?? "Person"} confirmed`,
        detail: `${n} group${n === 1 ? "" : "s"}`,
        undoToken: r.undo_token,
      });
      if (personId != null && personName)
        setLastNamed({ id: personId, name: personName });
    },
    onError: onActionError,
  });

  const fastMut = useIdentityMutation({
    mutationFn: (item: (typeof items)[number]) => {
      const suggestion = item.suggestions?.[0];
      if (!suggestion)
        return Promise.reject(new Error("Suggestion unavailable."));
      return bulkAssignClusters(
        [item.cluster_id],
        [item.version],
        suggestion.person_id,
      );
    },
    describe: (_result, item) => ({
      message: `${item.suggestions?.[0]?.name ?? "Person"} confirmed`,
      detail: `${item.faces} face${item.faces === 1 ? "" : "s"} in ${item.videos} video${item.videos === 1 ? "" : "s"}`,
    }),
    affectedPersonId: (_result, item) => item.suggestions?.[0]?.person_id,
    onSuccess: (result, item) => {
      const suggestion = item.suggestions?.[0];
      setToast({ message: "Confirmed.", token: result.undo_token });
      if (suggestion)
        setLastNamed({ id: suggestion.person_id, name: suggestion.name });
    },
    onError: onActionError,
  });

  const toggleGroup = useCallback((id: number) => {
    setSelectAllError(false);
    setSelectedGroups((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  }, []);
  const clearGroups = useCallback(() => {
    setSelectAllError(false);
    setSelectedGroups(new Set());
  }, []);
  const selectAllGroups = useCallback(async () => {
    const identity = queueIdentity;
    setSelectingAll(true);
    setSelectAllError(false);
    try {
      const allItems = await activeQueue.loadAll();
      if (queueIdentityRef.current === identity) {
        setSelectedGroups(new Set(allItems.map((item) => item.cluster_id)));
      }
    } catch {
      if (queueIdentityRef.current === identity) setSelectAllError(true);
    } finally {
      setSelectingAll(false);
    }
  }, [activeQueue.loadAll, queueIdentity]);
  const bulkName = useCallback(() => {
    if (personId == null || selectedGroupItems.length === 0) return;
    bulkMut.mutate({
      clusterIds: selectedGroupItems.map((i) => i.cluster_id),
      versions: selectedGroupItems.map((i) => i.version),
      personId,
    });
  }, [personId, selectedGroupItems, bulkMut]);

  // Pass face_ids only when faces are actually loaded (expanded); the backend
  // treats a missing face_ids as "the whole cluster".
  const namePick = useCallback(
    (pick: NamePick) => {
      if (!current) return;
      nameMut.mutate({
        pick,
        version: current.version,
        face_ids: expanded && facesLoaded ? [...selected] : undefined,
      });
    },
    [current, nameMut, expanded, facesLoaded, selected],
  );

  const busy =
    nameMut.isPending ||
    napMut.isPending ||
    undoMut.isPending ||
    bulkMut.isPending ||
    fastMut.isPending ||
    selectingAll;

  // --- Navigation over incrementally loaded server pages --------------------
  const goPrev = useCallback(() => {
    navigationOperationRef.current += 1;
    setPointer((p) => {
      const next = Math.max(0, p - 1);
      cidRef.current = items[next]?.cluster_id ?? cidRef.current;
      return next;
    });
  }, [items]);
  const advance = useCallback(async () => {
    const nextIndex = safePointer + 1;
    let successor = items[nextIndex];
    if (!successor) {
      if (!activeQueue.hasNextPage && !activeQueue.isFetchingNextPage) return;
      if (boundaryTransitionRef.current != null) return;

      const operation = ++navigationOperationRef.current;
      const identity = queueIdentity;
      const clusterId = current?.cluster_id ?? null;
      boundaryTransitionRef.current = operation;
      try {
        const loadedItems = await fetchOnePage();
        successor = loadedItems[nextIndex];
      } finally {
        if (boundaryTransitionRef.current === operation) {
          boundaryTransitionRef.current = null;
        }
      }
      if (
        navigationOperationRef.current !== operation ||
        queueIdentityRef.current !== identity ||
        cidRef.current !== clusterId
      ) {
        return;
      }
    }
    if (!successor) return;
    cidRef.current = successor.cluster_id;
    setPointer(nextIndex);
  }, [
    activeQueue.hasNextPage,
    activeQueue.isFetchingNextPage,
    current,
    fetchOnePage,
    items,
    queueIdentity,
    safePointer,
  ]);
  const goNext = useCallback(() => void advance(), [advance]);
  const skip = useCallback(() => {
    if (!current) return;
    setSkipSet((s) => new Set(s).add(current.cluster_id));
    setExpanded(false);
    void advance();
  }, [current, advance]);

  // Open a tile: point at that cluster and expand. We advance `cidRef` in the
  // same tick so the cid-change guard above (which collapses on cid change)
  // doesn't bounce this intentional open back to the grid.
  const openGroup = useCallback(
    (clusterId: number) => {
      const idx = items.findIndex((it) => it.cluster_id === clusterId);
      if (idx < 0) return;
      setSkipSet((s) => {
        const n = new Set(s);
        n.delete(clusterId);
        return n;
      });
      navigationOperationRef.current += 1;
      cidRef.current = clusterId;
      setPointer(idx);
      setExpanded(true);
    },
    [items],
  );

  const openFastGroup = useCallback(
    (clusterId: number) => {
      const idx = matchQueue.items.findIndex(
        (item) => item.cluster_id === clusterId,
      );
      if (idx < 0) return;
      setSkipSet((s) => {
        const next = new Set(s);
        next.delete(clusterId);
        return next;
      });
      navigationOperationRef.current += 1;
      queueIdentityRef.current = "match";
      cidRef.current = clusterId;
      setReviewSort("match");
      setPointer(idx);
      setExpanded(true);
    },
    [matchQueue.items],
  );

  const loadMore = useCallback(() => {
    if (!activeQueue.hasNextPage) return;
    void fetchOnePage();
  }, [activeQueue.hasNextPage, fetchOnePage]);

  const sameAsLast = useCallback(() => {
    if (!current || !lastNamed) return;
    namePick({ person_id: lastNamed.id });
  }, [current, lastNamed, namePick]);

  const collapse = useCallback(() => {
    navigationOperationRef.current += 1;
    setExpanded(false);
  }, []);

  const personChip =
    personId != null ? (
      <span
        data-testid="review-person-filter"
        className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[13px]"
      >
        Likely:{" "}
        {people?.items.find((p) => p.id === personId)?.name ?? `#${personId}`}
        <Link
          to="/review"
          aria-label="Clear person filter"
          className="opacity-60 hover:opacity-100"
        >
          ✕
        </Link>
      </span>
    ) : null;

  // Skipped list for the in-review nav menu (1-based position within the queue).
  const skippedItems: SkippedItem[] = useMemo(
    () =>
      items
        .map((it, i) => ({ it, i }))
        .filter(({ it }) => skipSet.has(it.cluster_id))
        .map(({ it, i }) => ({
          cluster_id: it.cluster_id,
          position: i + 1,
          videos: it.videos,
        })),
    [items, skipSet],
  );

  // --- Keyboard shortcuts ---------------------------------------------------
  // The grid landing has no per-group shortcuts (clicks open tiles); the letter
  // shortcuts and prev/next only apply once a group is expanded. Escape always
  // collapses back to the grid.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (!expanded || !current || busy) return;
      const t = e.target as HTMLElement | null;
      const typing =
        t &&
        (t.tagName === "INPUT" ||
          t.tagName === "TEXTAREA" ||
          t.isContentEditable);
      if (e.key === "Escape") {
        e.preventDefault();
        collapse();
        return;
      }
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        goPrev();
        return;
      }
      if (e.key === "ArrowRight") {
        e.preventDefault();
        if (boundaryTransitionRef.current != null) return;
        goNext();
        return;
      }
      if (typing) return; // letter shortcuts only when not typing
      const k = e.key.toLowerCase();
      if (k === "a") {
        e.preventDefault();
        selectAll();
      } else if (k === "s") {
        e.preventDefault();
        skip();
      } else if (k === "x") {
        e.preventDefault();
        napMut.mutate({ version: current.version });
      } else if (k === "p" && lastNamed) {
        e.preventDefault();
        sameAsLast();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [
    current,
    busy,
    expanded,
    collapse,
    goPrev,
    goNext,
    selectAll,
    skip,
    napMut,
    lastNamed,
    sameAsLast,
  ]);

  const undoToken = toast?.token;
  const undoToast = undoToken ? () => undoMut.mutate(undoToken) : undefined;

  // --- Render ---------------------------------------------------------------
  if (queueLoading) return <div className="opacity-60">Loading…</div>;

  if (activeQueue.isError) {
    return (
      <div className="space-y-3">
        {personChip && (
          <div className="flex items-baseline gap-3">{personChip}</div>
        )}
        <div
          role="alert"
          className="flex flex-wrap items-center gap-3 rounded-lg border border-destructive/40 bg-card p-4"
        >
          <span>Couldn’t load review groups.</span>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void activeQueue.refetch()}
          >
            Retry
          </Button>
        </div>
      </div>
    );
  }

  if (items.length === 0) {
    return (
      <>
        {personChip && (
          <div className="flex items-baseline gap-3 mb-2">{personChip}</div>
        )}
        <EmptyState
          title="All caught up"
          hint={
            processingActive
              ? "New face groups will appear as videos finish."
              : "No face groups left to review."
          }
        />
        {toast && (
          <Toast
            message={toast.message}
            onUndo={undoToast}
            onDismiss={() => setToast(null)}
          />
        )}
      </>
    );
  }

  const quickBtn =
    "px-3 py-1.5 text-sm bg-card rounded-md border border-border " +
    "hover:ring-1 hover:ring-ring disabled:opacity-40";

  // Quick actions, stacked full-width for the sticky sidebar.
  const quickActions = (
    <div className="flex flex-col gap-2">
      {lastNamed && (
        <button
          type="button"
          className={`${quickBtn} w-full text-left`}
          disabled={busy}
          onClick={sameAsLast}
        >
          Same as "{lastNamed.name}" <span className="opacity-50">(P)</span>
        </button>
      )}
      <button
        type="button"
        className={`${quickBtn} w-full text-left`}
        disabled={busy}
        onClick={skip}
      >
        Skip <span className="opacity-50">(S)</span>
      </button>
      <button
        type="button"
        className={`${quickBtn} w-full text-left`}
        disabled={busy}
        onClick={() => current && napMut.mutate({ version: current.version })}
      >
        Not a person <span className="opacity-50">(X)</span>
      </button>
    </div>
  );

  return (
    <div data-testid="review" className="space-y-4">
      {!expanded ? (
        /* --- Landing: a scannable grid of every untagged group's hero. --- */
        <>
          <div className="flex flex-wrap items-baseline justify-between gap-3">
            <div className="flex items-baseline gap-3">
              <h1 className="font-display text-xl font-bold tracking-tight">
                Review identities
              </h1>
              {personChip}
            </div>
            <div className="flex flex-wrap items-center gap-3">
              {personId == null && items.length > 0 && (
                <div className="flex items-center gap-1">
                  <Button
                    variant={reviewSort === "largest" ? "secondary" : "ghost"}
                    size="sm"
                    aria-pressed={reviewSort === "largest"}
                    onClick={() => setReviewSort("largest")}
                  >
                    Largest
                  </Button>
                  <Button
                    variant={reviewSort === "match" ? "secondary" : "ghost"}
                    size="sm"
                    aria-pressed={reviewSort === "match"}
                    onClick={() => setReviewSort("match")}
                  >
                    Best match
                  </Button>
                </div>
              )}
              <span className="text-meta">
                {total} group{total === 1 ? "" : "s"} to review
              </span>
            </div>
          </div>

          {personId == null &&
            (reviewSort === "largest" && matchQueue.isError ? (
              <div
                role="alert"
                className="flex flex-wrap items-center gap-3 rounded-lg border border-destructive/40 bg-card p-3 text-sm"
              >
                <span>Fast Confirm is temporarily unavailable.</span>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => void matchQueue.refetch()}
                >
                  Retry
                </Button>
              </div>
            ) : (
              <FastMatchLane
                items={similarItems}
                onConfirm={(item) => fastMut.mutateAsync(item)}
                onOpen={openFastGroup}
              />
            ))}

          <ReviewGroupGrid
            key={queueIdentity}
            items={gridItems}
            onOpen={openGroup}
            disabled={busy}
            selectable={personId != null}
            selectedIds={selectedGroups}
            onToggleSelect={toggleGroup}
            hasMore={activeQueue.hasNextPage}
            loadingMore={activeQueue.isFetchingNextPage}
            loadError={activeQueue.isFetchNextPageError}
            onLoadMore={loadMore}
          />

          {gridItems.length === 0 && activeQueue.hasNextPage && (
            <Button
              type="button"
              variant="outline"
              onClick={loadMore}
              disabled={activeQueue.isFetchingNextPage}
            >
              {activeQueue.isFetchingNextPage
                ? "Loading more groups…"
                : "Load more groups"}
            </Button>
          )}

          {/* Person-filter bulk-name bar: pick the groups that really are this
              person and confirm them all at once. */}
          {personId != null && items.length > 0 && (
            <div
              data-testid="bulk-name-bar"
              className="sticky bottom-4 z-20 flex flex-wrap items-center gap-3 rounded-lg border bg-card/95 px-4 py-3 shadow-lg backdrop-blur"
            >
              <span className="text-sm">
                {selectedGroupItems.length > 0
                  ? `${selectedGroupItems.length} group${selectedGroupItems.length === 1 ? "" : "s"} selected`
                  : `Select the groups that are ${personName ?? "this person"}.`}
              </span>
              {selectingAll && <span role="status">Loading all groups…</span>}
              {selectAllError && (
                <div role="alert" className="text-sm text-destructive">
                  Couldn’t select all groups.{" "}
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => void selectAllGroups()}
                    disabled={busy}
                  >
                    Retry
                  </Button>
                </div>
              )}
              <div className="ml-auto flex items-center gap-2">
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => void selectAllGroups()}
                  disabled={busy}
                >
                  Select all
                </Button>
                {selectedGroupItems.length > 0 && (
                  <Button
                    variant="ghost"
                    size="sm"
                    onClick={clearGroups}
                    disabled={busy}
                  >
                    Clear
                  </Button>
                )}
                {selectedGroupItems.length > 0 && personName && (
                  <Button size="sm" onClick={bulkName} disabled={busy}>
                    Name {selectedGroupItems.length} as {personName}
                  </Button>
                )}
              </div>
            </div>
          )}
        </>
      ) : (
        current && (
          /* --- Expanded (level 2): paginated faces + videos on the left, with the
             naming actions in a sticky panel on the right. --- */
          <div className="space-y-4">
            <div className="flex items-center justify-between gap-3">
              <Button
                variant="ghost"
                size="sm"
                onClick={collapse}
                disabled={busy}
              >
                ‹ Back
              </Button>
              <ReviewNav
                position={safePointer + 1}
                total={total}
                canPrev={safePointer > 0}
                canNext={
                  safePointer < items.length - 1 || activeQueue.hasNextPage
                }
                onPrev={goPrev}
                onNext={goNext}
                skipped={skippedItems}
                onJump={openGroup}
                disabled={busy || activeQueue.isFetchingNextPage}
              />
            </div>

            {activeQueue.isFetchNextPageError && (
              <div role="alert">
                <span>Couldn’t load more groups.</span>{" "}
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={goNext}
                  disabled={activeQueue.isFetchingNextPage}
                >
                  Retry
                </Button>
              </div>
            )}

            <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_clamp(260px,24vw,340px)]">
              {/* Main column: face grid + "Seen in" videos, each paginated. */}
              <div className="min-w-0 space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <ReviewToolbar
                    selectedCount={selected.size}
                    total={faces.length}
                    onSelectAll={selectAll}
                    onDeselectAll={deselectAll}
                    onInvert={invert}
                    disabled={busy}
                  />
                  <ImageSizeSlider
                    value={tile}
                    onChange={setTile}
                    min={48}
                    max={160}
                  />
                </div>

                <FaceGrid
                  faces={facesOnPage}
                  selected={selected}
                  onToggle={toggle}
                  tileMin={tile}
                />
                <Pagination
                  page={safeFacesPage}
                  pages={facesPages}
                  onPageChange={setFacesPage}
                  label="faces pagination"
                />

                {seenIn.length > 0 && (
                  <section data-testid="seen-in" className="space-y-3">
                    <p className="text-eyebrow">
                      Seen in {seenIn.length} video
                      {seenIn.length === 1 ? "" : "s"}
                    </p>
                    <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
                      {videosOnPage.map((v) => (
                        <VideoCard key={v.id} card={v} />
                      ))}
                    </div>
                    <Pagination
                      page={safeVideosPage}
                      pages={videosPages}
                      onPageChange={setVideosPage}
                      label="videos pagination"
                    />
                  </section>
                )}
              </div>

              {/* Sticky actions panel: suggestions, name/merge, and quick actions. */}
              <aside
                data-testid="review-actions"
                className="space-y-3 lg:sticky lg:top-20 lg:self-start"
              >
                {(current.suggestions ?? []).length > 0 && (
                  <div className="space-y-2" data-testid="suggestion-row">
                    <p className="text-eyebrow">Suggestions</p>
                    <div className="flex flex-wrap gap-2">
                      {(current.suggestions ?? []).map((sg) => (
                        <button
                          key={sg.person_id}
                          type="button"
                          data-testid="suggestion-chip"
                          className={`${quickBtn} flex flex-col items-start gap-1`}
                          disabled={busy}
                          onClick={() => namePick({ person_id: sg.person_id })}
                        >
                          <span className="font-semibold">{sg.name}</span>
                          <SuggestionEvidence suggestion={sg} compact />
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <div className="border border-border rounded-[10px] p-3 bg-card">
                  <NameCombobox
                    ref={comboRef}
                    people={people?.items ?? []}
                    selectedCount={selected.size}
                    disabled={busy}
                    onPick={namePick}
                  />
                </div>

                {quickActions}
              </aside>
            </div>
          </div>
        )
      )}

      {toast && (
        <Toast
          message={toast.message}
          onUndo={undoToast}
          onDismiss={() => setToast(null)}
        />
      )}
    </div>
  );
}
