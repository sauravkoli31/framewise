import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { ReviewGroupGrid } from "../ReviewGroupGrid";

test("shows face and path-name evidence separately on a recommendation", () => {
  render(
    <ReviewGroupGrid
      items={[
        {
          cluster_id: 1,
          version: 1,
          size: 2,
          faces: 2,
          status: "unreviewed",
          sample_crops: [],
          hero_sha: null,
          videos: 1,
          suggestions: [
            {
              person_id: 7,
              name: "Alice Smith",
              score: 0.41,
              confidence: "likely",
              match_reasons: ["face", "path_name"],
            },
          ],
        },
      ]}
      onOpen={vi.fn()}
    />,
  );

  expect(screen.getByTestId("suggestion-hint")).toHaveTextContent(
    "Alice Smith",
  );
  expect(screen.getByText("Face match · Likely")).toBeInTheDocument();
  expect(screen.getByText("Path name match")).toBeInTheDocument();
});
