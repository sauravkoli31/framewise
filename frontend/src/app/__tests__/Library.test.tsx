import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { server } from "../../mocks/server";
import { Library } from "../Library";

function renderLib(initial = "/library") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter([{ path: "/library", element: <Library /> }], { initialEntries: [initial] });
  return render(<QueryClientProvider client={client}><RouterProvider router={r} /></QueryClientProvider>);
}

test("renders the grid of videos", async () => {
  renderLib();
  expect(await screen.findByText("video-1.mp4")).toBeInTheDocument();
});

test("selecting a person re-queries with the people param", async () => {
  let lastQuery = "";
  server.use(http.get("/api/videos", ({ request }) => {
    lastQuery = new URL(request.url).search;
    return HttpResponse.json({ ok: true, data: { items: [{ id: 1, filename: "video-1.mp4",
      thumb_sha: null, status: "ready", playable: true, duration: 1 }], next_cursor: null } });
  }));
  renderLib();
  fireEvent.click(await screen.findByText("Mom"));
  await waitFor(() => expect(lastQuery).toContain("people=1"));
});

test("empty filter result shows empty state", async () => {
  server.use(http.get("/api/videos", () =>
    HttpResponse.json({ ok: true, data: { items: [], next_cursor: null } })));
  renderLib();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});

test("Load more appends the next page", async () => {
  let call = 0;
  server.use(http.get("/api/videos", () => {
    call += 1;
    return call === 1
      ? HttpResponse.json({ ok: true, data: { items: [{ id: 1, filename: "v1.mp4", thumb_sha: null,
          status: "ready", playable: true, duration: 1 }], next_cursor: "c2" } })
      : HttpResponse.json({ ok: true, data: { items: [{ id: 2, filename: "v2.mp4", thumb_sha: null,
          status: "ready", playable: true, duration: 1 }], next_cursor: null } });
  }));
  renderLib();
  expect(await screen.findByText("v1.mp4")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /load more/i }));
  expect(await screen.findByText("v2.mp4")).toBeInTheDocument();
  expect(screen.getByText("v1.mp4")).toBeInTheDocument();
});
