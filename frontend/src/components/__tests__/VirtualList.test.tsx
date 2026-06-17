import { act, render } from "@testing-library/react";
import { VirtualList } from "../VirtualList";

// Provide a ResizeObserver that fires the callback synchronously on observe()
// with a fixed rect, so @tanstack/react-virtual sees a real container height
// instead of the jsdom default of 0.
const CONTAINER_HEIGHT = 300;

class FakeResizeObserver {
  private cb: ResizeObserverCallback;
  constructor(cb: ResizeObserverCallback) {
    this.cb = cb;
  }
  observe(target: Element) {
    const entry = {
      target,
      contentRect: { width: 400, height: CONTAINER_HEIGHT } as DOMRectReadOnly,
      borderBoxSize: [
        { inlineSize: 400, blockSize: CONTAINER_HEIGHT },
      ] as ResizeObserverSize[],
      contentBoxSize: [
        { inlineSize: 400, blockSize: CONTAINER_HEIGHT },
      ] as ResizeObserverSize[],
      devicePixelContentBoxSize: [] as ResizeObserverSize[],
    } as ResizeObserverEntry;
    this.cb([entry], this as unknown as ResizeObserver);
  }
  unobserve() {}
  disconnect() {}
}

const originalResizeObserver = globalThis.ResizeObserver;
beforeAll(() => {
  globalThis.ResizeObserver =
    FakeResizeObserver as unknown as typeof ResizeObserver;
  Element.prototype.getBoundingClientRect = () =>
    ({
      width: 400,
      height: CONTAINER_HEIGHT,
      top: 0,
      left: 0,
      bottom: CONTAINER_HEIGHT,
      right: 400,
      x: 0,
      y: 0,
      toJSON: () => ({}),
    }) as DOMRect;
});

afterAll(() => {
  globalThis.ResizeObserver = originalResizeObserver;
});

test("scrolls to the last item when followOutput is set and items grow", () => {
  // In jsdom, scrollTo is a noop but may not be defined; ensure it exists first.
  if (!HTMLElement.prototype.scrollTo) {
    HTMLElement.prototype.scrollTo = () => {};
  }
  const scrollToSpy = vi.spyOn(HTMLElement.prototype, "scrollTo");

  const initialItems = Array.from({ length: 5 }, (_, i) => i);
  const { rerender } = render(
    <VirtualList
      items={initialItems}
      estimateSize={18}
      followOutput
      renderItem={(n) => <div>log-{n}</div>}
    />,
  );

  // Clear calls from initial render before we measure growth
  scrollToSpy.mockClear();

  // Grow the list — followOutput should attempt a scroll to the end
  const grownItems = Array.from({ length: 10 }, (_, i) => i);
  act(() => {
    rerender(
      <VirtualList
        items={grownItems}
        estimateSize={18}
        followOutput
        renderItem={(n) => <div>log-{n}</div>}
      />,
    );
  });

  // The virtualizer's scrollToIndex calls scrollTo on the scroll container after rerender
  expect(scrollToSpy).toHaveBeenCalled();
  scrollToSpy.mockRestore();
});

test("virtualizes large lists: renders a real non-zero subset, not all items", () => {
  const TOTAL = 5000;
  const items = Array.from({ length: TOTAL }, (_, i) => i);
  const { container } = render(
    <VirtualList
      items={items}
      estimateSize={40}
      renderItem={(n) => <div>row-{n}</div>}
    />,
  );

  const rendered = container.querySelectorAll("[data-row]").length;
  // With height=300 and itemSize=40, ~7-8 rows fit + overscan=5 on each side → expect ~12-18 rows.
  // Must be > 0 (real rendering) and < TOTAL (actual virtualization).
  expect(rendered).toBeGreaterThan(0);
  expect(rendered).toBeLessThan(100);
});
