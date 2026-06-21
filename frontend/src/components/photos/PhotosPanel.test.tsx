import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";
import { server } from "../../mocks/server";
import { MatchReviewProvider } from "../../state/MatchReviewContext";
import { PhotosPanel } from "./PhotosPanel";
import { SearchSpy } from "./SearchSpy";

function makeFile(name: string, type = "image/jpeg"): File {
  return new File(["x"], name, { type });
}

function wrap(personId?: number) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <MatchReviewProvider personId={personId}>
          <PhotosPanel />
          <SearchSpy />
        </MatchReviewProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

// ── Upload fan-out ──────────────────────────────────────────────────────────

test("selecting two files calls uploadReference twice and appends both ids", async () => {
  let uploadCalls = 0;
  server.use(
    http.post("*/api/people/references", async () => {
      uploadCalls += 1;
      const id = uploadCalls;
      return HttpResponse.json({
        ok: true,
        data: { reference_id: id, status: "pending" },
      });
    }),
    // Keep polling refs as pending so we don't need to wire up "ready" state here
    http.get("*/api/people/references/:id", () =>
      HttpResponse.json({
        ok: true,
        data: {
          status: "pending",
          crop_sha: null,
          image_sha: null,
          bbox: null,
          image_w: null,
          image_h: null,
          det_score: null,
          quality_flags: null,
          faces_detected: null,
          failure_reason: null,
        },
      }),
    ),
  );

  wrap();
  const input = screen.getByTestId("photos-input");

  await act(async () => {
    Object.defineProperty(input, "files", {
      value: [makeFile("a.jpg"), makeFile("b.jpg")],
      writable: true,
    });
    fireEvent.change(input);
  });

  await waitFor(() => expect(uploadCalls).toBe(2));
});

// ── Find videos flow ────────────────────────────────────────────────────────

test("ready refs enable Find videos; clicking it calls createSearch and sets ?search=", async () => {
  const REF_ID = 42;
  const SEARCH_ID = 7;

  server.use(
    http.post("*/api/people/references", async () =>
      HttpResponse.json({
        ok: true,
        data: { reference_id: REF_ID, status: "pending" },
      }),
    ),
    http.get("*/api/people/references/:id", () =>
      HttpResponse.json({
        ok: true,
        data: {
          status: "ready",
          crop_sha: "crop1",
          image_sha: "img1",
          bbox: [0, 0, 100, 100],
          image_w: 200,
          image_h: 200,
          det_score: 0.99,
          quality_flags: 0,
          faces_detected: 1,
          failure_reason: null,
        },
      }),
    ),
    http.post("*/api/people/searches", async () =>
      HttpResponse.json({
        ok: true,
        data: { search_id: SEARCH_ID, status: "pending", deduped: false },
      }),
    ),
  );

  wrap();
  const input = screen.getByTestId("photos-input");

  await act(async () => {
    Object.defineProperty(input, "files", {
      value: [makeFile("photo.jpg")],
      writable: true,
    });
    fireEvent.change(input);
  });

  // Wait for the ref to be ready → Find videos should become enabled
  const findBtn = screen.getByTestId("find-videos");
  await waitFor(() => expect(findBtn).not.toBeDisabled());

  await act(async () => {
    fireEvent.click(findBtn);
  });

  // URL should gain ?search=7 — check via the MemoryRouter-aware SearchSpy
  await waitFor(() =>
    expect(screen.getByTestId("search-spy")).toHaveTextContent(
      `search=${SEARCH_ID}`,
    ),
  );
});

// ── Failed ref shows error tile ─────────────────────────────────────────────

test("a failed ref (no_face) shows an error tile", async () => {
  server.use(
    http.post("*/api/people/references", async () =>
      HttpResponse.json({
        ok: true,
        data: { reference_id: 99, status: "pending" },
      }),
    ),
    http.get("*/api/people/references/:id", () =>
      HttpResponse.json({
        ok: true,
        data: {
          status: "failed",
          crop_sha: null,
          image_sha: null,
          bbox: null,
          image_w: null,
          image_h: null,
          det_score: null,
          quality_flags: null,
          faces_detected: 0,
          failure_reason: "no_face",
        },
      }),
    ),
  );

  wrap();
  const input = screen.getByTestId("photos-input");

  await act(async () => {
    Object.defineProperty(input, "files", {
      value: [makeFile("bad.jpg")],
      writable: true,
    });
    fireEvent.change(input);
  });

  await screen.findByText("No face found");
});

// ── Remove tile drops it from the panel ────────────────────────────────────
// NOTE: remove is a client-side state drop only — no delete API is called.
// Orphaned unattached uploads are reclaimed by the backend's
// reap_unattached_references sweeper.

test("clicking × on a pending photo tile removes it from the panel", async () => {
  server.use(
    http.post("*/api/people/references", async () =>
      HttpResponse.json({
        ok: true,
        data: { reference_id: 55, status: "pending" },
      }),
    ),
    http.get("*/api/people/references/:id", () =>
      HttpResponse.json({
        ok: true,
        data: {
          status: "pending",
          crop_sha: null,
          image_sha: null,
          bbox: null,
          image_w: null,
          image_h: null,
          det_score: null,
          quality_flags: null,
          faces_detected: null,
          failure_reason: null,
        },
      }),
    ),
  );

  wrap();
  const input = screen.getByTestId("photos-input");

  await act(async () => {
    Object.defineProperty(input, "files", {
      value: [makeFile("pic.jpg")],
      writable: true,
    });
    fireEvent.change(input);
  });

  // Wait for the PhotoRow to mount (remove button appears)
  const removeBtn = await screen.findByRole("button", {
    name: /remove photo/i,
  });

  await act(async () => {
    fireEvent.click(removeBtn);
  });

  // The remove button (and PhotoRow) should be gone from the DOM — client-side drop only
  await waitFor(() =>
    expect(
      screen.queryByRole("button", { name: /remove photo/i }),
    ).not.toBeInTheDocument(),
  );
});

// ── Validation: unsupported type is rejected ────────────────────────────────

test("selecting a non-image file does not call uploadReference", async () => {
  let uploadCalls = 0;
  server.use(
    http.post("*/api/people/references", async () => {
      uploadCalls += 1;
      return HttpResponse.json({
        ok: true,
        data: { reference_id: 1, status: "pending" },
      });
    }),
  );

  wrap();
  const input = screen.getByTestId("photos-input");

  await act(async () => {
    Object.defineProperty(input, "files", {
      value: [makeFile("doc.pdf", "application/pdf")],
      writable: true,
    });
    fireEvent.change(input);
  });

  // Give time for any async upload that might fire
  await new Promise((r) => setTimeout(r, 50));
  expect(uploadCalls).toBe(0);
});
