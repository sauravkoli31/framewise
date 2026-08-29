import type { ClusterReviewItem, Suggestion } from "../api/models";
import { mostLikelySimilar } from "../reviewSort";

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
