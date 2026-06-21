import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { expect, test, vi } from "vitest";
import { server } from "../../../mocks/server";
import { MatchProgressBanner } from "../MatchProgressBanner";
import { MatchReviewContextTestHarness } from "./harness";

// ── helpers ──────────────────────────────────────────────────────────────────

function makeSearchResponse(
  override: Partial<{
    status: "pending" | "running" | "ready" | "failed";
    scanned: number;
    total: number;
    percent: number;
    person_id: number | null;
    failure_reason: string | null;
    result: object | null;
  }>,
) {
  return HttpResponse.json({
    ok: true,
    data: {
      status: "running",
      scanned: 0,
      total: 100,
      percent: 0,
      person_id: null,
      failure_reason: null,
      result: null,
      ...override,
    },
  });
}

const SEARCH_ID = 42;

// ── (a) no ?search= → renders nothing ───────────────────────────────────────

test("renders nothing when no ?search= param is present", () => {
  render(
    <MatchReviewContextTestHarness>
      <MatchProgressBanner />
    </MatchReviewContextTestHarness>,
  );
  expect(screen.queryByTestId("match-banner")).toBeNull();
});

// ── (b) running 50% → progress row with role="progressbar" aria-valuenow=50 ─

test("shows progress bar with aria-valuenow when status is running at 50%", async () => {
  server.use(
    http.get(`*/api/people/searches/${SEARCH_ID}`, () =>
      makeSearchResponse({
        status: "running",
        scanned: 50,
        total: 100,
        percent: 50,
      }),
    ),
  );

  render(
    <MatchReviewContextTestHarness initialSearch={SEARCH_ID}>
      <MatchProgressBanner />
    </MatchReviewContextTestHarness>,
  );

  await waitFor(() =>
    expect(screen.getByTestId("match-banner")).toBeInTheDocument(),
  );

  const progressbar = screen.getByRole("progressbar");
  expect(progressbar).toHaveAttribute("aria-valuenow", "50");
  expect(progressbar).toHaveAttribute("aria-valuemin", "0");
  expect(progressbar).toHaveAttribute("aria-valuemax", "100");
  expect(screen.getByText(/scanning your library/i)).toBeInTheDocument();
});

// ── (c) ready, counts.videos=4 → "4 videos" text + review-cta calls setModalOpen ─

test("shows review-cta button when ready with 4 matching videos", async () => {
  const setModalOpen = vi.fn();

  server.use(
    http.get(`*/api/people/searches/${SEARCH_ID}`, () =>
      makeSearchResponse({
        status: "ready",
        scanned: 100,
        total: 100,
        percent: 100,
        result: {
          videos: [],
          clusters: [
            {
              cluster_id: 1,
              version: 1,
              score: 0.6,
              tier: "strong",
              size: 3,
              hero_sha: "h1",
              sample_crops: ["c1"],
              video_count: 2,
            },
          ],
          counts: {
            videos: 4,
            strong: 2,
            likely: 1,
            possible: 1,
            videos_truncated: false,
            clusters_truncated: false,
          },
          references: { usable: 1, total: 1 },
        },
      }),
    ),
  );

  render(
    <MatchReviewContextTestHarness
      initialSearch={SEARCH_ID}
      setModalOpen={setModalOpen}
    >
      <MatchProgressBanner />
    </MatchReviewContextTestHarness>,
  );

  await waitFor(() => screen.getByTestId("review-cta"));

  expect(screen.getByText(/4 videos/i)).toBeInTheDocument();
  expect(screen.queryByTestId("create-anyway")).toBeNull();

  fireEvent.click(screen.getByTestId("review-cta"));
  expect(setModalOpen).toHaveBeenCalledWith(true);
});

// ── (d) ready, counts.videos=0, personId undefined → create-anyway (no review-cta) ─

