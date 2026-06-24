/**
 * People page entry points — new flow (Task 12)
 *
 * The ReferenceUploadDialog has been retired. Entry points now are:
 * 1. Header "Add photos" toggle (narrow viewports, < lg) — reveals PhotosPanel stacked
 * 2. "Find more / set photo" per-card link — navigates to /people/:id (PersonDetail
 *    is seeded with personId via MatchReviewProvider on that page)
 * 3. PersonCard primary cover link — navigates to /people/:id
 * 4. "See in library" link — navigates to /library?people=:id (retained)
 *
 * NOTE: the right-rail PhotosPanel (lg+) is always mounted in DOM but hidden via
 * CSS (`hidden lg:block`). Testing CSS visibility is not meaningful in jsdom, so
 * we assert the panel is in the document (it is; the toggle reveals a SECOND one).
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { People } from "../People";

function renderPeople() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const r = createMemoryRouter(
    [
      { path: "/people", element: <People /> },
      {
        path: "/people/:id",
        element: <div data-testid="person-detail-page" />,
      },
      { path: "/library", element: <div data-testid="library-page" /> },
    ],
    { initialEntries: ["/people"] },
  );
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={r} />
    </QueryClientProvider>,
  );
}

test('header "Add photos" toggle button is present and reveals the panel on click', async () => {
  renderPeople();
  await screen.findByText("Mom");

  // The toggle button exists (narrow-viewport affordance)
  const toggle = screen.getByTestId("add-photos-toggle");
  expect(toggle).toBeInTheDocument();

  // PhotosPanel is already mounted in the right rail (hidden by CSS).
  // After toggle click a second panel is rendered into the DOM.
  const panelsBefore = screen.queryAllByTestId("photos-panel");
  fireEvent.click(toggle);
  const panelsAfter = screen.queryAllByTestId("photos-panel");
  expect(panelsAfter.length).toBeGreaterThan(panelsBefore.length);
});

test('"Find more / set photo" per-card link navigates to /people/:id (enrich flow)', async () => {
  renderPeople();
  await screen.findByText("Mom");

  // Multiple people cards exist; find Mom's enrich link by aria-label
  const enrichLink = screen.getByRole("link", {
    name: /find more \/ set photo for mom/i,
  });
  expect(enrichLink).toHaveAttribute("href", "/people/1");
});

test("PersonCard primary cover link navigates to /people/:id", async () => {
  renderPeople();
  await screen.findByText("Mom");

  // The card image/cover link should point to /people/:id (aria-label = person name)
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
