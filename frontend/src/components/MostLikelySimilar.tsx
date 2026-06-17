import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import type { ClusterReviewItem } from "../lib/api/models";
import { artifactUrl } from "../lib/format";

/**
 * "Most likely similar" band (Review landing, behind a toggle): the unreviewed
 * groups that strongly match someone already named. Each card shows the group's
 * face and a one-click confirm into the suggested person. Clicking the face
 * opens the group for a closer look. Items are pre-filtered by `mostLikelySimilar`.
 */
export function MostLikelySimilar({
  items,
  onConfirm,
  onOpen,
  disabled,
}: {
  items: ClusterReviewItem[];
  onConfirm: (item: ClusterReviewItem) => void;
  onOpen: (clusterId: number) => void;
  disabled?: boolean;
}) {
  if (items.length === 0) return null;
  return (
    <section
      data-testid="most-likely-similar"
      className="space-y-3 rounded-lg border bg-card/60 p-4"
    >
      <div className="space-y-0.5">
        <p className="text-eyebrow">Most likely similar</p>
        <p className="text-meta">
          Groups that strongly match someone you've already named.
        </p>
      </div>
      <div className="grid gap-3 [grid-template-columns:repeat(auto-fill,minmax(150px,1fr))]">
        {items.map((it) => {
          const sg = it.suggestions?.[0];
          if (!sg) return null;
          const src =
            artifactUrl("hero_crops", it.hero_sha) ??
            artifactUrl("crops", it.sample_crops[0] ?? null);
          return (
            <div
              key={it.cluster_id}
              className="overflow-hidden rounded-lg border bg-card"
            >
              <button
                type="button"
                data-testid="similar-open"
                onClick={() => onOpen(it.cluster_id)}
                disabled={disabled}
                aria-label={`Open group likely ${sg.name}`}
                className="group relative block w-full overflow-hidden focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
              >
                {src ? (
                  <img
                    src={src}
                    alt=""
                    className="aspect-square w-full object-cover"
                  />
                ) : (
                  <div className="aspect-square w-full bg-muted" />
                )}
                <Badge
                  variant="secondary"
                  className="pointer-events-none absolute left-1 top-1 text-[13px]"
                >
                  Likely {sg.name}
                </Badge>
              </button>
              <div className="p-2">
                <Button
                  size="sm"
                  className="w-full"
                  disabled={disabled}
                  onClick={() => onConfirm(it)}
                >
                  Confirm {sg.name}
                </Button>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
