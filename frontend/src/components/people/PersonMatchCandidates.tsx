import { useState } from "react";
import { Button } from "@/components/ui/button";
import { useBulkAssign, useReviewQueue } from "../../hooks/queries/review";
import type { ClusterReviewItem } from "../../lib/api/models";
import { ReviewGroupGrid } from "../ReviewGroupGrid";

export interface PersonMatchCandidatesProps {
  personId: number;
  personName: string;
}

export function PersonMatchCandidates({
  personId,
  personName,
}: PersonMatchCandidatesProps) {
  const q = useReviewQueue(personId);
  const candidates: ClusterReviewItem[] = q.items;

  const [selected, setSelected] = useState<Set<number>>(new Set());

  const toggle = (clusterId: number) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(clusterId)) {
        next.delete(clusterId);
      } else {
        next.add(clusterId);
      }
      return next;
    });
  };

  const bulk = useBulkAssign({
    onSuccess: () => {
      setSelected(new Set());
    },
    onError: () => {
      /* no-op; TODO: surface toast */
    },
  });

  if (q.isLoading) {
    return (
      <p className="text-sm text-muted-foreground">
        Looking for likely matches…
      </p>
    );
  }

  if (candidates.length === 0) {
    return (
      <div
        data-testid="candidates-empty"
        className="text-center py-10 text-muted-foreground space-y-1"
      >
        <p className="text-base">No likely matches found in your videos yet.</p>
        <p className="text-sm">
          Add a photo (right) to search, or check back as more videos are
          scanned.
        </p>
      </div>
    );
  }

  const handleConfirm = () => {
    const clusterIds: number[] = [];
    const versions: number[] = [];
    for (const c of candidates) {
      if (selected.has(c.cluster_id)) {
        clusterIds.push(c.cluster_id);
        versions.push(c.version);
      }
    }
    bulk.mutate({ clusterIds, versions, personId });
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h2 className="text-lg font-semibold">
          Likely matches for {personName}
          <span className="ml-2 text-sm font-normal text-muted-foreground">
            ({candidates.length})
          </span>
        </h2>
      </div>

      <ReviewGroupGrid
        items={candidates}
        selectable
        selectedIds={selected}
        onToggleSelect={toggle}
        onOpen={toggle}
      />

      <div className="flex justify-end pt-2">
        <Button
          type="button"
          data-testid="confirm-matches"
          disabled={selected.size === 0 || bulk.isPending}
          onClick={handleConfirm}
        >
          Confirm {selected.size} as {personName}
        </Button>
      </div>
    </div>
  );
}
