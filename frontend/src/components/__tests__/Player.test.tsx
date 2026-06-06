import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { Player } from "../Player";

function renderPlayer(props: { videoId: number; resumeAt: number | null }) {
  const client = new QueryClient();
  return render(<QueryClientProvider client={client}><Player {...props} /></QueryClientProvider>);
}

test("sets the stream src", () => {
  renderPlayer({ videoId: 9, resumeAt: null });
  expect(screen.getByTestId("player-video")).toHaveAttribute("src", "/api/videos/9/stream");
});

test("resumes from the saved position on loadedmetadata", () => {
  renderPlayer({ videoId: 9, resumeAt: 30 });
  const video = screen.getByTestId("player-video") as HTMLVideoElement;
  fireEvent.loadedMetadata(video);
  expect(Math.round(video.currentTime)).toBe(30);
});

test("posts a completed watch on ended", async () => {
  let body: any = null;
  server.use(http.post("/api/videos/9/watch", async ({ request }) => {
    body = await request.json();
    return HttpResponse.json({ ok: true, data: { saved: true } });
  }));
  renderPlayer({ videoId: 9, resumeAt: null });
  const video = screen.getByTestId("player-video") as HTMLVideoElement;
  Object.defineProperty(video, "currentTime", { value: 42, writable: true });
  fireEvent.ended(video);
  await waitFor(() => expect(body?.completed).toBe(true));
});
