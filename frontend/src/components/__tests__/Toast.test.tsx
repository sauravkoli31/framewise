import { Toaster } from "@/components/ui/sonner";
import { fireEvent, render, screen } from "@testing-library/react";
import { Toast } from "../Toast";

/**
 * Sonner renders into a portal and animates, so:
 *  - <Toaster> must be in the tree alongside <Toast>.
 *  - Queries use findBy* (async) to wait for the portal to appear.
 *
 * Auto-dismiss (onAutoClose) is driven by real CSS transitions that jsdom
 * doesn't run, so timer-based dismiss is not tested here — the caller-side
 * (onDismiss cleared by undoMut) is covered in Review.test.tsx instead.
 */

function renderWithToaster(ui: React.ReactElement) {
  return render(
    <>
      <Toaster />
      {ui}
    </>,
  );
}

test("shows the message and fires onUndo when Undo is clicked", async () => {
  const onUndo = vi.fn();
  renderWithToaster(
    <Toast message={`Named "Mom"`} onUndo={onUndo} onDismiss={() => {}} />,
  );
  expect(await screen.findByText(/named/i)).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: /undo/i }));
  expect(onUndo).toHaveBeenCalled();
});

test("no Undo button when onUndo is absent", async () => {
  renderWithToaster(
    <Toast message="Group changed — reloaded" onDismiss={() => {}} />,
  );
  expect(await screen.findByText(/group changed/i)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /undo/i })).toBeNull();
});
