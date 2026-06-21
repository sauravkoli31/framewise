import { act, render, renderHook, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { expect, test } from "vitest";
import {
  MatchReviewProvider,
  MatchReviewTestContext,
  useMatchReview,
} from "../MatchReviewContext";

function makeWrapper(personId?: number) {
  function Wrapper({ children }: { children: ReactNode }) {
    return (
      <MatchReviewProvider personId={personId}>{children}</MatchReviewProvider>
    );
  }
  return Wrapper;
}

test("provider exposes modalOpen default false", () => {
  const Wrapper = makeWrapper();
  const { result } = renderHook(() => useMatchReview(), { wrapper: Wrapper });
  expect(result.current.modalOpen).toBe(false);
});

test("setModalOpen(true) flips modalOpen to true", () => {
  const Wrapper = makeWrapper();
  const { result } = renderHook(() => useMatchReview(), { wrapper: Wrapper });

  act(() => {
    result.current.setModalOpen(true);
  });

  expect(result.current.modalOpen).toBe(true);
});

test("personId passes through from the provider prop", () => {
  const Wrapper = makeWrapper(42);
  const { result } = renderHook(() => useMatchReview(), { wrapper: Wrapper });
  expect(result.current.personId).toBe(42);
});

test("personId is undefined when not passed", () => {
  const Wrapper = makeWrapper();
  const { result } = renderHook(() => useMatchReview(), { wrapper: Wrapper });
  expect(result.current.personId).toBeUndefined();
});

test("useMatchReview throws outside provider", () => {
  // Suppress React's error boundary noise for this test
  const consoleError = console.error;
  console.error = () => {};
  expect(() => renderHook(() => useMatchReview())).toThrow(
    "useMatchReview must be used within MatchReviewProvider",
  );
  console.error = consoleError;
});

test("MatchReviewTestContext is exported as the context object (test seam)", () => {
  // Verify the exported context is the actual React context (has Provider + Consumer)
  expect(MatchReviewTestContext).toBeDefined();
  expect(MatchReviewTestContext.Provider).toBeDefined();
  expect(MatchReviewTestContext.Consumer).toBeDefined();
});

test("MatchReviewTestContext can be used to read the value directly", () => {
  let captured: unknown = null;
  function Consumer() {
    return (
      <MatchReviewTestContext.Consumer>
        {(value) => {
          captured = value;
          return <div data-testid="ok">ok</div>;
        }}
      </MatchReviewTestContext.Consumer>
    );
  }

  render(
    <MatchReviewProvider personId={99}>
      <Consumer />
    </MatchReviewProvider>,
  );

  screen.getByTestId("ok");
  expect((captured as { personId?: number } | null)?.personId).toBe(99);
});
