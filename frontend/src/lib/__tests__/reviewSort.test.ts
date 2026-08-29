import type { ClusterReviewItem, Suggestion } from "../api/models";
import { mostLikelySimilar, sortReviewItems } from "../reviewSort";

function mk(
  cluster_id: number,
  size: number,
  score: number | null,
): ClusterReviewItem {
  return {
    cluster_id,
    version: 1,
    size,
    faces: size,
    status: "unreviewed",
    sample_crops: [],
    hero_sha: null,
    videos: 1,
    suggestions:
      score == null
        ? []
        : [{ person_id: 1, name: "P", score, confidence: "strong" }],
  };
}

function withSugg(
  cluster_id: number,
  sugg: Suggestion | null,
): ClusterReviewItem {
  return {
    cluster_id,
    version: 1,
    size: 1,
    faces: 1,
    status: "unreviewed",
    sample_crops: [],
    hero_sha: null,
    videos: 1,
    suggestions: sugg ? [sugg] : [],
  };
}
const sg = (
  confidence: Suggestion["confidence"],
  score: number,
): Suggestion => ({ person_id: 1, name: "P", score, confidence });

test("'largest' keeps the server order untouched", () => {
  const items = [mk(1, 10, null), mk(2, 5, 0.9)];
  expect(sortReviewItems(items, "largest")).toBe(items);
});

test("'match' orders by top-suggestion score desc, un-suggested groups last", () => {
  const out = sortReviewItems(
    [mk(1, 10, null), mk(2, 5, 0.9), mk(3, 8, 0.7)],
    "match",
  );
  expect(out.map((i) => i.cluster_id)).toEqual([2, 3, 1]);
});

test("'match' tiebreaks equal scores by size desc, then cluster id", () => {
  const out = sortReviewItems(
    [mk(1, 5, 0.8), mk(2, 9, 0.8), mk(3, 9, 0.8)],
    "match",
  );
  expect(out.map((i) => i.cluster_id)).toEqual([2, 3, 1]);
});

test("'match' does not mutate the input array", () => {
  const items = [mk(1, 10, null), mk(2, 5, 0.9)];
  sortReviewItems(items, "match");
  expect(items.map((i) => i.cluster_id)).toEqual([1, 2]);
});

test("mostLikelySimilar keeps only strong/likely top suggestions, score desc", () => {
  const items = [
    withSugg(1, sg("strong", 0.9)),
    withSugg(2, sg("possible", 0.99)), // below the bar — dropped
    withSugg(3, sg("likely", 0.7)),
    withSugg(4, null), // no suggestion — dropped
  ];
  expect(mostLikelySimilar(items).map((i) => i.cluster_id)).toEqual([1, 3]);
});

test("mostLikelySimilar returns [] when nothing is confident enough", () => {
  expect(
    mostLikelySimilar([withSugg(1, sg("possible", 0.5)), withSugg(2, null)]),
  ).toEqual([]);
});
