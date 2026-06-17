import { describe, expect, test } from "vitest";
import { fuzzyRank, fuzzyScore } from "../fuzzy";

const names = (xs: string[]) => xs.map((name, id) => ({ id, name }));
const rankNames = (q: string, xs: string[]) =>
  fuzzyRank(q, names(xs), (p) => p.name).map((p) => p.name);

describe("fuzzyScore — tiers", () => {
  test("exact beats prefix beats substring beats subsequence beats typo", () => {
    const exact = fuzzyScore("mom", "Mom");
    const prefix = fuzzyScore("mo", "Mom");
    const substring = fuzzyScore("om", "Mom");
    const subseq = fuzzyScore("mm", "Mom"); // m..m, not contiguous
    const typo = fuzzyScore("mmo", "Mom"); // needs edit distance
    expect(exact).toBeGreaterThan(prefix);
    expect(prefix).toBeGreaterThan(substring);
    expect(substring).toBeGreaterThan(subseq);
    expect(subseq).toBeGreaterThan(typo);
    expect(typo).toBeGreaterThan(0);
  });

  test("no match returns 0", () => {
    expect(fuzzyScore("xyz", "Mom")).toBe(0);
    expect(fuzzyScore("", "Mom")).toBe(0);
  });

  test("case-insensitive", () => {
    expect(fuzzyScore("MOM", "mom")).toBe(fuzzyScore("mom", "MOM"));
    expect(fuzzyScore("MOM", "Mom")).toBeGreaterThan(0);
  });
});

describe("fuzzyScore — the 'Mom' guarantee", () => {
  test.each([
    "mo",
    "mmo",
    "moom",
    "MOM",
    "Mom",
    "mom",
  ])("query %s surfaces Mom", (q) => {
    expect(fuzzyScore(q, "Mom")).toBeGreaterThan(0);
  });

  test.each([
    "mo",
    "mmo",
    "moom",
    "MOM",
  ])("fuzzyRank puts Mom first for %s among [Dad, Mom, Grandpa]", (q) => {
    const ranked = rankNames(q, ["Dad", "Mom", "Grandpa"]);
    expect(ranked[0]).toBe("Mom");
  });
});

describe("fuzzyRank — ordering", () => {
  test("exact match outranks prefix match", () => {
    const ranked = rankNames("mo", ["Moana", "Mo", "Moe"]);
    expect(ranked[0]).toBe("Mo"); // exact
  });

  test("prefix outranks substring", () => {
    const ranked = rankNames("an", ["Anna", "Diana"]);
    // "Anna" starts with "an" (prefix); "Diana" only contains it (substring).
    expect(ranked[0]).toBe("Anna");
  });

  test("drops non-matching items", () => {
    const ranked = rankNames("mom", ["Dad", "Mom", "Sister"]);
    expect(ranked).toEqual(["Mom"]);
  });

  test("empty query returns items unchanged, stable order", () => {
    const input = ["Charlie", "Alice", "Bob"];
    expect(rankNames("", input)).toEqual(input);
    expect(rankNames("   ", input)).toEqual(input);
  });

  test("stable for ties — equal score keeps shorter-then-original order", () => {
    // Both are exact-tier-equivalent prefixes; tie-break shorter name first.
    const ranked = rankNames("ma", ["Marcus", "Mab", "Max"]);
    // All are prefix matches of "ma"; shortest (3 chars) come before 6 chars,
    // and among equals original index decides.
    expect(ranked.indexOf("Mab")).toBeLessThan(ranked.indexOf("Marcus"));
    expect(ranked.indexOf("Max")).toBeLessThan(ranked.indexOf("Marcus"));
    // "Mab" (index 1) before "Max" (index 2) — same length, original order.
    expect(ranked.indexOf("Mab")).toBeLessThan(ranked.indexOf("Max"));
  });

  test("accent-insensitive", () => {
    const ranked = rankNames("rene", ["René", "Bob"]);
    expect(ranked[0]).toBe("René");
  });

  test("case-insensitive ranking", () => {
    const ranked = rankNames("MOM", ["dad", "mom"]);
    expect(ranked[0]).toBe("mom");
  });
});
