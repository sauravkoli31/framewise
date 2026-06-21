import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";
import { useActiveSearch } from "../useActiveSearch";

function makeWrapper(initialEntries: string[]) {
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <MemoryRouter initialEntries={initialEntries}>{children}</MemoryRouter>
    );
  }
  return Wrapper;
}

test("reads searchId from ?search=42 in the URL", () => {
  const Wrapper = makeWrapper(["/people?search=42"]);
  const { result } = renderHook(() => useActiveSearch(), { wrapper: Wrapper });
  expect(result.current.searchId).toBe(42);
});

test("setSearchId(7) updates the URL to ?search=7", () => {
  const Wrapper = makeWrapper(["/people?search=42"]);
  const { result } = renderHook(() => useActiveSearch(), { wrapper: Wrapper });

  act(() => {
    result.current.setSearchId(7);
  });

  expect(result.current.searchId).toBe(7);
});

test("setSearchId(null) removes the search param", () => {
  const Wrapper = makeWrapper(["/people?search=42"]);
  const { result } = renderHook(() => useActiveSearch(), { wrapper: Wrapper });

  act(() => {
    result.current.setSearchId(null);
  });

  expect(result.current.searchId).toBeNull();
});

test("returns null when no search param is present", () => {
  const Wrapper = makeWrapper(["/people"]);
  const { result } = renderHook(() => useActiveSearch(), { wrapper: Wrapper });
  expect(result.current.searchId).toBeNull();
});

test("returns null when search param is non-numeric", () => {
  const Wrapper = makeWrapper(["/people?search=abc"]);
  const { result } = renderHook(() => useActiveSearch(), { wrapper: Wrapper });
  expect(result.current.searchId).toBeNull();
});
