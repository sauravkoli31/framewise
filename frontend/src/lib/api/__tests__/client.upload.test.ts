import { HttpResponse, http } from "msw";
import { server } from "../../../mocks/server";
import { ApiError, apiUpload } from "../client";

test("apiUpload sends FormData with no JSON content-type header", async () => {
  let seenContentType: string | null = "not-set";
  server.use(
    http.post("/api/people/references", ({ request }) => {
      seenContentType = request.headers.get("content-type");
      return HttpResponse.json({
        ok: true,
        data: { reference_id: 42, status: "pending" },
      });
    }),
  );
  const form = new FormData();
  form.append("file", new Blob(["jpeg"], { type: "image/jpeg" }), "photo.jpg");
  const data = await apiUpload<{ reference_id: number; status: string }>(
    "/people/references",
    form,
  );
  expect(data.reference_id).toBe(42);
  expect(data.status).toBe("pending");
  // No explicit content-type — browser sets the multipart/form-data boundary.
  // The header must NOT be "application/json".
  expect(seenContentType).not.toContain("application/json");
});

test("apiUpload unwraps the ok envelope", async () => {
  server.use(
    http.post("/api/people/references", () =>
      HttpResponse.json({
        ok: true,
        data: { reference_id: 7, status: "pending" },
      }),
    ),
  );
  const form = new FormData();
  const result = await apiUpload<{ reference_id: number }>(
    "/people/references",
    form,
  );
  expect(result.reference_id).toBe(7);
});

test("apiUpload throws ApiError with code and status on ok:false", async () => {
  server.use(
    http.post("/api/people/references", () =>
      HttpResponse.json(
        { ok: false, error: { code: "too_large", message: "file too large" } },
        { status: 413 },
      ),
    ),
  );
  const form = new FormData();
  let caught: unknown;
  try {
    await apiUpload("/people/references", form);
  } catch (e) {
    caught = e;
  }
  expect(caught).toBeInstanceOf(ApiError);
  const err = caught as ApiError;
  expect(err.code).toBe("too_large");
  expect(err.message).toBe("file too large");
  expect(err.status).toBe(413);
});
