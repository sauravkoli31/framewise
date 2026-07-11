import { cleanup } from "@testing-library/react";
import "@testing-library/jest-dom";
import { server } from "../src/mocks/server";

beforeAll(() => server.listen());
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

// --- Leak-proof teardown -------------------------------------------------
// `cleanup()` explicitly after every test (idempotent even if RTL's own
// auto-cleanup already ran), so every effect's cleanup — closing
// EventSources, clearing refetchIntervals — runs before we move on.
afterEach(() => {
  cleanup();
});

// sonner's <Toaster> removes a dismissed toast from its own internal state
// on a bare `setTimeout(..., 200)` (TIME_BEFORE_UNMOUNT) that fires from
// inside the library, not from any effect cleanup tied to our component
// tree — dismissing a toast (e.g. our Toast bridge's unmount cleanup
// calling `toast.dismiss(id)`) schedules it, but nothing cancels it if the
// test (or file) ends first. Within a file this is harmless — jsdom's
// `window` stays alive for the whole file — but if it's still pending when
// the FILE's last test finishes, it fires after this file's jsdom
// environment is torn down and throws "ReferenceError: window is not
// defined" as an unhandled error (intermittently, since it depends on
// exactly how much real time elapsed since the last toast was dismissed).
// Give any such timer a comfortably generous margin to fire here, once per
// file, while `window` is still alive, instead of leaking into teardown.
afterAll(async () => {
  await new Promise((resolve) => setTimeout(resolve, 500));
});

// No test should ever open a real EventSource — jsdom doesn't implement it
// anyway, but pin a harmless no-op globally so nothing can accidentally
// attempt a real connection whose async open/error callbacks could outlive
// a test's jsdom environment. Tests that need to observe stream traffic
// install their own richer mock (see useActivityStream.test.tsx et al.),
// which simply overrides this for the duration of that test.
class NoopEventSource {
  onmessage: ((e: unknown) => void) | null = null;
  onerror: (() => void) | null = null;
  onopen: (() => void) | null = null;
  close() {}
  addEventListener() {}
  removeEventListener() {}
}
(globalThis as unknown as { EventSource: unknown }).EventSource ??=
  NoopEventSource;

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
