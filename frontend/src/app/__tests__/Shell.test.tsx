import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { server } from "../../mocks/server";
import { RecentActionsProvider } from "../../state/RecentActionsContext";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { Shell } from "../Shell";

function renderShell() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const r = createMemoryRouter(
    [
      {
        path: "/",
        element: <Shell />,
        children: [{ index: true, element: <div>page</div> }],
      },
    ],
    { initialEntries: ["/"] },
  );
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

test("renders the nav links and jobs indicator", async () => {
  renderShell();
  expect(
    await screen.findByRole("link", { name: /home/i }),
  ).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /library/i })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /people/i })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /review/i })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /activity/i })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /settings/i })).toBeInTheDocument();
  expect(screen.getByTestId("jobs-indicator")).toBeInTheDocument();
});

test("review nav shows a count badge when total > 0", async () => {
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 3 },
      }),
    ),
  );
  renderShell();
  const badge = await screen.findByTestId("review-badge");
  expect(badge).toHaveTextContent("3");
  // accessible label for screen readers
  expect(within(badge).getByText("3 groups to review")).toBeInTheDocument();
});

test("review nav has no badge when total is 0", async () => {
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 0 },
      }),
    ),
  );
  renderShell();
  // wait for nav to be present, then assert the badge is absent
  await screen.findByRole("link", { name: /review/i });
  expect(screen.queryByTestId("review-badge")).not.toBeInTheDocument();
});
