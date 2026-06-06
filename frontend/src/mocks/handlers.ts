import { http, HttpResponse } from "msw";

const card = (id: number, over: Record<string, unknown> = {}) => ({
  id, filename: `video-${id}.mp4`, thumb_sha: null,
  status: "ready", playable: true, duration: 42, ...over,
});

export const handlers = [
  http.get("/api/jobs/summary", () =>
    HttpResponse.json({ ok: true,
      data: { totals: { queued: 0, running: 0, done: 0, failed: 0 }, jobs: [] } })),
  http.post("/api/jobs/noop", () =>
    HttpResponse.json({ ok: true, data: { queued: true } })),

  http.get("/api/discovery/feed", () =>
    HttpResponse.json({ ok: true, data: { rows: [
      { key: "recently_added", title: "Recently added", videos: [card(1), card(2)] },
      { key: "unwatched", title: "Unwatched", videos: [card(3)] },
    ] } })),

  http.get("/api/videos", ({ request }) => {
    const url = new URL(request.url);
    if (url.searchParams.get("ids")) {
      const ids = (url.searchParams.get("ids") ?? "").split(",").map(Number);
      return HttpResponse.json({ ok: true, data: { items: ids.map((i) => card(i)), next_cursor: null } });
    }
    return HttpResponse.json({ ok: true,
      data: { items: [card(1), card(2), card(3)], next_cursor: null } });
  }),

  http.get("/api/people", () =>
    HttpResponse.json({ ok: true, data: { items: [
      { id: 1, name: "Mom", cover_face_id: 10, face_count: 12 },
      { id: 2, name: "Dad", cover_face_id: 11, face_count: 8 },
    ] } })),

  http.get("/api/videos/:id", ({ params }) => {
    const id = Number(params.id);
    return HttpResponse.json({ ok: true, data: {
      id, filename: `video-${id}.mp4`, duration: 42, width: 1920, height: 1080, fps: 30,
      container: "mp4", video_codec: "h264", audio_codec: "aac", size: 1000,
      thumb_sha: null, playable: true, status: "ready",
      people: [{ id: 1, name: "Mom", cover_face_id: 10 }],
      same_folder: [2], similar: [3], watch_position_s: null,
    } });
  }),

  http.post("/api/videos/:id/watch", () =>
    HttpResponse.json({ ok: true, data: { saved: true } })),
];
