import { describe, expect, test } from "vitest";
import { parseConfidenceRange } from "../confidenceRange";

describe("parseConfidenceRange", () => {
  test("parses an inclusive hyphenated range", () => {
    expect(parseConfidenceRange("0.50 - 0.70")).toEqual({
      min: 0.5,
      max: 0.7,
      minExclusive: false,
      maxExclusive: false,
    });
  });

  test("parses a lower-bound comparison", () => {
    expect(parseConfidenceRange(">= 0.90")).toEqual({
      min: 0.9,
      max: 1,
      minExclusive: false,
      maxExclusive: false,
    });
  });

  test("preserves a strict upper-bound comparison", () => {
    expect(parseConfidenceRange("<0.60")).toEqual({
      min: 0,
      max: 0.6,
      minExclusive: false,
      maxExclusive: true,
    });
  });

  test.each([
    "",
    "confidence",
    "0.8 - 0.7",
    "-0.1 - 0.5",
    "1.1",
  ])("rejects invalid range %j", (input) => {
    expect(() => parseConfidenceRange(input)).toThrow(
      "Enter a confidence range between 0 and 1",
    );
  });
});
