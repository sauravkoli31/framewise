import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { type ReactNode, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { expect, test } from "vitest";
import { server } from "../../../mocks/server";
import { ReviewMatchesModal } from "../ReviewMatchesModal";
import { MatchReviewContextTestHarness } from "./harness";

// ── NavHelper: a sibling rendered inside the router that can push a new ?search= ──

// biome-ignore lint/style/useComponentExportOnlyModules: test-only helper
function NavHelper({ to }: { to: string }) {
  const navigate = useNavigate();
  const go = useCallback(() => navigate(to, { replace: true }), [navigate, to]);
  return <button type="button" data-testid="nav-helper" onClick={go} />;
}

// biome-ignore lint/style/useComponentExportOnlyModules: test-only helper
function WithNav({
  search,
  children,
}: {
  search: string;
  children?: ReactNode;
}) {
  return (
    <>
      <NavHelper to={`/?search=${search}`} />
      {children}
    </>
  );
}

// ── fixtures ──────────────────────────────────────────────────────────────────

const SEARCH_ID = 1;

function makeReadySearch() {
  return HttpResponse.json({
    ok: true,
    data: {
      status: "ready",
      scanned: 10,
      total: 10,
      percent: 100,
      person_id: null,
      failure_reason: null,
      result: {
        clusters: [
          {
            cluster_id: 11,
            version: 1,
            score: 0.9,
            tier: "strong",
            size: 5,
            hero_sha: "abc123",
            sample_crops: ["crop1"],
            video_count: 2,
          },
        ],
        videos: [
          {
            video_id: 101,
            filename: "holiday.mp4",
            thumbnail_sha: null,
            duration: 60,
            score: 0.95,
            tier: "strong",
            face_count: 3,
          },
          {
            video_id: 102,
            filename: "birthday.mp4",
            thumbnail_sha: null,
            duration: 120,
            score: 0.8,
            tier: "likely",
            face_count: 1,
          },
        ],
        counts: {
          videos: 2,
          strong: 1,
          likely: 1,
          possible: 0,
          videos_truncated: false,
          clusters_truncated: false,
        },
        references: { usable: 1, total: 1 },
      },
    },
  });
}

// ── (a) shows "Detected faces" heading + 2 video cards + text tier labels ────

test("shows Detected faces heading and exactly 2 match-video-cards with text tier labels", async () => {
  server.use(
    http.get(`*/api/people/searches/${SEARCH_ID}`, () => makeReadySearch()),
  );

  render(
    <MatchReviewContextTestHarness
      initialSearch={SEARCH_ID}
      modalOpen={true}
      referenceIds={[7]}
    >
      <ReviewMatchesModal />
    </MatchReviewContextTestHarness>,
  );

  // heading renders
  await waitFor(() =>
    expect(screen.getByText("Detected faces")).toBeInTheDocument(),
  );

  // two video cards
  const cards = await screen.findAllByTestId("match-video-card");
  expect(cards).toHaveLength(2);

  // tier labels rendered as text (not numeric)
  expect(screen.getAllByText("Strong").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Likely").length).toBeGreaterThan(0);
});

// ── (b) create mode: confirm disabled until name typed ───────────────────────

test("in create mode (no personId) confirm-match is disabled until name is typed", async () => {
  server.use(
    http.get(`*/api/people/searches/${SEARCH_ID}`, () => makeReadySearch()),
  );

  render(
    <MatchReviewContextTestHarness
      initialSearch={SEARCH_ID}
      modalOpen={true}
      referenceIds={[7]}
    >
      <ReviewMatchesModal />
    </MatchReviewContextTestHarness>,
  );

  const btn = await screen.findByTestId("confirm-match");
  expect(btn).toBeDisabled();

  const nameInput = screen.getByPlaceholderText("Enter a name");
  fireEvent.change(nameInput, { target: { value: "Alice" } });

  expect(btn).not.toBeDisabled();
});

// ── (c) enrich mode: confirm enabled immediately ─────────────────────────────

test("in enrich mode (personId=5) confirm-match is enabled immediately", async () => {
  server.use(
    http.get(`*/api/people/searches/${SEARCH_ID}`, () => makeReadySearch()),
  );

  render(
    <MatchReviewContextTestHarness
      initialSearch={SEARCH_ID}
      modalOpen={true}
      personId={5}
      referenceIds={[7]}
    >
      <ReviewMatchesModal />
    </MatchReviewContextTestHarness>,
  );

  const btn = await screen.findByTestId("confirm-match");
  expect(btn).not.toBeDisabled();
});

// ── (c2) empty referenceIds: confirm always disabled ─────────────────────────

test("confirm-match is disabled when referenceIds is empty (create mode)", async () => {
  server.use(
    http.get(`*/api/people/searches/${SEARCH_ID}`, () => makeReadySearch()),
  );

  render(
    <MatchReviewContextTestHarness
      initialSearch={SEARCH_ID}
      modalOpen={true}
      referenceIds={[]}
    >
      <ReviewMatchesModal />
    </MatchReviewContextTestHarness>,
  );

  // Wait for the modal to render content
  await waitFor(() =>
    expect(screen.getByTestId("confirm-match")).toBeInTheDocument(),
  );

  const btn = screen.getByTestId("confirm-match");
  // Typing a name should NOT unblock the button — empty referenceIds overrides
  const nameInput = screen.getByPlaceholderText("Enter a name");
  fireEvent.change(nameInput, { target: { value: "Alice" } });
  expect(btn).toBeDisabled();
});

test("confirm-match is disabled when referenceIds is empty (enrich mode)", async () => {
  server.use(
    http.get(`*/api/people/searches/${SEARCH_ID}`, () => makeReadySearch()),
  );

  render(
    <MatchReviewContextTestHarness
      initialSearch={SEARCH_ID}
      modalOpen={true}
      personId={5}
      referenceIds={[]}
    >
      <ReviewMatchesModal />
    </MatchReviewContextTestHarness>,
  );

  await waitFor(() =>
    expect(screen.getByTestId("confirm-match")).toBeInTheDocument(),
  );

  expect(screen.getByTestId("confirm-match")).toBeDisabled();
});

// ── (d) selection resets when searchId changes ───────────────────────────────

test("selectedMap resets when the active search changes", async () => {
  server.use(
    http.get("*/api/people/searches/1", () => makeReadySearch()),
    http.get("*/api/people/searches/2", () => makeReadySearch()),
  );

  render(
    <MatchReviewContextTestHarness
      initialSearch={1}
      modalOpen={true}
      referenceIds={[7]}
    >
      <WithNav search="2" />
      <ReviewMatchesModal />
    </MatchReviewContextTestHarness>,
  );

  // Wait for the cluster tile to appear and select it
  await waitFor(() =>
    expect(screen.getByText("Detected faces")).toBeInTheDocument(),
  );
  const tile = await screen.findByRole("button", { name: /select candidate/i });
  fireEvent.click(tile);
  expect(tile).toHaveAttribute("aria-pressed", "true");

  // Navigate to a new search — selection should clear.
  // Re-query the tile after navigation to pick up the fresh render.
  fireEvent.click(screen.getByTestId("nav-helper"));
  await waitFor(() => {
    const freshTile = screen.getByRole("button", { name: /select candidate/i });
    expect(freshTile).toHaveAttribute("aria-pressed", "false");
  });
});
