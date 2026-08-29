import { Check, ScanFace } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import type { ClusterReviewItem } from "../../lib/api/models";
import { artifactUrl } from "../../lib/format";
import { mostLikelySimilar } from "../../lib/reviewSort";

export function FastMatchLane({
  items,
  onConfirm,
  onOpen,
}: {
  items: ClusterReviewItem[];
  onConfirm: (item: ClusterReviewItem) => Promise<unknown>;
  onOpen: (clusterId: number) => void;
}) {
  const matches = mostLikelySimilar(items);
  const [pendingId, setPendingId] = useState<number | null>(null);
  if (matches.length === 0) return null;

  async function confirm(item: ClusterReviewItem) {
    setPendingId(item.cluster_id);
    try {
      await onConfirm(item);
    } finally {
      setPendingId(null);
    }
  }

  return (
    <section aria-labelledby="fast-match-heading" className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <p className="text-eyebrow mb-1">Fast confirm</p>
          <h2 id="fast-match-heading" className="text-lg font-bold">
            Likely matches
          </h2>
        </div>
        <p className="text-sm text-muted-foreground">
          Confirm one group at a time. Open evidence whenever you are unsure.
        </p>
      </div>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {matches.map((item) => {
          const suggestion = item.suggestions?.[0];
          if (!suggestion) return null;
          const image = artifactUrl(
            "crops",
            item.hero_sha ?? item.sample_crops[0] ?? null,
          );
          const pending = pendingId === item.cluster_id;
          return (
            <article
              key={item.cluster_id}
              data-testid="fast-match-card"
              className="overflow-hidden rounded-2xl border border-primary/25 bg-card"
            >
              <button
                type="button"
                className="flex w-full items-center gap-3 p-3 text-left hover:bg-muted/40"
                onClick={() => onOpen(item.cluster_id)}
                aria-label={`Open evidence for ${suggestion.name}`}
              >
                <div className="size-16 shrink-0 overflow-hidden rounded-xl bg-black/40">
                  {image && (
                    <img
                      src={image}
                      alt=""
                      className="size-full object-cover"
                    />
                  )}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="text-xs font-bold uppercase tracking-wide text-primary">
                    {suggestion.confidence === "strong"
                      ? "Very likely"
                      : "Likely"}
                  </p>
                  <p className="truncate text-base font-bold">
                    {suggestion.name}
                  </p>
                  <p className="text-sm text-muted-foreground">
                    {item.faces} face{item.faces === 1 ? "" : "s"} ·{" "}
                    {item.videos} video{item.videos === 1 ? "" : "s"}
                  </p>
                </div>
              </button>
              <div className="flex gap-2 border-t border-border p-2">
                <Button
                  type="button"
                  size="sm"
                  className="flex-1"
                  disabled={pending}
                  aria-label={`Confirm ${suggestion.name} for group ${item.cluster_id}`}
                  onClick={() => void confirm(item)}
                >
                  <Check aria-hidden="true" />
                  {pending ? "Confirming…" : `Confirm ${suggestion.name}`}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  aria-label={`Review evidence for ${suggestion.name}`}
                  onClick={() => onOpen(item.cluster_id)}
                >
                  <ScanFace aria-hidden="true" /> Evidence
                </Button>
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
