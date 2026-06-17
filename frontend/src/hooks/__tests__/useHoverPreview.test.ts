import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { useHoverPreview } from "../useHoverPreview";

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

test("activates only after the hover-intent delay", () => {
  const { result } = renderHook(() => useHoverPreview());
  expect(result.current.active).toBe(false);
  act(() => result.current.handlers.onMouseEnter());
  act(() => vi.advanceTimersByTime(399));
  expect(result.current.active).toBe(false);
  act(() => vi.advanceTimersByTime(1));
  expect(result.current.active).toBe(true);
});

test("leaving before the delay cancels activation", () => {
  const { result } = renderHook(() => useHoverPreview());
  act(() => result.current.handlers.onMouseEnter());
  act(() => vi.advanceTimersByTime(200));
  act(() => result.current.handlers.onMouseLeave());
  act(() => vi.advanceTimersByTime(500));
  expect(result.current.active).toBe(false);
});

test("does not activate under reduced motion", () => {
  const original = window.matchMedia;
  window.matchMedia = ((q: string) => ({
    matches: true,
    media: q,
    onchange: null,
    addEventListener() {},
    removeEventListener() {},
    addListener() {},
    removeListener() {},
    dispatchEvent: () => false,
  })) as typeof window.matchMedia;
  const { result } = renderHook(() => useHoverPreview());
  act(() => result.current.handlers.onMouseEnter());
  act(() => vi.advanceTimersByTime(1000));
  expect(result.current.active).toBe(false);
  window.matchMedia = original;
});
