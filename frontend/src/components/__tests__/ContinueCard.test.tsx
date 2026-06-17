import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";
import { server } from "../../mocks/server";
import { ContinueCard } from "../ContinueCard";

function renderCard(ui: ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

test("renders the resume card with title and Continue label", async () => {
  server.use(
    http.get("*/api/library/continue", () =>
      HttpResponse.json({
        ok: true,
        data: {
          item: {
            id: 7,
            filename: "Rooftop Set.mp4",
            thumb_sha: null,
            duration: 100,
            position_s: 42,
            people: [],
          },
        },
      }),
    ),
  );
  renderCard(<ContinueCard />);
  expect(await screen.findByText("Rooftop Set.mp4")).toBeInTheDocument();
  expect(screen.getByText(/continue watching/i)).toBeInTheDocument();
  expect(screen.getByTestId("continue-card")).toHaveAttribute(
    "href",
    "/library/7",
  );
});

test("renders nothing when there is no in-progress video", async () => {
  let resolved = false;
  server.use(
    http.get("*/api/library/continue", () => {
      resolved = true;
      return HttpResponse.json({ ok: true, data: { item: null } });
    }),
  );
  const { container } = renderCard(<ContinueCard />);
  await waitFor(() => expect(resolved).toBe(true)); // query has settled
  expect(container.querySelector('[data-testid="continue-card"]')).toBeNull();
});
