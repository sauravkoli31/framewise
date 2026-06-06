import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { Home } from "../Home";

function renderHome() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}><MemoryRouter><Home /></MemoryRouter></QueryClientProvider>);
}

test("renders feed rows with their titles and cards", async () => {
  renderHome();
  expect(await screen.findByText("Recently added")).toBeInTheDocument();
  expect(screen.getByText("Unwatched")).toBeInTheDocument();
  const links = await screen.findAllByRole("link");
  expect(links.some((a) => a.getAttribute("href") === "/library/1")).toBe(true);
});

test("shows empty state when there are no rows", async () => {
  server.use(http.get("/api/discovery/feed", () =>
    HttpResponse.json({ ok: true, data: { rows: [] } })));
  renderHome();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});
