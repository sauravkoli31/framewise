import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { server } from "../../mocks/server";
import { ClusteringQualityCard } from "../ClusteringQualityCard";

function renderCard() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <ClusteringQualityCard />
    </QueryClientProvider>,
  );
}

test("renders the verdict headline, level badge, and key metrics", async () => {
  renderCard();
  // verdict headline + level badge (default handler is level "poor")
  expect(
    await screen.findByText("Grouping is unreliable on this footage"),
  ).toBeInTheDocument();
  expect(screen.getByText("Poor")).toBeInTheDocument();
  // metrics: ungrouped (noise) faces, groups count
  expect(screen.getByText("Ungrouped faces")).toBeInTheDocument();
  expect(screen.getByText("54")).toBeInTheDocument();
  // separation readout (genuine p50 0.47 vs impostor p95 0.48) + overlap flag
  expect(screen.getByText("0.47 vs 0.48")).toBeInTheDocument();
  expect(screen.getByText("distributions overlap")).toBeInTheDocument();
  // poor → AdaFace call-to-action
  expect(screen.getByText(/AdaFace/)).toBeInTheDocument();
});

test("degrades gracefully when cross-video pairs is 0 and percentiles are null (unknown)", async () => {
  server.use(
    http.get("/api/clustering/quality", () =>
      HttpResponse.json({
        ok: true,
        data: {
          persons_total: 4,
          single_video_persons: 4,
          cross_video_pairs: 0,
          genuine_cross_video: { n: 0, p5: null, p50: null, p95: null },
          impostor: { n: 4, p5: null, p50: null, p95: null },
          operating_points: {
            far_1pct: null,
            far_0_1pct: null,
            eer: null,
            genuine_recall_at_far_1pct: null,
            distributions_overlap: false,
            suggested_merge_cos: null,
          },
          noise_faces: 0,
          size2_clusters: 0,
          caveat: "not enough cross-video pairs to measure separation",
          verdict: {
            level: "unknown",
            headline: "Not enough cross-video footage yet",
            detail: "No person appears across two or more videos.",
          },
        },
      }),
    ),
  );
  renderCard();
  expect(
    await screen.findByText("Not enough cross-video footage yet"),
  ).toBeInTheDocument();
  expect(screen.getByText("Unknown")).toBeInTheDocument();
  // separation degrades to em-dashes for null values, no overlap flag, no AdaFace CTA
  expect(screen.getByText("— vs —")).toBeInTheDocument();
  expect(screen.queryByText("distributions overlap")).not.toBeInTheDocument();
  expect(screen.queryByText(/AdaFace/)).not.toBeInTheDocument();
});
