import { HttpResponse, http } from "msw";
import { expect, test } from "vitest";
import { server } from "../../../mocks/server";
import {
  fetchClusterFaces,
  fetchPeople,
  fetchReviewQueue,
  renamePerson,
} from "../client";

test("fetchReviewQueue returns items with sample_crops", async () => {
  const { items } = await fetchReviewQueue();
  expect(items[0].sample_crops.length).toBeGreaterThan(0);
});

test("fetchClusterFaces returns faces", async () => {
  const { faces } = await fetchClusterFaces(1);
  expect(faces[0].crop_sha).toBe("aa");
});

test("people include cover_crop_sha", async () => {
  const { items } = await fetchPeople();
  expect(items[0]).toHaveProperty("cover_crop_sha");
});

test("renamePerson posts the new name", async () => {
  let body: unknown = null;
  server.use(
    http.post("/api/people/4/rename", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({ ok: true, data: { id: 4, name: "Z" } });
    }),
  );
  const res = await renamePerson(4, "Z");
  expect(body).toEqual({ name: "Z" });
  expect(res.name).toBe("Z");
});
