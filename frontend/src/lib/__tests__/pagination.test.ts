import { describe, expect, test } from "vitest";
import { pageCount, pageSlice } from "../pagination";

describe("pageCount", () => {
  test("rounds up partial pages", () => {
    expect(pageCount(30, 24)).toBe(2);
    expect(pageCount(48, 24)).toBe(2);
    expect(pageCount(49, 24)).toBe(3);
  });
  test("empty input is one page", () => {
    expect(pageCount(0, 24)).toBe(1);
  });
});

describe("pageSlice", () => {
  const items = Array.from({ length: 30 }, (_, i) => i);
  test("returns the page-sized window", () => {
    expect(pageSlice(items, 1, 24)).toHaveLength(24);
    expect(pageSlice(items, 1, 24)[0]).toBe(0);
    expect(pageSlice(items, 2, 24)).toEqual(items.slice(24));
  });
  test("out-of-range page yields an empty slice", () => {
    expect(pageSlice(items, 99, 24)).toEqual([]);
  });
});
