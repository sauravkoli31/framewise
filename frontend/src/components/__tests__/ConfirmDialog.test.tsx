import { fireEvent, render, screen } from "@testing-library/react";
import { vi } from "vitest";
import { ConfirmDialog } from "../ConfirmDialog";

test("renders title + description and Confirm fires onConfirm then closes", () => {
  const onConfirm = vi.fn();
  const onOpenChange = vi.fn();
  render(
    <ConfirmDialog
      open
      onOpenChange={onOpenChange}
      title="Delete X?"
      description="This removes data."
      confirmLabel="Delete source"
      destructive
      onConfirm={onConfirm}
    />,
  );
  expect(screen.getByText("Delete X?")).toBeInTheDocument();
  expect(screen.getByText("This removes data.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Delete source" }));
  expect(onConfirm).toHaveBeenCalledTimes(1);
  expect(onOpenChange).toHaveBeenCalledWith(false);
});

test("Cancel closes without confirming", () => {
  const onConfirm = vi.fn();
  const onOpenChange = vi.fn();
  render(
    <ConfirmDialog
      open
      onOpenChange={onOpenChange}
      title="t"
      description="d"
      onConfirm={onConfirm}
    />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(onConfirm).not.toHaveBeenCalled();
  expect(onOpenChange).toHaveBeenCalledWith(false);
});
