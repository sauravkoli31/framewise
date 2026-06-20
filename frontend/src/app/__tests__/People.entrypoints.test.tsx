/**
 * Task 27: People page upload entry points + detail nav
 *
 * Tests:
 * 1. Header "Add person from photo" button opens ReferenceUploadDialog
 * 2. Card "Find more / set photo" action opens dialog seeded with personId
 * 3. PersonCard primary click → /people/:id
 * 4. "See in library" link → /library?people=:id is retained
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { vi } from "vitest";
import { People } from "../People";

// Mock ReferenceUploadDialog so we can assert open state and seeded props
// without rendering the full dialog (which has many hooks/deps).
vi.mock("../../components/ReferenceUploadDialog", () => ({
  ReferenceUploadDialog: ({
    open,
    personId,
    personName,
  }: {
    open: boolean;
    onOpenChange: (v: boolean) => void;
    personId?: number;
    personName?: string;
  }) => (
    <div
      data-testid="ref-dialog"
      data-open={open ? "true" : "false"}
      data-person-id={personId ?? ""}
      data-person-name={personName ?? ""}
    />
  ),
}));

function renderPeople() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const r = createMemoryRouter(
    [
      { path: "/people", element: <People /> },
      { path: "/people/:id", element: <div data-testid="person-detail" /> },
      { path: "/library", element: <div data-testid="library" /> },
    ],
    { initialEntries: ["/people"] },
  );
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={r} />
    </QueryClientProvider>,
  );
}

test('header "Add person from photo" button opens dialog in create mode', async () => {
  renderPeople();
  // Wait for people to load
  await screen.findByText("Mom");

  const dialog = screen.getByTestId("ref-dialog");
  expect(dialog).toHaveAttribute("data-open", "false");
  expect(dialog).toHaveAttribute("data-person-id", "");

  const btn = screen.getByRole("button", { name: /add person from photo/i });
  fireEvent.click(btn);

  expect(dialog).toHaveAttribute("data-open", "true");
  // No person id seeded — create mode
  expect(dialog).toHaveAttribute("data-person-id", "");
});

test('card "Find more / set photo" opens dialog seeded with personId', async () => {
  renderPeople();
  // Wait for people to load
  await screen.findByText("Mom");

  const dialog = screen.getByTestId("ref-dialog");
  expect(dialog).toHaveAttribute("data-open", "false");

  // Click the per-card action for "Mom" (id=1)
  const btn = screen.getByRole("button", {
    name: /find more \/ set photo for mom/i,
  });
  fireEvent.click(btn);

  expect(dialog).toHaveAttribute("data-open", "true");
  expect(dialog).toHaveAttribute("data-person-id", "1");
  expect(dialog).toHaveAttribute("data-person-name", "Mom");
});

test("PersonCard primary click navigates to /people/:id", async () => {
  renderPeople();
  await screen.findByText("Mom");

  // The card image/cover link should point to /people/:id
  const detailLink = screen
    .getAllByRole("link", { name: /mom/i })
    .find((el) => el.getAttribute("href") === "/people/1");
  expect(detailLink).toBeInTheDocument();
  expect(detailLink).toHaveAttribute("href", "/people/1");
});

test('"See in library" link is retained (navigates to /library?people=:id)', async () => {
  renderPeople();
  await screen.findByText("Mom");

  // There should be a link to /library?people=1 for Mom
  const libraryLinks = screen
    .getAllByRole("link")
    .filter((el) => el.getAttribute("href") === "/library?people=1");
  expect(libraryLinks.length).toBeGreaterThan(0);
});
