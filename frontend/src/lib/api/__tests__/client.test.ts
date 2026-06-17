import { HttpResponse, http } from "msw";
import { server } from "../../../mocks/server";
import { apiGet, apiPost } from "../client";

test("apiGet unwraps the ok envelope", async () => {
  const data = await apiGet<{ totals: Record<string, number> }>(
    "/jobs/summary",
  );
  expect(data.totals.queued).toBe(0);
});

test("apiPost unwraps the ok envelope", async () => {
  const data = await apiPost<{ queued: boolean }>("/jobs/noop");
  expect(data.queued).toBe(true);
});

test("apiGet throws with server error message when ok:false", async () => {
  server.use(
    http.get("/api/jobs/summary", () =>
      HttpResponse.json({ ok: false, error: { message: "not found" } }),
    ),
  );
  await expect(apiGet("/jobs/summary")).rejects.toThrow("not found");
});

test("apiGet throws generic message for non-JSON error response", async () => {
  server.use(
    http.get(
      "/api/jobs/summary",
      () =>
        new HttpResponse("<html>Bad Gateway</html>", {
          status: 502,
          headers: { "content-type": "text/html" },
        }),
    ),
  );
  await expect(apiGet("/jobs/summary")).rejects.toThrow("request failed: 502");
});
