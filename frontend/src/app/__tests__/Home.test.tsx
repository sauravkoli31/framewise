import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { Home } from "../Home";

function renderHome(initial = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[initial]}>
        <Home />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

test("renders feed rows with their titles and cards when query is empty", async () => {
  renderHome();
  expect(await screen.findByText("Recently added")).toBeInTheDocument();
  expect(screen.getByText("Unwatched")).toBeInTheDocument();
  const links = await screen.findAllByRole("link");
  expect(links.some((a) => a.getAttribute("href") === "/library/1")).toBe(true);
});

test("shows empty state when there are no rows", async () => {
  server.use(http.get("/api/discovery/feed", () => HttpResponse.json({ ok: true, data: { rows: [] } })));
  renderHome();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});

test("search box is present alongside the curated feed", async () => {
  renderHome();
  expect(await screen.findByText("Recently added")).toBeInTheDocument();
  expect(screen.getByRole("searchbox")).toBeInTheDocument();
});

test("typing a query replaces the feed with the shared results grid", async () => {
  renderHome();
  // feed first
  expect(await screen.findByText("Recently added")).toBeInTheDocument();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "video-1" } });
  // results grid appears; curated feed row disappears
  expect(await screen.findByTestId("video-results")).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByText("Recently added")).not.toBeInTheDocument());
  expect(await screen.findByText("video-1.mp4")).toBeInTheDocument();
});

test("a pre-seeded query in the URL shows results immediately, not the feed", async () => {
  renderHome("/?q=video-2");
  expect(await screen.findByText("video-2.mp4")).toBeInTheDocument();
  expect(screen.queryByText("Recently added")).not.toBeInTheDocument();
  expect((screen.getByRole("searchbox") as HTMLInputElement).value).toBe("video-2");
});

test("clearing the query returns to the curated feed", async () => {
  renderHome("/?q=video-1");
  expect(await screen.findByText("video-1.mp4")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /clear search/i }));
  expect(await screen.findByText("Recently added")).toBeInTheDocument();
});
