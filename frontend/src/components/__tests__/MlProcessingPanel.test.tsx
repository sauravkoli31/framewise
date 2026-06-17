import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { expect, test } from "vitest";
import { server } from "../../mocks/server";
import { MlProcessingPanel } from "../MlProcessingPanel";

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MlProcessingPanel />
    </QueryClientProvider>,
  );
}

/** Wait until the ml-config query has resolved and state has been hydrated. */
async function waitForHydration() {
  await waitFor(() => {
    expect(
      document.querySelector("[data-hydrated='true']"),
    ).toBeInTheDocument();
  });
}

test("shows the current mode and toggles to remote", async () => {
  renderPanel();
  // Wait for initial data load so the useEffect hydration has fired before we click.
  await waitForHydration();
  expect(screen.getByRole("button", { name: /Local/i })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /Remote/i }));
  // remote inputs appear after state update
  await waitFor(() =>
    expect(screen.getByPlaceholderText(/http/i)).toBeInTheDocument(),
  );
});

test("test-connection surfaces the remote hardware label", async () => {
  server.use(
    http.post("*/api/ml-config/test", () =>
      HttpResponse.json({
        ok: true,
        data: {
          ok: true,
          hardware: { active_label: "NVIDIA GPU (CUDA)" },
          error: null,
        },
      }),
    ),
  );
  renderPanel();
  await waitForHydration();
  fireEvent.click(screen.getByRole("button", { name: /Remote/i }));
  await waitFor(() => screen.getByRole("button", { name: /Test connection/i }));
  fireEvent.click(screen.getByRole("button", { name: /Test connection/i }));
  await waitFor(() =>
    expect(screen.getByText(/NVIDIA GPU \(CUDA\)/)).toBeInTheDocument(),
  );
});
