import { render, screen, fireEvent } from "@testing-library/react";
import { Toast } from "../Toast";

test("shows the message and fires onUndo", () => {
  const onUndo = vi.fn();
  render(<Toast message={`Named “Mom”`} onUndo={onUndo} onDismiss={() => {}} />);
  expect(screen.getByText(/named/i)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /undo/i }));
  expect(onUndo).toHaveBeenCalled();
});

test("no Undo button when onUndo is absent", () => {
  render(<Toast message="Group changed — reloaded" onDismiss={() => {}} />);
  expect(screen.queryByRole("button", { name: /undo/i })).toBeNull();
});
