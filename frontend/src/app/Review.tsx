import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ApiError } from "../lib/api/client";
import { usePeople } from "../hooks/queries/people";
import {
  useClusterFaces, useInvalidateReview, useNameCluster,
  useNotAPerson, useReviewQueue, useUndoAction,
} from "../hooks/queries/review";
import type { NameComboboxHandle, NamePick } from "../components/NameCombobox";
import { NameCombobox } from "../components/NameCombobox";
import { FaceGrid } from "../components/FaceGrid";
import { ReviewGroupGrid } from "../components/ReviewGroupGrid";
import { ImageSizeSlider } from "../components/ImageSizeSlider";
import { useTileSize } from "../hooks/useTileSize";
import { ReviewToolbar } from "../components/ReviewToolbar";
import { ReviewNav, type SkippedItem } from "../components/ReviewNav";
import { Toast } from "../components/Toast";
import { EmptyState } from "../components/EmptyState";
import { Button } from "@/components/ui/button";

type ToastState = { message: string; token?: string };
type LastNamed = { id: number; name: string };

export function Review() {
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

  const [searchParams] = useSearchParams();
  const personParam = searchParams.get("person");
  const personId = personParam != null && Number.isFinite(Number(personParam))
    ? Number(personParam) : undefined;

  // --- Queue: load the WHOLE backlog so the grid shows every untagged group
  // and prev/next inside the expanded view is a local pointer move.
  const { items, total, isLoading: queueLoading } = useReviewQueue(personId);

  // Clamp the pointer whenever the queue shrinks (server actions remove items)
  // — render-phase adjustment, not an effect.
  const safePointer = items.length === 0 ? 0 : Math.min(pointer, items.length - 1);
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
    onSuccess: (r, { pick }) => {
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
    },
    onError: onActionError,
  });

  const napMut = useNotAPerson(cid, {
    onSuccess: (r) => {
      selKeyRef.current = "";
      setExpanded(false); // return to the grid; the marked group is gone from items
      setToast({ message: "Marked not a person.", token: r.undo_token });
    },
    onError: onActionError,
  });

  const undoMut = useUndoAction(cid, {
    onSuccess: () => { selKeyRef.current = ""; setToast(null); },
    onError: onActionError,
  });

  // Pass face_ids only when faces are actually loaded (expanded); the backend
  // treats a missing face_ids as "the whole cluster".
  const namePick = useCallback((pick: NamePick) => {
    if (!current) return;
    nameMut.mutate({
      pick,
      version: current.version,
      face_ids: expanded && facesLoaded ? [...selected] : undefined,
    });
  }, [current, nameMut, expanded, facesLoaded, selected]);

  const busy = nameMut.isPending || napMut.isPending || undoMut.isPending;

  // --- Navigation (client-side) ---------------------------------------------
  // prev/next are intentional moves inside the expanded view, so they advance
  // `cidRef` to the target group — keeping us expanded across the cid change
  // (the cid-change guard only collapses when the queue removes a group).
  const goPrev = useCallback(() => setPointer((p) => {
    const next = Math.max(0, p - 1);
    cidRef.current = items[next]?.cluster_id ?? cidRef.current;
    return next;
  }), [items]);
  const goNext = useCallback(() => setPointer((p) => {
    const next = Math.min(items.length - 1, p + 1);
    cidRef.current = items[next]?.cluster_id ?? cidRef.current;
    return next;
  }), [items]);
  const skip = useCallback(() => {
    if (!current) return;
    setSkipSet((s) => new Set(s).add(current.cluster_id));
    setExpanded(false);
    setPointer((p) => Math.min(items.length - 1, p + 1));
  }, [current, items.length]);

  // Open a tile: point at that cluster and expand. We advance `cidRef` in the
  // same tick so the cid-change guard above (which collapses on cid change)
  // doesn't bounce this intentional open back to the grid.
  const openGroup = useCallback((clusterId: number) => {
    const idx = items.findIndex((it) => it.cluster_id === clusterId);
    if (idx < 0) return;
    setSkipSet((s) => { const n = new Set(s); n.delete(clusterId); return n; });
    cidRef.current = clusterId;
    setPointer(idx);
    setExpanded(true);
  }, [items]);

  const sameAsLast = useCallback(() => {
    if (!current || !lastNamed) return;
    namePick({ person_id: lastNamed.id });
  }, [current, lastNamed, namePick]);

  const collapse = useCallback(() => setExpanded(false), []);

  // Skipped list for the in-review nav menu (1-based position within the queue).
  const skippedItems: SkippedItem[] = useMemo(
    () => items
      .map((it, i) => ({ it, i }))
      .filter(({ it }) => skipSet.has(it.cluster_id))
      .map(({ it, i }) => ({ cluster_id: it.cluster_id, position: i + 1, size: it.size })),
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
      const typing = t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable);
      if (e.key === "Escape") { e.preventDefault(); collapse(); return; }
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "ArrowLeft") { e.preventDefault(); goPrev(); return; }
      if (e.key === "ArrowRight") { e.preventDefault(); goNext(); return; }
      if (typing) return; // letter shortcuts only when not typing
      const k = e.key.toLowerCase();
      if (k === "a") { e.preventDefault(); selectAll(); }
      else if (k === "s") { e.preventDefault(); skip(); }
      else if (k === "x") { e.preventDefault(); napMut.mutate({ version: current.version }); }
      else if (k === "p" && lastNamed) { e.preventDefault(); sameAsLast(); }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [current, busy, expanded, collapse, goPrev, goNext, selectAll, skip, napMut, lastNamed, sameAsLast]);

  // --- Render ---------------------------------------------------------------
  if (queueLoading) return <div className="opacity-60">Loading…</div>;

  if (items.length === 0) {
    return (
      <>
        {personId != null && (
          <div className="flex items-baseline gap-3 mb-2">
            <span data-testid="review-person-filter"
              className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[13px]">
              Likely: {people?.items.find((p) => p.id === personId)?.name ?? `#${personId}`}
              <Link to="/review" aria-label="Clear person filter" className="opacity-60 hover:opacity-100">✕</Link>
            </span>
          </div>
        )}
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

  // Quick-action row, shown inside the expanded view.
  const quickActions = (
    <div className="flex flex-wrap items-center gap-3">
      {lastNamed && (
        <button type="button" className={quickBtn} disabled={busy} onClick={sameAsLast}>
          Same as "{lastNamed.name}" <span className="opacity-50">(P)</span>
        </button>
      )}
      <button type="button" className={quickBtn} disabled={busy} onClick={skip}>
        Skip <span className="opacity-50">(S)</span>
      </button>
      <button type="button" className={quickBtn} disabled={busy}
        onClick={() => current && napMut.mutate({ version: current.version })}>
        Not a person <span className="opacity-50">(X)</span>
      </button>
    </div>
  );

  return (
    <div data-testid="review" className="space-y-4">
      {!expanded ? (
        /* --- Landing: a scannable grid of every untagged group's hero. --- */
        <>
          <div className="flex items-baseline justify-between gap-3">
            <div className="flex items-baseline gap-3">
              <h1 className="font-display text-xl font-bold tracking-tight">Who is this?</h1>
              {personId != null && (
                <span data-testid="review-person-filter"
                  className="inline-flex items-center gap-1 rounded-full border border-border px-2 py-0.5 text-[13px]">
                  Likely: {people?.items.find((p) => p.id === personId)?.name ?? `#${personId}`}
                  <Link to="/review" aria-label="Clear person filter" className="opacity-60 hover:opacity-100">✕</Link>
                </span>
              )}
            </div>
            <span className="text-meta">
              {total} group{total === 1 ? "" : "s"} to review
            </span>
          </div>
          <ReviewGroupGrid items={items} onOpen={openGroup} disabled={busy} />
        </>
      ) : current && (
        /* --- Expanded: the full review screen for the opened group. --- */
        <div className="space-y-4">
          <div className="flex items-center justify-between gap-3">
            <Button variant="ghost" size="sm" onClick={collapse} disabled={busy}>
              ‹ Back
            </Button>
            <ReviewNav
              position={safePointer + 1}
              total={total}
              canPrev={safePointer > 0}
              canNext={safePointer < items.length - 1}
              onPrev={goPrev}
              onNext={goNext}
              skipped={skippedItems}
              onJump={openGroup}
              disabled={busy}
            />
          </div>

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

          {(current.suggestions ?? []).length > 0 && (
            <div className="flex flex-wrap items-center gap-2" data-testid="suggestion-row">
              <span className="text-meta">Suggestions:</span>
              {(current.suggestions ?? []).map((sg) => (
                <button
                  key={sg.person_id}
                  type="button"
                  data-testid="suggestion-chip"
                  className={quickBtn}
                  disabled={busy}
                  onClick={() => namePick({ person_id: sg.person_id })}
                >
                  {sg.name} <span className="opacity-50">· {sg.confidence}</span>
                </button>
              ))}
            </div>
          )}

          {/* Hero: Name ⇄ Merge combobox on its own boxed row (kept at a readable
              width — a full-page-wide text input would be awkward). */}
          <div className="border border-border rounded-[10px] p-3 bg-card max-w-2xl">
            <NameCombobox
              ref={comboRef}
              people={people?.items ?? []}
              selectedCount={selected.size}
              disabled={busy}
              onPick={namePick}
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
