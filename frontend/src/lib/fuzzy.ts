/**
 * Dependency-free fuzzy matcher for the people combobox (spec §F2).
 *
 * Ranking tiers (best → worst), case-insensitive and accent-insensitive:
 *   exact  >  prefix  >  substring  >  subsequence  >  typo-tolerant
 *
 * Designed so "Mom" surfaces for queries "mo", "mmo", "moom", "MOM".
 * Ties are broken deterministically (shorter candidate first, then the
 * candidate's original index) so the order is stable.
 */

/** Tier scores. Higher is a better match. 0 means "no match". */
const SCORE_EXACT = 1000;
const SCORE_PREFIX = 800;
const SCORE_SUBSTRING = 600;
const SCORE_SUBSEQUENCE = 400;
const SCORE_TYPO = 200;

/** Lower-case + strip diacritics + collapse whitespace for comparison. */
function norm(s: string): string {
  return s
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .trim()
    .replace(/\s+/g, " ");
}

/** Is `q` a (not-necessarily-contiguous) subsequence of `c`? */
function isSubsequence(q: string, c: string): boolean {
  let i = 0;
  for (let j = 0; j < c.length && i < q.length; j++) {
    if (q[i] === c[j]) i++;
  }
  return i === q.length;
}

/** Damerau-Levenshtein edit distance (insert/delete/substitute/transpose). */
function editDistance(a: string, b: string): number {
  const m = a.length;
  const n = b.length;
  if (m === 0) return n;
  if (n === 0) return m;
  // Two rolling rows plus the row before that (for transpositions).
  let prevPrev = new Array<number>(n + 1).fill(0);
  let prev = new Array<number>(n + 1);
  let curr = new Array<number>(n + 1);
  for (let j = 0; j <= n; j++) prev[j] = j;
  for (let i = 1; i <= m; i++) {
    curr[0] = i;
    for (let j = 1; j <= n; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      let v = Math.min(
        prev[j] + 1, // deletion
        curr[j - 1] + 1, // insertion
        prev[j - 1] + cost, // substitution
      );
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) {
        v = Math.min(v, prevPrev[j - 2] + 1); // transposition
      }
      curr[j] = v;
    }
    const tmp = prevPrev;
    prevPrev = prev;
    prev = curr;
    curr = tmp;
  }
  return prev[n];
}

/**
 * Score how well `query` matches `candidate`. Returns 0 for no match.
 * Higher scores are better matches. Within a tier, closer/tighter matches
 * (earlier position, smaller edit distance) score slightly higher so that
 * the natural sort still groups by tier.
 */
export function fuzzyScore(query: string, candidate: string): number {
  const q = norm(query);
  const c = norm(candidate);
  if (q.length === 0) return 0;
  if (c.length === 0) return 0;

  if (c === q) return SCORE_EXACT;
  if (c.startsWith(q)) {
    // Tighter prefix (less trailing slack) ranks higher within the tier.
    return SCORE_PREFIX + Math.max(0, 100 - (c.length - q.length));
  }
  const idx = c.indexOf(q);
  if (idx >= 0) {
    // Earlier occurrence ranks higher within the tier.
    return SCORE_SUBSTRING + Math.max(0, 100 - idx);
  }
  if (isSubsequence(q, c)) {
    return SCORE_SUBSEQUENCE + Math.max(0, 100 - (c.length - q.length));
  }
  // Typo tolerance: allow roughly one edit per 3 query chars (min 1).
  const maxEdits = Math.max(1, Math.floor(q.length / 3));
  // Compare the query against the best-matching window/prefix of the
  // candidate so leading/trailing extra chars in the candidate don't
  // blow up the distance.
  const dFull = editDistance(q, c);
  const dPrefix =
    c.length > q.length ? editDistance(q, c.slice(0, q.length)) : dFull;
  const d = Math.min(dFull, dPrefix);
  if (d <= maxEdits) {
    return SCORE_TYPO + Math.max(0, 100 - d * 30);
  }
  return 0;
}

/**
 * Rank `items` by how well their name (via `getName`) matches `query`.
 * Non-matching items are dropped. An empty/whitespace query returns the
 * items unchanged (stable, original order). Ties break by shorter name
 * then original index, so the result is fully deterministic.
 */
export function fuzzyRank<T>(
  query: string,
  items: T[],
  getName: (t: T) => string,
): T[] {
  const q = norm(query);
  if (q.length === 0) return items.slice();

  const scored = items.map((item, index) => ({
    item,
    index,
    name: norm(getName(item)),
    score: fuzzyScore(query, getName(item)),
  }));

  return scored
    .filter((s) => s.score > 0)
    .sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score;
      if (a.name.length !== b.name.length) return a.name.length - b.name.length;
      return a.index - b.index;
    })
    .map((s) => s.item);
}
