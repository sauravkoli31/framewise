import type { ClusterReviewItem } from "./api/models";

/**
 * The unreviewed groups that most likely belong to an already-named person:
 * those whose top suggestion is high-confidence ("strong" or "likely"), ordered
 * by score desc. Powers the "Most likely similar" band — quick one-click
 * confirmations. Returns [] when nothing clears the bar.
 */
export function mostLikelySimilar(
  items: ClusterReviewItem[],
): ClusterReviewItem[] {
  const top = (it: ClusterReviewItem) => it.suggestions?.[0];
  return items
    .filter((it) => {
      const t = top(it);
      return !!t && (t.confidence === "strong" || t.confidence === "likely");
    })
    .sort(
      (a, b) =>
        (top(b)?.score ?? 0) - (top(a)?.score ?? 0) ||
        a.cluster_id - b.cluster_id,
    );
}