test("shows create-anyway button (no review-cta) when ready with 0 videos and no personId", async () => {
  const setModalOpen = vi.fn();

  server.use(
    http.get(`*/api/people/searches/${SEARCH_ID}`, () =>
      makeSearchResponse({
        status: "ready",
        scanned: 100,
        total: 100,
        percent: 100,
        result: {
          videos: [],
          clusters: [],
          counts: {
            videos: 0,
            strong: 0,
            likely: 0,
            possible: 0,
            videos_truncated: false,
            clusters_truncated: false,
          },
          references: { usable: 1, total: 1 },
        },
      }),
    ),
  );

  render(
    <MatchReviewContextTestHarness
      initialSearch={SEARCH_ID}
      setModalOpen={setModalOpen}
      personId={undefined}
    >
      <MatchProgressBanner />
    </MatchReviewContextTestHarness>,
  );

  await waitFor(() => screen.getByTestId("create-anyway"));

  expect(
    screen.getAllByText(/no matching videos found/i).length,
  ).toBeGreaterThan(0);
  expect(screen.queryByTestId("review-cta")).toBeNull();

  fireEvent.click(screen.getByTestId("create-anyway"));
  expect(setModalOpen).toHaveBeenCalledWith(true);
});

// ── (e-enrich) ready, counts.videos=0, personId set → no create-anyway button ─

test("hides create-anyway button when ready with 0 videos in ENRICH mode (personId set)", async () => {
  server.use(
    http.get(`*/api/people/searches/${SEARCH_ID}`, () =>
      makeSearchResponse({
        status: "ready",
        scanned: 100,
        total: 100,
        percent: 100,
        result: {
          videos: [],
          clusters: [],
          counts: {
            videos: 0,
            strong: 0,
            likely: 0,
            possible: 0,
            videos_truncated: false,
            clusters_truncated: false,
          },
          references: { usable: 1, total: 1 },
        },
      }),
    ),
  );

  render(
    <MatchReviewContextTestHarness initialSearch={SEARCH_ID} personId={99}>
      <MatchProgressBanner />
    </MatchReviewContextTestHarness>,
  );

  await waitFor(() => screen.getByTestId("match-banner"));

  expect(screen.queryByTestId("create-anyway")).toBeNull();
  expect(
    screen.getAllByText(/no matching videos found/i).length,
  ).toBeGreaterThan(0);
});

// ── (g) ready, videos>0 but no un-named clusters → green "all confirmed" ─────

test("shows 'all possible matches confirmed' (no review-cta) when matches exist but no new face groups", async () => {
  server.use(
    http.get(`*/api/people/searches/${SEARCH_ID}`, () =>
      makeSearchResponse({
        status: "ready",
        scanned: 100,
        total: 100,
        percent: 100,
        result: {
          videos: [],
          clusters: [],
          counts: {
            videos: 170,
            strong: 100,
            likely: 50,
            possible: 20,
            videos_truncated: false,
            clusters_truncated: false,
          },
          references: { usable: 1, total: 1 },
        },
      }),
    ),
  );

  render(
    <MatchReviewContextTestHarness initialSearch={SEARCH_ID} personId={99}>
      <MatchProgressBanner />
    </MatchReviewContextTestHarness>,
  );

  await waitFor(() => screen.getByTestId("match-banner"));

  expect(
    screen.getAllByText(/all possible matches confirmed/i).length,
  ).toBeGreaterThan(0);
  expect(screen.queryByTestId("review-cta")).toBeNull();
});

// ── (f) failed → failure message ────────────────────────────────────────────

test("shows failure message when status is failed", async () => {
  server.use(
    http.get(`*/api/people/searches/${SEARCH_ID}`, () =>
      makeSearchResponse({
        status: "failed",
        failure_reason: "embedding model error",
      }),
    ),
  );

  render(
    <MatchReviewContextTestHarness initialSearch={SEARCH_ID}>
      <MatchProgressBanner />
    </MatchReviewContextTestHarness>,
  );

  await waitFor(() => screen.getByTestId("match-banner"));

  expect(screen.getByText(/match search failed/i)).toBeInTheDocument();
  expect(screen.getByText(/embedding model error/i)).toBeInTheDocument();
  expect(screen.getByText(/try another photo/i)).toBeInTheDocument();
});
