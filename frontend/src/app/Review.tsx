import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ApiError, ejectFaces, fetchClusterFaces, fetchPeople, fetchReviewQueue,
  nameCluster, notAPerson, qk, qkReview, undoAction,
} from "../lib/api/client";
import type { NamePick } from "../components/NameCombobox";
import { NameCombobox } from "../components/NameCombobox";
import { FaceGrid } from "../components/FaceGrid";
import { Toast } from "../components/Toast";
import { EmptyState } from "../components/EmptyState";

type ToastState = { message: string; token?: string };

export function Review() {
  const qc = useQueryClient();
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [toast, setToast] = useState<ToastState | null>(null);

  const { data: queue, isLoading } = useQuery({ queryKey: qkReview.queue, queryFn: () => fetchReviewQueue() });
  const { data: people } = useQuery({ queryKey: qk.people, queryFn: fetchPeople });
  const current = queue?.items[0] ?? null;
  const cid = current?.cluster_id ?? 0;

  const { data: faceData } = useQuery({
    queryKey: qkReview.clusterFaces(cid),
    queryFn: () => fetchClusterFaces(cid),
    enabled: !!current,
  });

  function reloadQueue() {
    setSelected(new Set());
    void qc.invalidateQueries({ queryKey: qkReview.queue });
    void qc.invalidateQueries({ queryKey: qk.people });   // naming/marking changes the people list
    if (current) void qc.invalidateQueries({ queryKey: qkReview.clusterFaces(cid) });
  }

  function onActionError(e: unknown) {
    if (e instanceof ApiError && e.code === "cluster_superseded") {
      setToast({ message: "This group changed — reloaded." });
      reloadQueue();
    } else {
      setToast({ message: e instanceof Error ? e.message : "Action failed." });
    }
  }

  const nameMut = useMutation({
    mutationFn: (pick: NamePick) => nameCluster(cid, current!.version, pick),
    onSuccess: (r) => { setToast({ message: "Named.", token: r.undo_token }); reloadQueue(); },
    onError: onActionError,
  });
  const napMut = useMutation({
    mutationFn: () => notAPerson(cid, current!.version),
    onSuccess: (r) => { setToast({ message: "Marked not a person.", token: r.undo_token }); reloadQueue(); },
    onError: onActionError,
  });
  const ejectMut = useMutation({
    mutationFn: () => ejectFaces(cid, current!.version, [...selected]),
    onSuccess: (r) => { setToast({ message: `Removed ${r.ejected} face(s).`, token: r.undo_token }); reloadQueue(); },
    onError: onActionError,
  });
  const undoMut = useMutation({
    mutationFn: (token: string) => undoAction(token),
    onSuccess: () => { setToast(null); reloadQueue(); },
    onError: onActionError,
  });

  if (isLoading) return <div className="opacity-60">Loading…</div>;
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

  const faces = faceData?.faces ?? [];
  const busy = nameMut.isPending || napMut.isPending || ejectMut.isPending || undoMut.isPending;

  return (
    <div data-testid="review" className="space-y-4 max-w-4xl">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold">Who is this?</h1>
        <span className="text-sm opacity-60">{queue?.items.length} group(s) left · {current.size} faces</span>
      </div>

      <FaceGrid faces={faces} selected={selected}
        onToggle={(id) => setSelected((s) => {
          const n = new Set(s);
          if (n.has(id)) n.delete(id); else n.add(id);
          return n;
        })} />

      <div className="flex flex-wrap items-center gap-3">
        <div className="w-64">
          <NameCombobox people={people?.items ?? []} disabled={busy} onPick={(pick) => nameMut.mutate(pick)} />
        </div>
        <button type="button" disabled={busy} onClick={() => napMut.mutate()}
          className="px-3 py-1.5 text-sm bg-surface rounded border border-white/15 hover:ring-1 hover:ring-accent disabled:opacity-40">
          Not a person
        </button>
        <button type="button" disabled={busy || selected.size === 0} onClick={() => ejectMut.mutate()}
          className="px-3 py-1.5 text-sm bg-surface rounded border border-white/15 hover:ring-1 hover:ring-accent disabled:opacity-40">
          Remove {selected.size > 0 ? `${selected.size} ` : ""}selected
        </button>
      </div>

      {toast && <Toast message={toast.message}
        onUndo={toast.token ? () => undoMut.mutate(toast.token!) : undefined}
        onDismiss={() => setToast(null)} />}
    </div>
  );
}
