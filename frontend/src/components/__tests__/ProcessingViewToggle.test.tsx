import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { ProcessingViewToggle } from "../ProcessingViewToggle";

test("marks the active view with aria-pressed", () => {
  render(<ProcessingViewToggle value="list" onChange={() => {}} />);
  expect(screen.getByTestId("view-list")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(screen.getByTestId("view-grid")).toHaveAttribute(
    "aria-pressed",
    "false",
  );
});

test("clicking grid calls onChange with the other view", () => {
  const onChange = vi.fn();
  render(<ProcessingViewToggle value="list" onChange={onChange} />);
  fireEvent.click(screen.getByTestId("view-grid"));
  expect(onChange).toHaveBeenCalledWith("grid");
});
