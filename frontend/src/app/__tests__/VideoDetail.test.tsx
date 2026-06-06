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

test("renders player, filename, people face thumbnails and related", async () => {
  renderDetail(5);
  expect(await screen.findByText("video-5.mp4")).toBeInTheDocument();
  expect(screen.getByTestId("player-video")).toHaveAttribute("src", "/api/videos/5/stream");
  // person name still shown, with a face thumbnail linking to that person's videos
  const momImg = screen.getByRole("img", { name: "Mom" });
  expect(momImg).toHaveAttribute("src", "/api/artifacts/crops/aa");
  expect(screen.getByText("Mom")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Mom/ })).toHaveAttribute("href", "/library?people=1");
  expect(await screen.findByText("video-2.mp4")).toBeInTheDocument();
});

test("shows not-found when the video 404s", async () => {
  server.use(http.get("/api/videos/:id", () =>
    HttpResponse.json({ ok: false, error: { code: "not_found", message: "x" } }, { status: 404 })));
  renderDetail(999);
  expect(await screen.findByTestId("detail-error")).toBeInTheDocument();
});
