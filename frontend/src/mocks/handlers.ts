import { http, HttpResponse } from "msw";

export const handlers = [
  http.get("/api/jobs/summary", () =>
    HttpResponse.json({ ok: true,
      data: { totals: { queued: 0, running: 0, done: 0, failed: 0 }, jobs: [] } })),
  http.post("/api/jobs/noop", () =>
    HttpResponse.json({ ok: true, data: { queued: true } })),
];
