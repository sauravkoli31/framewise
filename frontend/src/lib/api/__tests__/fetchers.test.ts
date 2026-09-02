import { HttpResponse, http } from "msw";
import { describe, expect, test } from "vitest";
import { server } from "../../../mocks/server";
import { artifactUrl, formatDuration } from "../../format";
import {
  fetchFeed,
  fetchReviewQueue,
  fetchReviewSummary,
  fetchVideos,
  saveWatch,
} from "../client";

describe("fetchers", () => {
  test("fetchVideos builds people+match+cursor query and unwraps envelope", async () => {
    let seen = "";
    server.use(
      http.get("/api/videos", ({ request }) => {
        seen = new URL(request.url).search;
        return HttpResponse.json({
          ok: true,
          data: { items: [{ id: 1 }], next_cursor: "c2" },
        });
      }),
    );
    const page = await fetchVideos({
      people: [3, 5],
      match: "OR",
      cursor: "c1",
    });
    expect(seen).toContain("people=3%2C5");
    expect(seen).toContain("match=OR");
    expect(seen).toContain("cursor=c1");
    expect(page.items[0].id).toBe(1);
    expect(page.next_cursor).toBe("c2");
  });

  test("fetchFeed returns rows", async () => {
    server.use(
      http.get("/api/discovery/feed", () =>
        HttpResponse.json({
          ok: true,
          data: { rows: [{ key: "r", title: "Recent", videos: [] }] },
        }),
      ),
    );
    const { rows } = await fetchFeed();
    expect(rows[0].title).toBe("Recent");
  });

  test("saveWatch posts body", async () => {
    let body: unknown = null;
    server.use(
      http.post("/api/videos/7/watch", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ok: true, data: { saved: true } });
      }),
    );
    await saveWatch(7, 12.5, true);
    expect(body).toEqual({ position_s: 12.5, completed: true });
  });

  test("fetchReviewQueue encodes cursor, suggested person, and sort", async () => {
    let seen: URL | undefined;
    server.use(
      http.get("/api/clusters/review", ({ request }) => {
        seen = new URL(request.url);
        return HttpResponse.json({
          ok: true,
          data: { items: [], next_cursor: null, total: 0 },
        });
      }),
    );

    await fetchReviewQueue({
      cursor: "c2",
      suggestedPerson: 7,
      sort: "match",
    });

    expect(seen?.searchParams.get("cursor")).toBe("c2");
    expect(seen?.searchParams.get("suggested_person")).toBe("7");
    expect(seen?.searchParams.get("sort")).toBe("match");
  });

  test("fetchReviewSummary explicitly disables suggestion generation", async () => {
    let seen: URL | undefined;
    server.use(
      http.get("/api/clusters/review", ({ request }) => {
        seen = new URL(request.url);
        return HttpResponse.json({
          ok: true,
          data: { items: [], next_cursor: null, total: 0 },
        });
      }),
    );
    await fetchReviewSummary();
    expect(seen?.searchParams.get("include_suggestions")).toBe("false");
  });
});

describe("format", () => {
  test("formatDuration", () => {
    expect(formatDuration(0)).toBe("0:00");
    expect(formatDuration(65)).toBe("1:05");
    expect(formatDuration(3661)).toBe("1:01:01");
    expect(formatDuration(null)).toBe("");
  });
  test("artifactUrl", () => {
    expect(artifactUrl("thumbnails", "ab")).toBe(
      "/api/artifacts/thumbnails/ab",
    );
    expect(artifactUrl("thumbnails", null)).toBeNull();
  });
});

describe("fetchers — edge cases", () => {
  test("fetchVideos with no people omits the match param", async () => {
    let seen = "";
    server.use(
      http.get("/api/videos", ({ request }) => {
        seen = new URL(request.url).search;
        return HttpResponse.json({
          ok: true,
          data: { items: [], next_cursor: null },
        });
      }),
    );
    await fetchVideos({});
    expect(seen).not.toContain("match");
    expect(seen).not.toContain("people");
  });

  test("saveWatch defaults completed to false", async () => {
    let body: unknown = null;
    server.use(
      http.post("/api/videos/3/watch", async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ ok: true, data: { saved: true } });
      }),
    );
    await saveWatch(3, 5);
    expect(body).toEqual({ position_s: 5, completed: false });
  });
});
