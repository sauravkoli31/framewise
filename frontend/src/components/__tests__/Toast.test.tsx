import { fireEvent, render, screen } from "@testing-library/react";
import { Toaster } from "@/components/ui/sonner";
import { ThemeProvider } from "@/theme/ThemeProvider";
import { Toast } from "../Toast";

/**
 * Sonner renders into a portal and animates, so:
 *  - <Toaster> must be in the tree alongside <Toast>.
 *  - Queries use findBy* (async) to wait for the portal to appear.
 *
 * Auto-dismiss (onAutoClose) is driven by real CSS transitions that jsdom
 * doesn't run, so timer-based dismiss is not tested here — the caller-side
 * (onDismiss cleared by undoMut) is covered in Review.test.tsx instead.
 *
 * ThemeProvider is required because Toaster now calls useTheme().
 */

function renderWithToaster(ui: React.ReactElement) {
  return render(
    <ThemeProvider>
      <Toaster />
      {ui}
    </ThemeProvider>,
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

test("replacing Toast A with Toast B: B message visible, A onDismiss does not clear B", async () => {
  const onDismissA = vi.fn();
  const onDismissB = vi.fn();

  const { rerender } = renderWithToaster(
    <Toast message="Message A" onDismiss={onDismissA} />,
  );

  // Wait for A to appear so we know the effect has run.
  await screen.findByText("Message A");

  // Replace with B — cleanup sets active=false (guards against stale onDismiss),
  // then the new effect mounts B. ThemeProvider is required because Toaster calls useTheme().
  rerender(
    <ThemeProvider>
      <Toaster />
      <Toast message="Message B" onDismiss={onDismissB} />
    </ThemeProvider>,
  );

  // B must be visible — this is the meaningful invariant.
  expect(await screen.findByText("Message B")).toBeInTheDocument();

  // A's onDismiss must NOT have been called; the active flag prevents the stale
  // cleanup-dismiss callback from reaching onDismissRef.current.
  expect(onDismissA).not.toHaveBeenCalled();
});
