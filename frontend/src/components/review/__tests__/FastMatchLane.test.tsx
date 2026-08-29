import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import type { ClusterReviewItem, Suggestion } from "../../../lib/api/models";
import { FastMatchLane } from "../FastMatchLane";

function item(id: number, suggestion?: Suggestion): ClusterReviewItem {
  return {
    cluster_id: id,
    version: 1,
    size: 4,
    faces: 3,
    status: "unreviewed",
    sample_crops: [],
    hero_sha: null,
    videos: 2,
    suggestions: suggestion ? [suggestion] : [],
  };
}

test("shows only strong and likely top suggestions", () => {
  render(
    <FastMatchLane
      items={[
        item(1, {
          person_id: 1,
          name: "Mom",
          score: 0.9,
          confidence: "strong",
        }),
        item(2, {
          person_id: 2,
          name: "Dad",
          score: 0.8,
          confidence: "likely",
        }),
        item(3, {
          person_id: 3,
          name: "Sam",
          score: 0.6,
          confidence: "possible",
        }),
        item(4),
      ]}
      onConfirm={vi.fn()}
      onOpen={vi.fn()}
    />,
  );
  expect(screen.getAllByTestId("fast-match-card")).toHaveLength(2);
  expect(screen.getByText("Mom")).toBeInTheDocument();
  expect(screen.queryByText("Sam")).not.toBeInTheDocument();
});

test("shows face and path-name evidence as separate pills", () => {
  const suggestion = {
    person_id: 1,
    name: "Alice Smith",
    score: 0.41,
    confidence: "likely",
    match_reasons: ["face", "path_name"],
  } as Suggestion;
  render(
    <FastMatchLane
      items={[item(1, suggestion)]}
      onConfirm={vi.fn()}
      onOpen={vi.fn()}
    />,
  );
  expect(screen.getByText("Face match · Likely")).toBeInTheDocument();
  expect(screen.getByText("Path name match")).toBeInTheDocument();
});

test("confirms one card and opens evidence", async () => {
  const resolve: { current?: () => void } = {};
  const onConfirm = vi.fn(
    () =>
      new Promise<void>((done) => {
        resolve.current = done;
      }),
  );
  const onOpen = vi.fn();
  render(
    <FastMatchLane
      items={[
        item(1, {
          person_id: 1,
          name: "Mom",
          score: 0.9,
          confidence: "strong",
        }),
        item(2, {
          person_id: 2,
          name: "Dad",
          score: 0.8,
          confidence: "likely",
        }),
      ]}
      onConfirm={onConfirm}
      onOpen={onOpen}
    />,
  );
  fireEvent.click(
    screen.getByRole("button", { name: /confirm mom for group 1/i }),
  );
  expect(
    screen.getByRole("button", { name: /confirm dad for group 2/i }),
  ).toBeEnabled();
  resolve.current?.();
  await waitFor(() =>
    expect(onConfirm).toHaveBeenCalledWith(
      expect.objectContaining({ cluster_id: 1 }),
    ),
  );
  fireEvent.click(
    screen.getByRole("button", { name: /review evidence for dad/i }),
  );
  expect(onOpen).toHaveBeenCalledWith(2);
});
