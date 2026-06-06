import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { server } from "../../mocks/server";
import { VideoDetail } from "../VideoDetail";

function renderDetail(id = 5) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter(
    [{ path: "/library/:id", element: <VideoDetail /> }], { initialEntries: [`/library/${id}`] });
  return render(<QueryClientProvider client={client}><RouterProvider router={r} /></QueryClientProvider>);
}

test("renders player, filename, people chips and related", async () => {
  renderDetail(5);
  expect(await screen.findByText("video-5.mp4")).toBeInTheDocument();
  expect(screen.getByTestId("player-video")).toHaveAttribute("src", "/api/videos/5/stream");
  expect(screen.getByText("Mom")).toBeInTheDocument();
  expect(await screen.findByText("video-2.mp4")).toBeInTheDocument();
});

test("shows not-found when the video 404s", async () => {
  server.use(http.get("/api/videos/:id", () =>
    HttpResponse.json({ ok: false, error: { code: "not_found", message: "x" } }, { status: 404 })));
  renderDetail(999);
  expect(await screen.findByTestId("detail-error")).toBeInTheDocument();
});
