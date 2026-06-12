import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ApiError, fetchClusterFaces, fetchClusterHero, fetchReviewQueue,
  nameCluster, notAPerson, qkReview, undoAction,
} from "../lib/api/client";
import { peopleKeys, usePeople } from "../hooks/queries/people";
import type { NameComboboxHandle, NamePick } from "../components/NameCombobox";
import { NameCombobox } from "../components/NameCombobox";
import { FaceGrid } from "../components/FaceGrid";
import { HeroCard } from "../components/HeroCard";
import { HeroFilmstrip } from "../components/HeroFilmstrip";
import { ImageSizeSlider } from "../components/ImageSizeSlider";
import { useTileSize } from "../hooks/useTileSize";
import { ReviewToolbar } from "../components/ReviewToolbar";
import { ReviewNav, type SkippedItem } from "../components/ReviewNav";
import { Toast } from "../components/Toast";
import { EmptyState } from "../components/EmptyState";
import { Button } from "@/components/ui/button";
import type { ClusterReviewItem } from "../lib/api/models";

type ToastState = { message: string; token?: string };
type LastNamed = { id: number; name: string };

export function Review() {
  const qc = useQueryClient();
  const [toast, setToast] = useState<ToastState | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  /** Landing ⇄ expanded toggle for the current group. */
  const [expanded, setExpanded] = useState(false);
  /** Client-side cursor over the loaded queue (prev/next/skip move this). */
  const [pointer, setPointer] = useState(0);
  /** Cluster ids the user skipped this session (client-side only). */
  const [skipSet, setSkipSet] = useState<Set<number>>(new Set());
  /** Last person named/merged this session — powers the "Same as" quick action. */
  const [lastNamed, setLastNamed] = useState<LastNamed | null>(null);
  const comboRef = useRef<NameComboboxHandle>(null);
  /** Face-tile min width (px), user-adjustable + persisted. */
  const [tile, setTile] = useTileSize("review-tile", 72);

  // --- Queue: load the WHOLE backlog via the cursor so prev/next/skip is local.
  const queueQ = useInfiniteQuery({
    queryKey: qkReview.queue,
    queryFn: ({ pageParam }) => fetchReviewQueue(pageParam),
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

  // Clamp the pointer whenever the queue shrinks (server actions remove items)
  // — render-phase adjustment, not an effect.
  const safePointer = items.length === 0 ? 0 : Math.min(pointer, items.length - 1);
  if (pointer !== safePointer) setPointer(safePointer);

  const current = items[safePointer] ?? null;
  const cid = current?.cluster_id ?? 0;

  // When the current cluster changes (action advances the queue, prev/next,
  // skip, or filmstrip jump), drop back to the landing — render-phase
  // adjustment keyed on the cid, same pattern as the pointer clamp above.
  const cidRef = useRef(cid);
  if (cidRef.current !== cid) {
    cidRef.current = cid;
    if (expanded) setExpanded(false);
  }

  const { data: people } = usePeople();

  // --- Lazy hero: queue rows whose hero_sha is null get a server-computed one.
  const heroQ = useQuery({
    queryKey: ["cluster-hero", cid] as const,
    queryFn: () => fetchClusterHero(cid),
    enabled: !!current && current.hero_sha == null,
    staleTime: Infinity,
  });
  const heroSha = current?.hero_sha ?? heroQ.data?.hero_sha ?? null;

  // --- Faces: load ALL faces of the current cluster (page through the cursor)
  // so the rendered set matches the header count (fixes the silent 50-cap).
  // Only while expanded — landing never pays the load-all-faces cost.
  const facesQ = useInfiniteQuery({
    queryKey: qkReview.clusterFaces(cid),
    queryFn: ({ pageParam }) => fetchClusterFaces(cid, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor,
    enabled: !!current && expanded,
  });
  const facesHasNext = facesQ.hasNextPage;
  const facesFetchingNext = facesQ.isFetchingNextPage;
  const facesFetchNext = facesQ.fetchNextPage;
  useEffect(() => {
    if (current && expanded && facesHasNext && !facesFetchingNext) void facesFetchNext();
  }, [current, expanded, facesHasNext, facesFetchingNext, facesFetchNext]);

  const faces = useMemo(
    () => facesQ.data?.pages.flatMap((p) => p.faces) ?? [],
    [facesQ.data],
  );
  const facesLoaded = !!facesQ.data && !facesHasNext;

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
  // shortcuts keep working on the landing.
  useEffect(() => {
    if (current && expanded) comboRef.current?.focus();
  }, [current, expanded]);

  // --- Selection helpers ----------------------------------------------------
  const toggle = useCallback((id: number) => {
    setSelected((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id); else n.add(id);
      return n;
    });
  }, []);
  const selectAll = useCallback(() => setSelected(new Set(faces.map((f) => f.id))), [faces]);
  const deselectAll = useCallback(() => setSelected(new Set()), []);
  const invert = useCallback(() => {
    setSelected((s) => new Set(faces.filter((f) => !s.has(f.id)).map((f) => f.id)));
  }, [faces]);

  // --- Queue mutations ------------------------------------------------------
  function reloadAfterAction() {
    // The acted-on cluster is removed server-side; refetch the queue. The
    // pointer stays put, so it now points at the next cluster in line.
    selKeyRef.current = "";
    void qc.invalidateQueries({ queryKey: qkReview.queue });
    void qc.invalidateQueries({ queryKey: peopleKeys.list });
    void qc.invalidateQueries({ queryKey: qkReview.clusterFaces(cid) });
  }

  function onActionError(e: unknown) {
    if (e instanceof ApiError && e.code === "cluster_superseded") {
      setToast({ message: "This group changed — reloaded." });
      reloadAfterAction();
    } else {
      setToast({ message: e instanceof Error ? e.message : "Action failed." });
    }
  }

  const nameMut = useMutation({
    // Pass face_ids only when faces are actually loaded (expanded); the backend
    // treats a missing face_ids as "the whole cluster", which is exactly what we
    // want when naming straight from the landing.
    mutationFn: (pick: NamePick) =>
      nameCluster(cid, current!.version,
        expanded && facesLoaded ? { ...pick, face_ids: [...selected] } : pick),
    onSuccess: (r, pick) => {
      setToast({ message: "Named.", token: r.undo_token });
      // Remember who we just named for the "Same as" quick action.
      if ("person_id" in pick) {
        const p = people?.items.find((pp) => pp.id === pick.person_id);
        if (p) setLastNamed({ id: p.id, name: p.name });
      } else if ("name" in pick) {
        setLastNamed({ id: r.person_id, name: pick.name });
      }
      reloadAfterAction();
    },
    onError: onActionError,
  });

  const napMut = useMutation({
    mutationFn: () => notAPerson(cid, current!.version),
    onSuccess: (r) => { setToast({ message: "Marked not a person.", token: r.undo_token }); reloadAfterAction(); },
    onError: onActionError,
  });

  const undoMut = useMutation({
    mutationFn: (token: string) => undoAction(token),
    onSuccess: () => { setToast(null); reloadAfterAction(); },
    onError: onActionError,
  });

  const busy = nameMut.isPending || napMut.isPending || undoMut.isPending;

  // --- Navigation (client-side) ---------------------------------------------
  const goPrev = useCallback(() => setPointer((p) => Math.max(0, p - 1)), []);
  const goNext = useCallback(
    () => setPointer((p) => Math.min(items.length - 1, p + 1)),
    [items.length],
  );
  const skip = useCallback(() => {
    if (!current) return;
    setSkipSet((s) => new Set(s).add(current.cluster_id));
    setPointer((p) => Math.min(items.length - 1, p + 1));
  }, [current, items.length]);
  const jumpTo = useCallback((clusterId: number) => {
    const idx = items.findIndex((it) => it.cluster_id === clusterId);
    if (idx >= 0) {
      setSkipSet((s) => { const n = new Set(s); n.delete(clusterId); return n; });
      setPointer(idx);
    }
  }, [items]);

  const sameAsLast = useCallback(() => {
    if (!current || !lastNamed) return;
    nameMut.mutate({ person_id: lastNamed.id });
  }, [current, lastNamed, nameMut]);

  const expand = useCallback(() => setExpanded(true), []);
  const collapse = useCallback(() => setExpanded(false), []);

  // Skipped list for the nav menu (1-based position within the loaded queue).
  const skippedItems: SkippedItem[] = useMemo(
    () => items
      .map((it, i) => ({ it, i }))
      .filter(({ it }) => skipSet.has(it.cluster_id))
      .map(({ it, i }) => ({ cluster_id: it.cluster_id, position: i + 1, size: it.size })),
    [items, skipSet],
  );

  // The next up-to-5 groups, mapped for the filmstrip.
  const filmstrip = useMemo(
    () => items.slice(safePointer + 1, safePointer + 6).map((it) => ({
      cluster_id: it.cluster_id, hero_sha: it.hero_sha, sample: it.sample_crops[0] ?? null,
    })),
    [items, safePointer],
  );
  const filmstripOverflow = Math.max(0, items.length - safePointer - 6);

  // --- Keyboard shortcuts ---------------------------------------------------
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (!current || busy) return;
      // Don't hijack typing in the combobox (it handles its own keys) — except
      // Escape, which always collapses the expanded view.
      const t = e.target as HTMLElement | null;
      const typing = t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable);
      if (e.key === "Escape") { e.preventDefault(); collapse(); return; }
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "ArrowLeft") { e.preventDefault(); goPrev(); return; }
      if (e.key === "ArrowRight") { e.preventDefault(); goNext(); return; }
      if (typing) return; // letter / Enter shortcuts only when not typing
      if (e.key === "Enter") { if (!expanded) { e.preventDefault(); expand(); } return; }
      const k = e.key.toLowerCase();
      if (k === "a") { if (expanded) { e.preventDefault(); selectAll(); } }
      else if (k === "s") { e.preventDefault(); skip(); }
      else if (k === "x") { e.preventDefault(); napMut.mutate(); }
      else if (k === "p" && lastNamed) { e.preventDefault(); sameAsLast(); }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [current, busy, expanded, expand, collapse, goPrev, goNext, selectAll, skip, napMut, lastNamed, sameAsLast]);

  // --- Render ---------------------------------------------------------------
  if (queueQ.isLoading) return <div className="opacity-60">Loading…</div>;

  if (!current) {
    return (
      <>
        <EmptyState title="All caught up" hint="No face groups left to review." />
        {toast && <Toast message={toast.message}
          onUndo={toast.token ? () => undoMut.mutate(toast.token!) : undefined}
          onDismiss={() => setToast(null)} />}
      </>
    );
  }

  const quickBtn =
    "px-3 py-1.5 text-sm bg-card rounded-md border border-border " +
    "hover:ring-1 hover:ring-ring disabled:opacity-40";

  // Quick-action row shared by both states (the primary "Review & name" button
  // only appears on the landing, where it's the expand affordance).
  const quickActions = (
    <div className="flex flex-wrap items-center gap-3">
      {!expanded && (
        <button type="button"
          className="px-3 py-1.5 text-sm rounded bg-brand text-black font-medium hover:brightness-110 disabled:opacity-40"
          disabled={busy} onClick={expand}>
          Review &amp; name <span className="opacity-60">⏎</span>
        </button>
      )}
      {lastNamed && (
        <button type="button" className={quickBtn} disabled={busy} onClick={sameAsLast}>
          Same as "{lastNamed.name}" <span className="opacity-50">(P)</span>
        </button>
      )}
      <button type="button" className={quickBtn} disabled={busy} onClick={skip}>
        Skip <span className="opacity-50">(S)</span>
      </button>
      <button type="button" className={quickBtn} disabled={busy} onClick={() => napMut.mutate()}>
        Not a person <span className="opacity-50">(X)</span>
      </button>
    </div>
  );

  return (
    <div data-testid="review" className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <h1 className="text-xl font-bold">Who is this?</h1>
        <ReviewNav
          position={safePointer + 1}
          total={total}
          canPrev={safePointer > 0}
          canNext={safePointer < items.length - 1}
          onPrev={goPrev}
          onNext={goNext}
          skipped={skippedItems}
          onJump={jumpTo}
          disabled={busy}
        />
      </div>

      {!expanded ? (
        /* --- Landing: hero portrait + quick actions + upcoming filmstrip. --- */
        <div className="space-y-5">
          <HeroCard
            heroSha={heroSha}
            fallbackSha={current.sample_crops[0] ?? null}
            faces={current.size}
            videos={current.videos}
            onExpand={expand}
            disabled={busy}
          />
          <div className="flex justify-center">{quickActions}</div>
          <HeroFilmstrip
            items={filmstrip}
            overflow={filmstripOverflow}
            onJump={jumpTo}
            disabled={busy}
          />
        </div>
      ) : (
        /* --- Expanded: today's full review screen. --- */
        <div className="space-y-4">
          <Button variant="ghost" size="sm" onClick={collapse} disabled={busy}>
            ‹ Back
          </Button>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <ReviewToolbar
              selectedCount={selected.size}
              total={faces.length}
              onSelectAll={selectAll}
              onDeselectAll={deselectAll}
              onInvert={invert}
              disabled={busy}
            />
            <ImageSizeSlider value={tile} onChange={setTile} min={48} max={160} />
          </div>

          <FaceGrid faces={faces} selected={selected} onToggle={toggle} tileMin={tile} />

          {/* Hero: Name ⇄ Merge combobox on its own boxed row (kept at a readable
              width — a full-page-wide text input would be awkward). */}
          <div className="border border-border rounded-lg p-3 bg-card/40 max-w-2xl">
            <NameCombobox
              ref={comboRef}
              people={people?.items ?? []}
              selectedCount={selected.size}
              disabled={busy}
              onPick={(pick) => nameMut.mutate(pick)}
            />
          </div>

          {quickActions}
        </div>
      )}

      {toast && <Toast message={toast.message}
        onUndo={toast.token ? () => undoMut.mutate(toast.token!) : undefined}
        onDismiss={() => setToast(null)} />}
    </div>
  );
}
