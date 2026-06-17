import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { server } from "../../mocks/server";
import { JobsIndicator } from "../JobsIndicator";

function renderInd() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <JobsIndicator />
    </QueryClientProvider>,
  );
}

test("shows active work when queued/running > 0", async () => {
  server.use(
    http.get("/api/jobs/summary", () =>
      HttpResponse.json({
        ok: true,
        data: {
          totals: { queued: 2, running: 1, done: 5, failed: 0 },
          jobs: [],
        },
      }),
    ),
  );
  renderInd();
  expect(await screen.findByText(/3 processing/i)).toBeInTheDocument();
});

test("shows idle when nothing queued/running", async () => {
  server.use(
    http.get("/api/jobs/summary", () =>
      HttpResponse.json({
        ok: true,
        data: {
          totals: { queued: 0, running: 0, done: 9, failed: 0 },
          jobs: [],
        },
      }),
    ),
  );
  renderInd();
  expect(await screen.findByText(/idle/i)).toBeInTheDocument();
});
