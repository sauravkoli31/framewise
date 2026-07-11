import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import {
  useAttachReferences,
  useCreatePersonFromReference,
  useSearch,
} from "@/hooks/queries/people";
import type { SearchClusterMatch } from "@/lib/api/models";
import { artifactUrl } from "@/lib/format";
import { useMatchReview } from "@/state/MatchReviewContext";
import { useActiveSearch } from "@/state/useActiveSearch";
import { CandidateTile } from "../CandidateTile";

// ── Tier helpers ──────────────────────────────────────────────────────────────

const TIER_LABEL: Record<string, string> = {
  strong: "Strong",
  likely: "Likely",
  possible: "Possible",
};

const TIER_ORDER = ["strong", "likely", "possible"] as const;

// ── ReviewMatchesModal ────────────────────────────────────────────────────────

export function ReviewMatchesModal() {
  const { searchId, setSearchId } = useActiveSearch();
  const { data: search } = useSearch(searchId);
  const { modalOpen, setModalOpen, personId, referenceIds } = useMatchReview();

  // Selection: Map<cluster_id, { cluster_id, version }>
  const [selectedMap, setSelectedMap] = useState<
    Map<number, { cluster_id: number; version: number }>
  >(new Map());

  // Reset selection whenever the active search changes
  // biome-ignore lint/correctness/useExhaustiveDependencies: searchId is the intentional trigger; setSelectedMap is stable
  useEffect(() => {
    setSelectedMap(new Map());
  }, [searchId]);

  // Create-mode form state
  const [name, setName] = useState("");
  const [setCover, setSetCover] = useState(true);

  const isEnrich = personId != null;
  const result = search?.result ?? null;
  // Recover the photos that drove this search from the search row itself, so the
  // confirm still works after a reload/navigation reset the in-memory context.
  const effectiveReferenceIds =
    search?.reference_ids && search.reference_ids.length > 0
      ? search.reference_ids
      : referenceIds;

  // ── Mutations ─────────────────────────────────────────────────────────────

  const createMut = useCreatePersonFromReference({
    onSuccess: () => {
      setModalOpen(false);
      setSearchId(null);
    },
    onError: () => toast.error("Couldn't save — please try again."),
  });

  const attachMut = useAttachReferences();

  // ── Derived selection arrays ───────────────────────────────────────────────

  const selectedClusterIds = [...selectedMap.values()].map((v) => v.cluster_id);
  const selectedVersions = [...selectedMap.values()].map((v) => v.version);

  // ── Toggle a cluster tile ─────────────────────────────────────────────────

  const toggleCluster = (c: SearchClusterMatch) => {
    setSelectedMap((prev) => {
      const next = new Map(prev);
      if (next.has(c.cluster_id)) {
        next.delete(c.cluster_id);
      } else {
        next.set(c.cluster_id, {
          cluster_id: c.cluster_id,
          version: c.version,
        });
      }
      return next;
    });
  };

  // ── Confirm handler ───────────────────────────────────────────────────────

  const handleConfirm = () => {
    if (isEnrich && personId != null) {
      attachMut.mutate(
        {
          personId,
          reference_ids: effectiveReferenceIds,
          cluster_ids: selectedClusterIds,
          versions: selectedVersions,
          set_cover: setCover,
        },
        {
          onSuccess: () => {
            setModalOpen(false);
            setSearchId(null);
          },
          onError: () => toast.error("Couldn't save — please try again."),
        },
      );
    } else {
      createMut.mutate({
        name: name.trim(),
        reference_ids: effectiveReferenceIds,
        cluster_ids: selectedClusterIds,
        versions: selectedVersions,
        set_cover: setCover,
      });
    }
  };

  // ── Grouped clusters ──────────────────────────────────────────────────────

  const clustersByTier = TIER_ORDER.map((tier) => ({
    tier,
    clusters: (result?.clusters ?? []).filter((c) => c.tier === tier),
  })).filter((g) => g.clusters.length > 0);

  // ── Dialog title ──────────────────────────────────────────────────────────

  const dialogTitle = isEnrich
    ? "Tag this person"
    : "Add person from these photos";

  // ── Confirm button disabled logic ─────────────────────────────────────────

  const confirmDisabled =
    effectiveReferenceIds.length === 0 ||
    (!isEnrich && name.trim() === "") ||
    createMut.isPending ||
    attachMut.isPending;

  const confirmLabel = isEnrich
    ? "Tag person"
    : `Create ${name.trim() || "person"}`;

  return (
    <Dialog open={modalOpen} onOpenChange={setModalOpen}>
      <DialogContent className="flex h-[92vh] w-[95vw] max-w-[1600px] flex-col overflow-hidden sm:max-w-[1600px]">
        <DialogHeader className="shrink-0">
          <DialogTitle>{dialogTitle}</DialogTitle>
        </DialogHeader>

        {!result ? (
          <div className="flex-1 py-8 text-center text-sm text-muted-foreground">
            Loading…
          </div>
        ) : (
          <div className="grid min-h-0 flex-1 gap-6 overflow-y-auto pr-1 md:grid-cols-[2fr_1fr]">
            {/* LEFT — Detected faces */}
            <section>
              <h3 className="mb-1 text-sm font-semibold">Detected faces</h3>
              <p className="mb-4 text-xs text-muted-foreground">
                Select the face groups that are this person
              </p>

              {clustersByTier.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  No new face groups to tag — we'll still link the videos.
                </p>
              ) : (
                <div className="space-y-4">
                  {clustersByTier.map(({ tier, clusters }) => (
                    <div key={tier}>
                      <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                        {TIER_LABEL[tier] ?? tier}
                      </p>
                      <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
                        {clusters.map((c) => (
                          <CandidateTile
                            key={c.cluster_id}
                            imgSha={c.hero_sha ?? c.sample_crops[0] ?? ""}
                            kind={c.hero_sha ? "hero_crops" : "crops"}
                            count={c.video_count}
                            countNoun="video"
                            selected={selectedMap.has(c.cluster_id)}
                            onToggle={() => toggleCluster(c)}
                            label={TIER_LABEL[c.tier] ?? c.tier}
                          />
                        ))}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {result.counts.clusters_truncated && (
                <p className="mt-2 text-xs text-muted-foreground">
                  Some face groups are not shown — only the top matches are
                  displayed.
                </p>
              )}
            </section>

            {/* RIGHT — Videos */}
            <section>
              <h3 className="mb-1 text-sm font-semibold">Videos</h3>
              <p className="mb-1 text-xs text-muted-foreground">
                Videos where this person likely appears
              </p>
              <p className="mb-3 text-xs text-muted-foreground/70">
                Preview — tagging the face groups links these.
              </p>

              {result.videos.length === 0 ? (
                <p className="text-sm text-muted-foreground">
                  No videos found.
                </p>
              ) : (
                <ul className="space-y-2">
                  {result.videos.map((v) => {
                    const thumb = artifactUrl("thumbnails", v.thumbnail_sha);
                    return (
                      <li
                        key={v.video_id}
                        data-testid="match-video-card"
                        className="flex items-center gap-3 rounded-md border bg-card p-2"
                      >
                        {thumb ? (
                          <img
                            src={thumb}
                            alt={v.filename}
                            className="h-12 w-20 shrink-0 rounded object-cover"
                          />
                        ) : (
                          <div className="h-12 w-20 shrink-0 rounded bg-muted" />
                        )}
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-xs font-medium">
                            {v.filename}
                          </p>
                          <Badge
                            variant="secondary"
                            className="mt-1 text-[11px]"
                          >
                            {TIER_LABEL[v.tier] ?? v.tier}
                          </Badge>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}

              {result.counts.videos_truncated && (
                <p className="mt-2 text-xs text-muted-foreground">
                  More videos matched — only the top results are shown.
                </p>
              )}
            </section>
          </div>
        )}

        {/* FOOTER */}
        <div className="mt-4 shrink-0 space-y-3 border-t pt-4">
          {!isEnrich && (
            <div className="flex items-center gap-3">
              <label
                htmlFor="review-modal-name"
                className="shrink-0 text-sm font-medium"
              >
                Name
              </label>
              <Input
                id="review-modal-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Enter a name"
                className="max-w-xs"
              />
            </div>
          )}

          <label className="flex cursor-pointer items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={setCover}
              onChange={(e) => setSetCover(e.target.checked)}
              className="rounded border-input"
            />
            Set as cover photo
          </label>

          <div className="flex justify-end">
            <Button
              type="button"
              data-testid="confirm-match"
              disabled={confirmDisabled}
              onClick={handleConfirm}
            >
              {confirmLabel}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
