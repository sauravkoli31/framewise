import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { RecentActionsProvider } from "../../state/RecentActionsContext";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { routes } from "../routes";

function renderAt(path: string) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const r = createMemoryRouter(routes, { initialEntries: [path] });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <RecentActionsProvider>
          <RouterProvider router={r} />
        </RecentActionsProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

test("index route renders Home inside Shell", async () => {
  renderAt("/");
  expect(await screen.findByTestId("home")).toBeInTheDocument();
  expect(screen.getByText("Framewise")).toBeInTheDocument();
});

test("/library renders Library", async () => {
  renderAt("/library");
  expect(await screen.findByTestId("library")).toBeInTheDocument();
});

test("/people renders the People screen", async () => {
  renderAt("/people");
  expect(await screen.findByTestId("people")).toBeInTheDocument();
});

// Regression: Shell's nav badge reads the review queue with a plain useQuery
// while Review reads it as an infinite query. They must use DISTINCT cache keys
// or TanStack's createResult throws ("can't access property length") because the
// non-infinite cache entry has no `.pages`. Mounting /review inside Shell (one
// QueryClient) reproduces it.
test("/review renders inside Shell without a query-key shape clash", async () => {
  renderAt("/review");
  expect(await screen.findByTestId("review")).toBeInTheDocument();
});

test("/settings/face-debug renders the face confidence inspector", async () => {
  renderAt("/settings/face-debug");
  expect(await screen.findByTestId("face-debug")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Face debug" })).toHaveAttribute(
    "aria-current",
    "page",
  );
});
