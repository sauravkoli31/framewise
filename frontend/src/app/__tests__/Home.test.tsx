import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { MemoryRouter } from "react-router-dom";
import { server } from "../../mocks/server";
import { Home } from "../Home";

function renderHome(initial = "/") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initial]}>
        <Home />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

test("renders hero with display heading and library stats", async () => {
  renderHome();
  // hero h1 always present
  expect(
    await screen.findByRole("heading", { level: 1, name: /recently added/i }),
  ).toBeInTheDocument();
  // stats widget
  expect(await screen.findByTestId("library-stats")).toBeInTheDocument();
  // eyebrow label
  expect(screen.getByText("Your library")).toBeInTheDocument();
});

test("does not render a continue card in the hero", async () => {
  // Even when the backend has a resume item, the hero must not show it.
  server.use(
    http.get("*/api/library/continue", () =>
      HttpResponse.json({
        ok: true,
        data: {
          item: {
            id: 9,
            filename: "resume.mp4",
            thumb_sha: null,
            duration: 100,
            position_s: 42,
            people: [],
          },
        },
      }),
    ),
  );
  renderHome();
  // wait until the feed has loaded (parallel continue query has resolved by now)
  await screen.findByRole("heading", { level: 2, name: /unwatched/i });
  expect(screen.queryByTestId("continue-card")).not.toBeInTheDocument();
});

test("renders feed rows with their titles and cards when query is empty", async () => {
  renderHome();
  // feed section h2 for "Recently added" row
  expect(
    await screen.findByRole("heading", { level: 2, name: /recently added/i }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("heading", { level: 2, name: /unwatched/i }),
  ).toBeInTheDocument();
  const links = await screen.findAllByRole("link");
  expect(links.some((a) => a.getAttribute("href") === "/library/1")).toBe(true);
});

test("shows empty state when there are no rows", async () => {
  server.use(
    http.get("/api/discovery/feed", () =>
      HttpResponse.json({ ok: true, data: { rows: [] } }),
    ),
  );
  renderHome();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});

test("search box is present alongside the curated feed", async () => {
  renderHome();
  // feed section visible
  expect(
    await screen.findByRole("heading", { level: 2, name: /recently added/i }),
  ).toBeInTheDocument();
  expect(screen.getByRole("searchbox")).toBeInTheDocument();
});

test("typing a query replaces the feed with the shared results grid", async () => {
  renderHome();
  // feed first — h2 row heading visible
  expect(
    await screen.findByRole("heading", { level: 2, name: /recently added/i }),
  ).toBeInTheDocument();
  fireEvent.change(screen.getByRole("searchbox"), {
    target: { value: "video-1" },
  });
  // results grid appears; curated feed row h2 disappears (hero h1 stays)
  expect(await screen.findByTestId("video-results")).toBeInTheDocument();
  await waitFor(() =>
    expect(
      screen.queryByRole("heading", { level: 2, name: /recently added/i }),
    ).not.toBeInTheDocument(),
  );
  expect(await screen.findByText("video-1.mp4")).toBeInTheDocument();
});

test("a pre-seeded query in the URL shows results immediately, not the feed", async () => {
  renderHome("/?q=video-2");
  expect(await screen.findByText("video-2.mp4")).toBeInTheDocument();
  // feed row h2 not shown; hero h1 is still present
  expect(
    screen.queryByRole("heading", { level: 2, name: /recently added/i }),
  ).not.toBeInTheDocument();
  expect(
    screen.getByRole("heading", { level: 1, name: /recently added/i }),
  ).toBeInTheDocument();
  expect((screen.getByRole("searchbox") as HTMLInputElement).value).toBe(
    "video-2",
  );
});

test("clearing the query returns to the curated feed", async () => {
  renderHome("/?q=video-1");
  expect(await screen.findByText("video-1.mp4")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /clear search/i }));
  // feed row h2 returns
  expect(
    await screen.findByRole("heading", { level: 2, name: /recently added/i }),
  ).toBeInTheDocument();
});
