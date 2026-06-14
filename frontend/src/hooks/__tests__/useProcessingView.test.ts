import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, test } from "vitest";
import { useProcessingView } from "../useProcessingView";

beforeEach(() => localStorage.clear());
afterEach(() => localStorage.clear());

test("defaults to list when nothing stored", () => {
  const { result } = renderHook(() => useProcessingView());
  expect(result.current[0]).toBe("list");
});

test("reads a stored grid preference", () => {
  localStorage.setItem("framewise.processing.view", "grid");
  const { result } = renderHook(() => useProcessingView());
  expect(result.current[0]).toBe("grid");
});

test("ignores an invalid stored value", () => {
  localStorage.setItem("framewise.processing.view", "bogus");
  const { result } = renderHook(() => useProcessingView());
  expect(result.current[0]).toBe("list");
});

test("setView updates state and persists", () => {
  const { result } = renderHook(() => useProcessingView());
  act(() => result.current[1]("grid"));
  expect(result.current[0]).toBe("grid");
  expect(localStorage.getItem("framewise.processing.view")).toBe("grid");
});
