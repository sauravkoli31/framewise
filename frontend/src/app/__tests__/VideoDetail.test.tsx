import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { server } from "../../mocks/server";
import { VideoDetail } from "../VideoDetail";

function renderDetail(id = 5) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const r = createMemoryRouter(
    [{ path: "/library/:id", element: <VideoDetail /> }],
    { initialEntries: [`/library/${id}`] },
  );
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={r} />
    </QueryClientProvider>,
  );
}

test("renders player, filename, the people strip (named + unnamed), and related", async () => {
  renderDetail(5);
  expect(await screen.findByText("video-5.mp4")).toBeInTheDocument();
  expect(screen.getByTestId("player-video")).toHaveAttribute(
    "src",
    "/api/videos/5/stream",
  );
  // strip comes from /videos/:id/people: a confirmed person + an unnamed group
  const momImg = await screen.findByRole("img", { name: "Mom" });
  expect(momImg).toHaveAttribute("src", "/api/artifacts/crops/aa");
  expect(screen.getByText("Mom")).toBeInTheDocument();
  expect(screen.getByText(/unnamed/i)).toBeInTheDocument();
  expect(await screen.findByText("video-2.mp4")).toBeInTheDocument();
});

test("the untag button removes that person from this video", async () => {
  let body: unknown = null;
  server.use(
    http.post("/api/videos/:id/untag", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({
        ok: true,
        data: { undo_token: "ut1", untagged: 3 },
      });
    }),
  );
  renderDetail(5);
  fireEvent.click(await screen.findByRole("button", { name: /untag mom/i }));
  await waitFor(() => expect(body).toEqual({ person_id: 1 }));
});

test("clicking an unnamed group opens the review/tag modal with faces + a name box", async () => {
  renderDetail(5);
  fireEvent.click(await screen.findByRole("button", { name: /review group/i }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog).toBeInTheDocument();
  // unnamed group is taggable -> a name/merge combobox is present
  expect(await screen.findByRole("combobox")).toBeInTheDocument();
});

test("shows not-found when the video 404s", async () => {
  server.use(
    http.get("/api/videos/:id", () =>
      HttpResponse.json(
        { ok: false, error: { code: "not_found", message: "x" } },
        { status: 404 },
      ),
    ),
  );
  renderDetail(999);
  expect(await screen.findByTestId("detail-error")).toBeInTheDocument();
});
