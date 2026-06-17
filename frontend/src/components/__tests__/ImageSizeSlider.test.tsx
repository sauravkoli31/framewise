import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach } from "vitest";
import type { ClusterFace } from "../../lib/api/models";
import { FaceGrid } from "../FaceGrid";
import { ImageSizeSlider } from "../ImageSizeSlider";

test("slider emits the chosen numeric value", () => {
  let got = 0;
  render(
    <ImageSizeSlider
      value={72}
      onChange={(n) => {
        got = n;
      }}
      min={48}
      max={160}
    />,
  );
  // Fix #1: thumb must carry the accessible name passed via aria-label
  const thumb = screen.getByRole("slider", { name: "Image size" });
  // Radix Slider thumb surfaces aria-valuenow, not .value
  expect(thumb).toHaveAttribute("aria-valuenow", "72");
  // ArrowRight increments by one step (step=4 in ImageSizeSlider)
  fireEvent.keyDown(thumb, { key: "ArrowRight" });
  expect(got).toBe(76); // 72 + 4
  // Keyboard End jumps to max; assert onChange is called with the numeric max value
  fireEvent.keyDown(thumb, { key: "End" });
  expect(got).toBe(160);
});

// ---- Tests for FaceGrid tileMin → column layout ----------------------------
// These use a synchronous ResizeObserver + mocked clientWidth so VirtualGrid
// can measure the container and derive the column count from minColWidth.
// container width = 400, gap = 6
//   tileMin 72  → cols = floor((400+6)/(72+6))  = floor(406/78)  = 5
//   tileMin 120 → cols = floor((400+6)/(120+6)) = floor(406/126) = 3
// Bigger tile ⇒ fewer columns; the meaning ("slider changes tile size of the grid")
// is preserved — only the observable mechanism changed from CSS string to col count.

describe("FaceGrid tileMin drives the column count", () => {
  const realRO = globalThis.ResizeObserver;
  let widthDescriptor: PropertyDescriptor | undefined;

  beforeEach(() => {
    class SyncRO {
      cb: ResizeObserverCallback;
      constructor(cb: ResizeObserverCallback) {
        this.cb = cb;
      }
      observe(el: Element) {
        this.cb(
          [{ target: el } as ResizeObserverEntry],
          this as unknown as ResizeObserver,
        );
      }
      unobserve() {}
      disconnect() {}
    }
    (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver =
      SyncRO;
    widthDescriptor = Object.getOwnPropertyDescriptor(
      HTMLElement.prototype,
      "clientWidth",
    );
    Object.defineProperty(HTMLElement.prototype, "clientWidth", {
      configurable: true,
      get() {
        return 400;
      },
    });
  });

  afterEach(() => {
    (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver =
      realRO;
    if (widthDescriptor) {
      Object.defineProperty(
        HTMLElement.prototype,
        "clientWidth",
        widthDescriptor,
      );
    } else {
      delete (HTMLElement.prototype as unknown as Record<string, unknown>)
        .clientWidth;
    }
  });

  test("FaceGrid tileMin drives the auto-fill column min width — larger tileMin yields fewer columns", () => {
    // Render with a large tileMin so fewer columns fit.
    const faces: ClusterFace[] = Array.from({ length: 6 }, (_, i) => ({
      id: i + 1,
      crop_sha: `c${i}`,
      det_score: 0.9,
    }));
    const { rerender } = render(
      <FaceGrid
        faces={faces}
        selected={new Set(faces.map((f) => f.id))}
        onToggle={() => {}}
        tileMin={120}
      />,
    );
    // width=400, gap=6, tileMin=120 → cols = floor(406/126) = 3
    const rowsLarge = document.querySelectorAll("[data-grid-row]");
    const colsLarge =
      rowsLarge.length > 0
        ? (rowsLarge[0] as HTMLElement).style.gridTemplateColumns.match(
            /repeat\((\d+)/,
          )?.[1]
        : null;
    expect(Number(colsLarge)).toBe(3);

    // Shrink tileMin → more columns fit.
    rerender(
      <FaceGrid
        faces={faces}
        selected={new Set(faces.map((f) => f.id))}
        onToggle={() => {}}
        tileMin={72}
      />,
    );
    const rowsSmall = document.querySelectorAll("[data-grid-row]");
    const colsSmall =
      rowsSmall.length > 0
        ? (rowsSmall[0] as HTMLElement).style.gridTemplateColumns.match(
            /repeat\((\d+)/,
          )?.[1]
        : null;
    expect(Number(colsSmall)).toBe(5);

    // Confirm: larger tile min → fewer columns (the slider drives tile density)
    expect(Number(colsLarge)).toBeLessThan(Number(colsSmall));
  });

  test("FaceGrid defaults to a 72px tile min when tileMin is omitted", () => {
    const faces: ClusterFace[] = [{ id: 1, crop_sha: "aa", det_score: 0.9 }];
    render(
      <FaceGrid faces={faces} selected={new Set([1])} onToggle={() => {}} />,
    );
    // width=400, gap=6, default tileMin=72 → cols = floor(406/78) = 5
    const rows = document.querySelectorAll("[data-grid-row]");
    const colCount =
      rows.length > 0
        ? (rows[0] as HTMLElement).style.gridTemplateColumns.match(
            /repeat\((\d+)/,
          )?.[1]
        : null;
    expect(Number(colCount)).toBe(5);
  });
});
