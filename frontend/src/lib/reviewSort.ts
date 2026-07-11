import type { ClusterReviewItem } from "./api/models";

export type ReviewSort = "largest" | "match";

/** Top-suggestion score, or -1 when a group has no suggested person (so it
 *  sinks below every group that does match someone). */
function topScore(it: ClusterReviewItem): number {
  return it.suggestions && it.suggestions.length > 0
    ? it.suggestions[0].score
    : -1;
}

/**
 * Order the review landing grid. "largest" preserves the server order (live
 * distinct-video count desc, the number each tile displays, then size desc);
 * "match" surfaces the groups that most closely match a known person
 * first (top-suggestion score desc), with un-suggested groups last. Returns the
 * input untouched for "largest"; never mutates the input for "match".
 */
export function sortReviewItems(
  items: ClusterReviewItem[],
  sort: ReviewSort,
): ClusterReviewItem[] {
  if (sort !== "match") return items;
  return [...items].sort((a, b) => {
    const d = topScore(b) - topScore(a); // higher match score first
    if (d !== 0) return d;
    // tiebreak on the number the tile displays (distinct videos), then size
    if (b.videos !== a.videos) return b.videos - a.videos;
    if (b.size !== a.size) return b.size - a.size;
    return a.cluster_id - b.cluster_id;
  });
}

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
