import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, type Mock, test, vi } from "vitest";
import type { ClusterReviewItem } from "../../../lib/api/models";
import { PersonMatchCandidates } from "../PersonMatchCandidates";

vi.mock("../../../hooks/queries/review", () => ({
  useReviewQueue: vi.fn(),
  useBulkAssign: vi.fn(),
}));

import { useBulkAssign, useReviewQueue } from "../../../hooks/queries/review";

const CLUSTER_A: ClusterReviewItem = {
  cluster_id: 10,
  version: 2,
  size: 5,
  faces: 5,
  status: "unreviewed",
  hero_sha: "heroA",
  sample_crops: ["cropA1"],
  videos: 3,
  suggestions: [
    { person_id: 1, name: "Mom", score: 0.9, confidence: "strong" },
  ],
};

const CLUSTER_B: ClusterReviewItem = {
  cluster_id: 20,
  version: 1,
  size: 2,
  faces: 2,
  status: "unreviewed",
  hero_sha: null,
  sample_crops: ["cropB1"],
  videos: 1,
  suggestions: [
    { person_id: 1, name: "Mom", score: 0.75, confidence: "possible" },
  ],
};

let mutateMock: Mock;

function renderCandidates(candidates: ClusterReviewItem[], isLoading = false) {
  mutateMock = vi.fn();

  (useReviewQueue as Mock).mockReturnValue({
    items: candidates,
    total: candidates.length,
    isLoading,
  });

  (useBulkAssign as Mock).mockReturnValue({
    mutate: mutateMock,
    isPending: false,
  });

  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });

  return render(
    <QueryClientProvider client={qc}>
      <PersonMatchCandidates personId={1} personName="Mom" />
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

test("renders both candidate tiles when two clusters are returned", () => {
  renderCandidates([CLUSTER_A, CLUSTER_B]);

  // ReviewGroupGrid renders data-testid="review-grid" with two review-tile children
  expect(screen.getByTestId("review-grid")).toBeInTheDocument();
  const tiles = screen.getAllByTestId("review-tile");
  expect(tiles).toHaveLength(2);
});

test("confirm-matches button is disabled when nothing is selected", () => {
  renderCandidates([CLUSTER_A, CLUSTER_B]);

  const btn = screen.getByTestId("confirm-matches");
  expect(btn).toBeDisabled();
});

test("selecting both clusters then clicking confirm calls bulk.mutate with correct args", () => {
  renderCandidates([CLUSTER_A, CLUSTER_B]);

  // Select both tiles via the select-button overlays
  const selectBtns = screen.getAllByTestId("review-tile-select");
  expect(selectBtns).toHaveLength(2);
  fireEvent.click(selectBtns[0]);
  fireEvent.click(selectBtns[1]);

  const confirmBtn = screen.getByTestId("confirm-matches");
  expect(confirmBtn).not.toBeDisabled();
  fireEvent.click(confirmBtn);

  expect(mutateMock).toHaveBeenCalledTimes(1);
  expect(mutateMock).toHaveBeenCalledWith({
    clusterIds: [CLUSTER_A.cluster_id, CLUSTER_B.cluster_id],
    versions: [CLUSTER_A.version, CLUSTER_B.version],
    personId: 1,
  });
});

test("renders soft empty-state and no confirm button when candidates list is empty", () => {
  renderCandidates([]);

  expect(screen.getByTestId("candidates-empty")).toBeInTheDocument();
  expect(
    screen.getByText(/no likely matches found in your videos yet/i),
  ).toBeInTheDocument();
  expect(screen.queryByTestId("confirm-matches")).not.toBeInTheDocument();
});

test("shows loading indicator while query is pending", () => {
  renderCandidates([], true);

  expect(screen.getByText(/looking for likely matches/i)).toBeInTheDocument();
  expect(screen.queryByTestId("candidates-empty")).not.toBeInTheDocument();
});
