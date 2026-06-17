import { HttpResponse, http } from "msw";
import { expect, test } from "vitest";
import { server } from "../../../mocks/server";
import { ApiError, ejectFaces, nameCluster, undoAction } from "../client";

test("nameCluster posts version + person_id and returns undo_token", async () => {
  let body: unknown = null;
  server.use(
    http.post("/api/clusters/5/name", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({
        ok: true,
        data: { undo_token: "t", person_id: 9, cluster_version: 3 },
      });
    }),
  );
  const res = await nameCluster(5, 2, { person_id: 9 });
  expect(body).toEqual({ version: 2, person_id: 9 });
  expect(res.undo_token).toBe("t");
});

test("ejectFaces posts face_ids", async () => {
  let body: unknown = null;
  server.use(
    http.post("/api/clusters/5/eject", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({
        ok: true,
        data: { undo_token: "t", ejected: 2 },
      });
    }),
  );
  await ejectFaces(5, 2, [10, 11]);
  expect(body).toEqual({ version: 2, face_ids: [10, 11] });
});

test("undoAction posts the token", async () => {
  let body: unknown = null;
  server.use(
    http.post("/api/actions/undo", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({ ok: true, data: { undone: "name" } });
    }),
  );
  await undoAction("abc");
  expect(body).toEqual({ undo_token: "abc" });
});

test("a 409 surfaces as ApiError with code cluster_superseded", async () => {
  server.use(
    http.post("/api/clusters/5/name", () =>
      HttpResponse.json(
        { ok: false, error: { code: "cluster_superseded", message: "stale" } },
        { status: 409 },
      ),
    ),
  );
  await expect(nameCluster(5, 1, { name: "X" })).rejects.toMatchObject({
    code: "cluster_superseded",
  });
  await expect(nameCluster(5, 1, { name: "X" })).rejects.toBeInstanceOf(
    ApiError,
  );
});
