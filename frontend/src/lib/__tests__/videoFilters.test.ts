import { describe, expect, test } from "vitest";
import { DEFAULT_SORT, filtersFromParams } from "../videoFilters";

const params = (qs = "") => new URLSearchParams(qs);

describe("filtersFromParams — empty/missing params", () => {
  test("returns the documented defaults when nothing is set", () => {
    expect(filtersFromParams(params())).toEqual({
      people: [],
      clusters: [],
      match: "AND",
      q: "",
      filetype: [],
      size_min: undefined,
      size_max: undefined,
      sort: DEFAULT_SORT,
    });
  });
});

describe("filtersFromParams — well-formed params", () => {
  test("parses people/clusters as int lists", () => {
    const f = filtersFromParams(params("people=1,2,3&clusters=10,20"));
    expect(f.people).toEqual([1, 2, 3]);
    expect(f.clusters).toEqual([10, 20]);
  });

  test("match=OR is honored verbatim", () => {
    expect(filtersFromParams(params("match=OR")).match).toBe("OR");
  });

  test("match defaults to AND for any non-OR value", () => {
    expect(filtersFromParams(params("match=and")).match).toBe("AND");
    expect(filtersFromParams(params("match=xyz")).match).toBe("AND");
  });

  test("q passes through the raw query string", () => {
    expect(filtersFromParams(params("q=birthday+party")).q).toBe(
      "birthday party",
    );
  });

  test("filetype is parsed as a trimmed string list", () => {
    expect(filtersFromParams(params("filetype=mp4, mov ,mkv")).filetype).toEqual(
      ["mp4", "mov", "mkv"],
    );
  });

  test("size_min/size_max parse as numbers", () => {
    const f = filtersFromParams(params("size_min=1000&size_max=2000000"));
    expect(f.size_min).toBe(1000);
    expect(f.size_max).toBe(2000000);
  });

  test("sort is passed through when it is a recognized value", () => {
    expect(filtersFromParams(params("sort=oldest")).sort).toBe("oldest");
    expect(filtersFromParams(params("sort=largest")).sort).toBe("largest");
    expect(filtersFromParams(params("sort=recent_watch")).sort).toBe(
      "recent_watch",
    );
  });
});

describe("filtersFromParams — malformed inputs", () => {
  test("size_min=abc does not leak NaN; falls back to undefined", () => {
    const f = filtersFromParams(params("size_min=abc"));
    expect(f.size_min).toBeUndefined();
    expect(Number.isNaN(f.size_min)).toBe(false);
  });

  test("size_max=abc does not leak NaN; falls back to undefined", () => {
    const f = filtersFromParams(params("size_max=abc"));
    expect(f.size_max).toBeUndefined();
  });

  test("size_min='' (present but empty) falls back to undefined", () => {
    expect(filtersFromParams(params("size_min=")).size_min).toBeUndefined();
  });

  test("sort=bogus falls back to the default sort", () => {
    expect(filtersFromParams(params("sort=bogus")).sort).toBe(DEFAULT_SORT);
  });

  test("sort='' (present but empty) falls back to the default sort", () => {
    expect(filtersFromParams(params("sort=")).sort).toBe(DEFAULT_SORT);
  });

  test("trailing comma in people= does not leak a phantom 0 id", () => {
    // Regression: `"1,2,3,".split(",")` produces a trailing "" segment, and
    // `Number("")` is 0 — a value that used to slip past the
    // `Number.isFinite` filter and silently inject a bogus id 0 into the
    // filter (which would then never match a real person/cluster).
    expect(filtersFromParams(params("people=1,2,3,")).people).toEqual([
      1, 2, 3,
    ]);
  });

  test("empty segment in the middle of people= does not leak a phantom 0 id", () => {
    expect(filtersFromParams(params("people=1,,3")).people).toEqual([1, 3]);
  });

  test("trailing comma in clusters= does not leak a phantom 0 id", () => {
    expect(filtersFromParams(params("clusters=5,")).clusters).toEqual([5]);
  });

  test("non-numeric tokens are dropped from people= (characterization)", () => {
    expect(filtersFromParams(params("people=1,abc,3")).people).toEqual([
      1, 3,
    ]);
  });

  test("people= with only a comma yields an empty list", () => {
    expect(filtersFromParams(params("people=,")).people).toEqual([]);
  });

  test("filetype= with empty/trailing segments drops them (existing behavior)", () => {
    expect(filtersFromParams(params("filetype=mp4,,mov,")).filetype).toEqual(
      ["mp4", "mov"],
    );
  });

  test("negative and out-of-range-looking ids currently pass through unfiltered (characterization)", () => {
    // There's no id-range validation in filtersFromParams itself — callers
    // rely on the API to no-op on ids that don't exist. Pinning current
    // behavior so a future change here is a conscious decision.
    expect(filtersFromParams(params("people=-1,999999999")).people).toEqual([
      -1, 999999999,
    ]);
  });

  test("negative size_min currently passes through unfiltered (characterization)", () => {
    expect(filtersFromParams(params("size_min=-5")).size_min).toBe(-5);
  });
});
