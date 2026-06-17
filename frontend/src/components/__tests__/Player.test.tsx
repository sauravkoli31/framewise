import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { server } from "../../mocks/server";
import { Player } from "../Player";

type WatchBody = { position_s: number; completed?: boolean };

function renderPlayer(props: { videoId: number; resumeAt: number | null }) {
  const client = new QueryClient();
  return render(
    <QueryClientProvider client={client}>
      <Player {...props} />
    </QueryClientProvider>,
  );
}

test("sets the stream src", () => {
  renderPlayer({ videoId: 9, resumeAt: null });
  expect(screen.getByTestId("player-video")).toHaveAttribute(
    "src",
    "/api/videos/9/stream",
  );
});

test("resumes from the saved position on loadedmetadata", () => {
  renderPlayer({ videoId: 9, resumeAt: 30 });
  const video = screen.getByTestId("player-video") as HTMLVideoElement;
  fireEvent.loadedMetadata(video);
  expect(Math.round(video.currentTime)).toBe(30);
});

test("posts a completed watch on ended", async () => {
  let body: WatchBody | null = null;
  server.use(
    http.post("/api/videos/9/watch", async ({ request }) => {
      body = (await request.json()) as WatchBody;
      return HttpResponse.json({ ok: true, data: { saved: true } });
    }),
  );
  renderPlayer({ videoId: 9, resumeAt: null });
  const video = screen.getByTestId("player-video") as HTMLVideoElement;
  Object.defineProperty(video, "currentTime", { value: 42, writable: true });
  fireEvent.ended(video);
  await waitFor(() => expect(body?.completed).toBe(true));
});

test("does NOT un-complete the watch when unmounting after ended", async () => {
  const posts: WatchBody[] = [];
  server.use(
    http.post("/api/videos/9/watch", async ({ request }) => {
      posts.push((await request.json()) as WatchBody);
      return HttpResponse.json({ ok: true, data: { saved: true } });
    }),
  );
  const { unmount } = renderPlayer({ videoId: 9, resumeAt: null });
  const video = screen.getByTestId("player-video") as HTMLVideoElement;
  Object.defineProperty(video, "currentTime", { value: 42, writable: true });
  fireEvent.ended(video);
  await waitFor(() => expect(posts.length).toBe(1));
  unmount(); // cleanup must NOT downgrade completed
  await new Promise((r) => setTimeout(r, 20));
  expect(posts).toHaveLength(1);
  expect(posts[0].completed).toBe(true);
});

test("saves position on pause", async () => {
  let body: WatchBody | null = null;
  server.use(
    http.post("/api/videos/9/watch", async ({ request }) => {
      body = (await request.json()) as WatchBody;
      return HttpResponse.json({ ok: true, data: { saved: true } });
    }),
  );
  renderPlayer({ videoId: 9, resumeAt: null });
  const video = screen.getByTestId("player-video") as HTMLVideoElement;
  Object.defineProperty(video, "currentTime", { value: 12, writable: true });
  fireEvent.pause(video);
  await waitFor(() => expect(body?.position_s).toBe(12));
});

test("throttles timeupdate saves to >= 5s apart", async () => {
  const positions: number[] = [];
  server.use(
    http.post("/api/videos/9/watch", async ({ request }) => {
      positions.push(((await request.json()) as WatchBody).position_s);
      return HttpResponse.json({ ok: true, data: { saved: true } });
    }),
  );
  renderPlayer({ videoId: 9, resumeAt: null });
  const video = screen.getByTestId("player-video") as HTMLVideoElement;
  const tick = (t: number) => {
    Object.defineProperty(video, "currentTime", { value: t, writable: true });
    fireEvent.timeUpdate(video);
  };
  tick(2); // <5 since 0 -> no save
  tick(6); // >=5 -> save
  tick(8); // <5 since 6 -> no save
  tick(11); // >=5 since 6 -> save
  await waitFor(() => expect(positions).toEqual([6, 11]));
});
