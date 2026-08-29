/**
 * People page — end-to-end match flow (Task 12)
 *
 * Drives: select file → upload → reference ready → Find videos →
 *         createSearch → match-banner appears → search ready (3 videos) →
 *         review-cta appears → click → ReviewMatchesModal opens.
 *
 * Uses MSW for all HTTP and fireEvent (no userEvent — not in repo).
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { server } from "../../mocks/server";
import { People } from "../People";

const REF_ID = 11;
const SEARCH_ID = 55;

function makeFile(name = "face.jpg", type = "image/jpeg"): File {
  return new File(["x"], name, { type });
}

function renderPeople() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const r = createMemoryRouter([{ path: "/people", element: <People /> }], {
    initialEntries: ["/people"],
  });
  return render(
    <QueryClientProvider client={qc}>
      <RouterProvider router={r} />
    </QueryClientProvider>,
  );
}

test("full match flow: upload → find videos → banner → review CTA → modal opens", async () => {
  // ── Step 1: upload reference → returns REF_ID ──────────────────────────────
  server.use(
    http.post("*/api/people/references", () =>
      HttpResponse.json({
        ok: true,
        data: { reference_id: REF_ID, status: "pending" },
      }),
    ),

    // ── Step 2: poll reference → status = ready ───────────────────────────────
    http.get(`*/api/people/references/${REF_ID}`, () =>
      HttpResponse.json({
        ok: true,
        data: {
          status: "ready",
          crop_sha: "cropsha1",
          image_sha: "imgsha1",
          bbox: [0, 0, 100, 100],
          image_w: 200,
          image_h: 200,
          det_score: 0.98,
          quality_flags: 0,
          faces_detected: 1,
          failure_reason: null,
        },
      }),
    ),

    // ── Step 3: createSearch → returns SEARCH_ID ─────────────────────────────
    http.post("*/api/people/searches", () =>
      HttpResponse.json({
        ok: true,
        data: { search_id: SEARCH_ID, status: "pending", deduped: false },
      }),
    ),

    // ── Step 4: poll search → first running, then ready with 3 videos ─────────
    // We return "ready" immediately for simplicity; the banner renders on first poll.
    http.get(`*/api/people/searches/${SEARCH_ID}`, () =>
      HttpResponse.json({
        ok: true,
        data: {
          status: "ready",
          scanned: 10,
          total: 10,
          percent: 100,
          person_id: null,
          failure_reason: null,
          result: {
            videos: [
              {
                video_id: 1,
                filename: "beach.mp4",
                thumbnail_sha: null,
                tier: "strong",
              },
              {
                video_id: 2,
                filename: "park.mp4",
                thumbnail_sha: null,
                tier: "likely",
              },
              {
                video_id: 3,
                filename: "home.mp4",
                thumbnail_sha: null,
                tier: "possible",
              },
            ],
            clusters: [
              {
                cluster_id: 7,
                version: 1,
                score: 0.72,
                tier: "strong",
                size: 4,
                hero_sha: "herosha1",
                sample_crops: ["cropsha1"],
                video_count: 3,
              },
            ],
            counts: {
              videos: 3,
              strong: 1,
              likely: 1,
              possible: 1,
              videos_truncated: false,
              clusters_truncated: false,
            },
            references: { usable: 1, total: 1 },
          },
        },
      }),
    ),
  );

  renderPeople();

  // Wait for people list to load
  await screen.findByText("Mom");

  // ── Pick a file in the PhotosPanel ─────────────────────────────────────────
  // The photo workflow is intentionally on demand rather than a permanent rail.
  fireEvent.click(screen.getByTestId("add-photos-toggle"));
  const inputs = screen.getAllByTestId("photos-input");
  const input = inputs[0];

  await act(async () => {
    Object.defineProperty(input, "files", {
      value: [makeFile()],
      writable: true,
    });
    fireEvent.change(input);
  });

  // ── Wait for "Find videos" to become enabled (ref is ready) ────────────────
  const findBtn = screen.getAllByTestId("find-videos")[0];
  await waitFor(() => expect(findBtn).not.toBeDisabled());

  // ── Click "Find videos" → triggers createSearch ───────────────────────────
  await act(async () => {
    fireEvent.click(findBtn);
  });

  // ── Match banner appears ───────────────────────────────────────────────────
  await waitFor(() => {
    expect(screen.getByTestId("match-banner")).toBeInTheDocument();
  });

  // ── Search is ready → "Review N matches" CTA appears ──────────────────────
  await waitFor(() => {
    expect(screen.getByTestId("review-cta")).toBeInTheDocument();
  });

  // ── Click the CTA → ReviewMatchesModal opens ──────────────────────────────
  fireEvent.click(screen.getByTestId("review-cta"));

  // Modal shows "Detected faces" heading (from ReviewMatchesModal)
  await waitFor(() => {
    expect(screen.getByText(/detected faces/i)).toBeInTheDocument();
  });
});
