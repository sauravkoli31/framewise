import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ErrorBoundary } from "../ErrorBoundary";

// React logs caught render errors to the console (and jsdom prints the
// "uncaught exception" the error boundary is specifically there to prevent).
// Both are expected noise for these tests — suppress them.
let consoleErrorSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  consoleErrorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  consoleErrorSpy.mockRestore();
});

function Bomb({ shouldThrow }: { shouldThrow: boolean }): React.ReactElement {
  if (shouldThrow) {
    throw new Error("kaboom");
  }
  return <div data-testid="safe-content">safe content</div>;
}

test("renders children normally when nothing throws", () => {
  render(
    <ErrorBoundary>
      <div data-testid="safe-content">all good</div>
    </ErrorBoundary>,
  );
  expect(screen.getByTestId("safe-content")).toBeInTheDocument();
});

test("catches a render-time error and shows the fallback instead of crashing", () => {
  render(
    <ErrorBoundary>
      <Bomb shouldThrow={true} />
    </ErrorBoundary>,
  );

  // fallback is announced to assistive tech and shown in place of the crash
  expect(screen.getByRole("alert")).toBeInTheDocument();
  expect(screen.getByText(/something went wrong/i)).toBeInTheDocument();
  expect(screen.queryByTestId("safe-content")).not.toBeInTheDocument();
  // React logged the caught error rather than staying silent
  expect(consoleErrorSpy).toHaveBeenCalled();
});

test("the error does not propagate past the boundary and unmount the rest of the app", () => {
  render(
    <div>
      <div data-testid="sibling">sibling stays mounted</div>
      <ErrorBoundary>
        <Bomb shouldThrow={true} />
      </ErrorBoundary>
    </div>,
  );

  expect(screen.getByTestId("sibling")).toBeInTheDocument();
  expect(screen.getByRole("alert")).toBeInTheDocument();
});

test("Try again resets the boundary and re-renders children once the error is gone", () => {
  function Harness() {
    const [broken, setBroken] = useState(true);
    return (
      <ErrorBoundary onReset={() => setBroken(false)}>
        <Bomb shouldThrow={broken} />
      </ErrorBoundary>
    );
  }

  render(<Harness />);

  expect(screen.getByRole("alert")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /try again/i }));

  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  expect(screen.getByTestId("safe-content")).toBeInTheDocument();
});
