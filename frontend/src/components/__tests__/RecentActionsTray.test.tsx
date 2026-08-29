import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, test } from "vitest";
import {
  RecentActionsProvider,
  useRecentActions,
} from "../../state/RecentActionsContext";
import { RecentActionsTray } from "../RecentActionsTray";

function Harness() {
  const { addAction } = useRecentActions();
  return (
    <>
      <button
        type="button"
        onClick={() =>
          addAction({
            message: "Mom confirmed",
            detail: "4 faces",
            undoToken: "undo-mom",
          })
        }
      >
        Add Mom
      </button>
      <button
        type="button"
        onClick={() =>
          addAction({
            message: "Dad confirmed",
            detail: "2 faces",
            undoToken: "undo-dad",
          })
        }
      >
        Add Dad
      </button>
      <RecentActionsTray />
    </>
  );
}

function renderTray() {
  const client = new QueryClient();
  render(
    <QueryClientProvider client={client}>
      <RecentActionsProvider>
        <Harness />
      </RecentActionsProvider>
    </QueryClientProvider>,
  );
}

test("shows the newest action and expands its history", () => {
  renderTray();
  fireEvent.click(screen.getByRole("button", { name: "Add Mom" }));
  fireEvent.click(screen.getByRole("button", { name: "Add Dad" }));
  expect(screen.getByText("Dad confirmed")).toBeInTheDocument();
  expect(screen.queryByText("Mom confirmed")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Show all 2" }));
  expect(screen.getByText("Mom confirmed")).toBeInTheDocument();
});

test("undo updates the persistent action state", async () => {
  renderTray();
  fireEvent.click(screen.getByRole("button", { name: "Add Mom" }));
  fireEvent.click(screen.getByRole("button", { name: "Undo" }));
  await waitFor(() => expect(screen.getByText(/undone/i)).toBeInTheDocument());
});
