/**
 * Settings rebuild UX — typed confirm + progress badge.
 * Retargeted from feat/rebuild-redesign's Settings.rebuild.test.tsx
 * to master's sub-route component: settings/SourcesSettings.tsx.
 *
 * Covers:
 * 1. Rebuild confirm button is disabled until user types "REBUILD".
 * 2. Confirming calls the rebuild API with {mode:"rescan", confirm:"REBUILD"}.
 * 3. While a rebuild is active, the source row shows a "rebuilding" badge
 *    and the Rebuild button is disabled.
 */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { describe, expect, test } from "vitest";
import { server } from "../../../mocks/server";
import { SourcesSettings } from "../SourcesSettings";

function renderSources() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <SourcesSettings />
    </QueryClientProvider>,
  );
}

describe("Settings rebuild typed-confirm", () => {
  test("Rebuild confirm button is disabled until 'REBUILD' is typed", async () => {
    renderSources();

    // Open the rebuild dialog
    fireEvent.click(await screen.findByRole("button", { name: "Rebuild" }));

    // The confirm button should be disabled initially
    const confirmBtn = await screen.findByRole("button", {
      name: "Rebuild source",
    });
    expect(confirmBtn).toBeDisabled();

    // Typing wrong text keeps it disabled
    const input = screen.getByPlaceholderText("Type REBUILD to confirm");
    fireEvent.change(input, { target: { value: "rebuild" } });
    expect(confirmBtn).toBeDisabled();

    // Type correct value
    fireEvent.change(input, { target: { value: "REBUILD" } });
    expect(confirmBtn).not.toBeDisabled();
  });

  test("confirming calls the rebuild API with confirm='REBUILD'", async () => {
    let capturedBody: unknown = null;
    server.use(
      http.post("/api/sources/1/rebuild", async ({ request }) => {
        capturedBody = await request.json();
        return HttpResponse.json({
          ok: true,
          data: { job_id: 42, status: "rebuild_purging" },
        });
      }),
      http.get("/api/sources/1/rebuild", () =>
        HttpResponse.json({
          ok: true,
          data: {
            status: "rebuild_purging",
            op_job_id: 42,
            videos_total: 5,
            videos_ready: 0,
            paused_reason: null,
          },
        }),
      ),
    );

    renderSources();

    // Open dialog
    fireEvent.click(await screen.findByRole("button", { name: "Rebuild" }));

    // Type REBUILD in the confirm input
    const input = await screen.findByPlaceholderText("Type REBUILD to confirm");
    fireEvent.change(input, { target: { value: "REBUILD" } });

    // Click confirm
    const confirmBtn = screen.getByRole("button", { name: "Rebuild source" });
    expect(confirmBtn).not.toBeDisabled();
    fireEvent.click(confirmBtn);

    await waitFor(() =>
      expect(capturedBody).toEqual({ mode: "rescan", confirm: "REBUILD" }),
    );
  });

  test("while rebuild is active, row shows a rebuilding badge and Rebuild button is disabled", async () => {
    // Source status returned as rebuild_purging from sources list
    server.use(
      http.get("/api/sources", () =>
        HttpResponse.json({
          ok: true,
          data: {
            items: [
              {
                id: 1,
                label: "Home videos",
                root_path: "/media/home",
                type: "local",
                status: "rebuild_purging",
              },
            ],
          },
        }),
      ),
      http.get("/api/sources/1/rebuild", () =>
        HttpResponse.json({
          ok: true,
          data: {
            status: "rebuild_purging",
            op_job_id: 42,
            videos_total: 10,
            videos_ready: 2,
            paused_reason: null,
          },
        }),
      ),
    );

    renderSources();

    // Should show a rebuilding badge
    await waitFor(() =>
      expect(screen.getByText(/rebuilding/i)).toBeInTheDocument(),
    );

    // Rebuild button should be disabled while active
    const rebuildBtn = screen.getByRole("button", { name: "Rebuild" });
    expect(rebuildBtn).toBeDisabled();
  });
});
