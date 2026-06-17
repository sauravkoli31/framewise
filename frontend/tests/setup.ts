import "@testing-library/jest-dom";
import { server } from "../src/mocks/server";

beforeAll(() => server.listen());
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

// --- Radix/jsdom shims -------------------------------------------------
class ROShim {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver?: unknown }).ResizeObserver ??=
  ROShim;
// @ts-expect-error jsdom does not implement scrollIntoView
Element.prototype.scrollIntoView ??= () => {};
// @ts-expect-error jsdom does not implement hasPointerCapture
Element.prototype.hasPointerCapture ??= () => false;
// @ts-expect-error jsdom does not implement setPointerCapture
Element.prototype.setPointerCapture ??= () => {};
// @ts-expect-error jsdom does not implement releasePointerCapture
Element.prototype.releasePointerCapture ??= () => {};
window.matchMedia ??= ((q: string) => ({
  matches: false,
  media: q,
  onchange: null,
  addEventListener() {},
  removeEventListener() {},
  addListener() {},
  removeListener() {},
  dispatchEvent: () => false,
})) as typeof window.matchMedia;
