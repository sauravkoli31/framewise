import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";
import { server } from "../../mocks/server";
import { PersonReviewBanner } from "../PersonReviewBanner";

function renderBanner(personId: number) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <PersonReviewBanner personId={personId} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

test("shows count, name, and a CTA to the filtered review when candidates exist", async () => {
  server.use(
    http.get("*/api/people", () =>
      HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              id: 3,
              name: "Mom",
              cover_face_id: null,
              cover_crop_sha: null,
              video_count: 5,
            },
          ],
        },
      }),
    ),
    http.get("*/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 2 },
      }),
    ),
  );
  renderBanner(3);
  const banner = await screen.findByTestId("person-review-banner");
  expect(banner).toHaveTextContent("2 more face groups look like Mom");
  expect(screen.getByRole("link", { name: /review them/i })).toHaveAttribute(
    "href",
    "/review?person=3",
  );
});

test("renders nothing when there are no candidates", async () => {
  let reviewCalls = 0;
  server.use(
    http.get("*/api/people", () =>
      HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              id: 3,
              name: "Mom",
              cover_face_id: null,
              cover_crop_sha: null,
              video_count: 5,
            },
          ],
        },
      }),
    ),
    http.get("*/api/clusters/review", () => {
      reviewCalls += 1;
      return HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 0 },
      });
    }),
  );
  renderBanner(3);
  // Wait until the review query has resolved (total 0), then assert the banner stays absent.
  await waitFor(() => expect(reviewCalls).toBeGreaterThan(0));
  expect(screen.queryByTestId("person-review-banner")).not.toBeInTheDocument();
});
