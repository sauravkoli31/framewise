import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";
import type { ClusterReviewItem } from "@/lib/api/models";
import { ReviewGroupGrid } from "../ReviewGroupGrid";
import { VirtualGrid } from "../VirtualGrid";

const virtualizerState = vi.hoisted(() => ({
  exposeLastRow: false,
}));

vi.mock("@tanstack/react-virtual", () => {
  const virtualizer = ({
    count,
    scrollMargin = 0,
  }: {
    count: number;
    scrollMargin?: number;
  }) => ({
    getVirtualItems: () =>
      virtualizerState.exposeLastRow && count > 0
        ? [{ key: count - 1, index: count - 1, start: (count - 1) * 100 }]
        : [],
    getTotalSize: () => count * 100,
    measure: () => {},
    options: { scrollMargin },
  });
  return {
    useVirtualizer: virtualizer,
    useWindowVirtualizer: virtualizer,
  };
});

afterEach(() => {
  virtualizerState.exposeLastRow = false;
});

test("renders rendered items via renderItem (windowed)", () => {
  const items = Array.from({ length: 50 }, (_, i) => i);
  render(
    <VirtualGrid
      items={items}
      columns={4}
      rowHeight={100}
      renderItem={(n) => <div data-testid="cell">{n}</div>}
    />,
  );
  const cells = screen.getAllByTestId("cell");
  expect(cells.length).toBeGreaterThan(0);
  expect(cells.length).toBeLessThanOrEqual(50);
  expect(screen.getByText("0")).toBeInTheDocument();
});

test("renders nothing gracefully when empty", () => {
  render(
    <VirtualGrid
      items={[]}
      columns={4}
      rowHeight={100}
      renderItem={() => <div />}
    />,
  );
  expect(screen.queryByTestId("cell")).toBeNull();
});

test("falls back to the columns prop when minColWidth measurement is unavailable", () => {
  const items = Array.from({ length: 12 }, (_, i) => i);
  render(
    <VirtualGrid
      items={items}
      columns={3}
      minColWidth={200}
      rowHeight={100}
      renderItem={(n) => <div data-testid="cell">{n}</div>}
    />,
  );
  expect(screen.getAllByTestId("cell").length).toBeGreaterThan(0);
});

test("notifies once for each item count when the window range reaches the last row", () => {
  virtualizerState.exposeLastRow = true;
  const onEndReached = vi.fn();
  const items = Array.from({ length: 50 }, (_, i) => i);
  const renderGrid = (gridItems: number[]) => (
    <VirtualGrid
      items={gridItems}
      columns={4}
      rowHeight={100}
      window
      onEndReached={onEndReached}
      renderItem={(n) => <div>{n}</div>}
    />
  );

  const { rerender } = render(renderGrid(items));

  expect(onEndReached).toHaveBeenCalledTimes(1);
  rerender(renderGrid(items));
  expect(onEndReached).toHaveBeenCalledTimes(1);
  rerender(renderGrid([...items, 51]));
  expect(onEndReached).toHaveBeenCalledTimes(2);
});

test("does not notify from the jsdom render-all fallback", () => {
  const onEndReached = vi.fn();
  render(
    <VirtualGrid
      items={[1, 2, 3, 4]}
      columns={1}
      rowHeight={100}
      window
      onEndReached={onEndReached}
      renderItem={(n) => <div>{n}</div>}
    />,
  );

  expect(onEndReached).not.toHaveBeenCalled();
});

test("shows paging status and retries a failed group load", () => {
  const onLoadMore = vi.fn();
  const item: ClusterReviewItem = {
    cluster_id: 1,
    version: 1,
    size: 1,
    faces: 1,
    status: "unreviewed",
    sample_crops: [],
    hero_sha: null,
    videos: 1,
  };
  render(
    <ReviewGroupGrid
      items={[item]}
      onOpen={() => {}}
      hasMore
      loadingMore
      loadError
      onLoadMore={onLoadMore}
    />,
  );

  expect(screen.getByRole("status")).toHaveTextContent(/loading more/i);
  fireEvent.click(screen.getByRole("button", { name: /retry/i }));
  expect(onLoadMore).toHaveBeenCalledTimes(1);
});

// --- Tests for measured-width / window mode --------------------------------
// These need a ResizeObserver that synchronously fires its callback (the global
// shim in tests/setup.ts is a no-op) and a mocked clientWidth so the component
// can record the container width.
describe("aspect + window mode", () => {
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

  it("derives row height from measured width when aspect is given", () => {
    // width 400, gap 8, minColWidth 92 -> cols = floor((400+8)/(92+8)) = 4
    // cellW = (400 - 3*8) / 4 = 94; aspect 1 -> effectiveRowHeight = 94
    const items = Array.from({ length: 12 }, (_, i) => i);
    render(
      <VirtualGrid
        items={items}
        columns={1}
        minColWidth={92}
        aspect={1}
        gap={8}
        renderItem={(n) => <div data-testid="cell">{n}</div>}
      />,
    );
    const rows = document.querySelectorAll("[data-grid-row]");
    expect(rows.length).toBeGreaterThan(1);
    // row index 1 starts at effectiveRowHeight + gap = 94 + 8 = 102
    const row1 = rows[1] as HTMLElement;
    expect(row1.style.transform).toBe("translateY(102px)");
  });

  it("window mode renders without an inner scrollbox", () => {
    const items = Array.from({ length: 12 }, (_, i) => i);
    render(
      <VirtualGrid
        items={items}
        columns={4}
        minColWidth={92}
        aspect={1}
        gap={8}
        window
        renderItem={(n) => <div data-testid="cell">{n}</div>}
      />,
    );
    const grid = screen.getByTestId("virtual-grid") as HTMLElement;
    expect(grid.style.overflow).not.toBe("auto");
    expect(grid.style.height).not.toBe("100%");
    // rows still render via the jsdom fallback
    expect(screen.getAllByTestId("cell").length).toBeGreaterThan(0);
  });
});
