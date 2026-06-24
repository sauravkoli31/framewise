import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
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

function withUnavailableSource() {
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
              status: "idle",
            },
            {
              id: 2,
              label: "NAS Movies",
              root_path: "/mnt/nas/movies",
              type: "local",
              status: "unavailable",
            },
          ],
        },
      }),
    ),
  );
}

test("lists sources and can add one", async () => {
  let added: unknown = null;
  server.use(
    http.post("/api/sources", async ({ request }) => {
      added = await request.json();
      return HttpResponse.json({
        ok: true,
        data: {
          id: 2,
          label: "Trips",
          root_path: "/media/trips",
          type: "local",
          status: "pending",
        },
      });
    }),
  );
  renderSources();
  expect(await screen.findByText("Home videos")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText(/folder/i), {
    target: { value: "trips" },
  });
  fireEvent.change(screen.getByLabelText(/label/i), {
    target: { value: "Trips" },
  });
  fireEvent.click(screen.getByRole("button", { name: /add source/i }));
  await waitFor(() =>
    expect(added).toEqual({ sub_path: "trips", label: "Trips" }),
  );
});

test("add-source form submits an absolute path verbatim", async () => {
  let added: unknown = null;
  server.use(
    http.post("/api/sources", async ({ request }) => {
      added = await request.json();
      return HttpResponse.json({
        ok: true,
        data: {
          id: 3,
          label: "Movies",
          root_path: "/media/movies",
          type: "local",
          status: "pending",
        },
      });
    }),
  );
  renderSources();
  expect(await screen.findByLabelText(/folder path/i)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText(/folder path/i), {
    target: { value: "/media/movies" },
  });
  fireEvent.change(screen.getByLabelText(/label/i), {
    target: { value: "Movies" },
  });
  fireEvent.click(screen.getByRole("button", { name: /add source/i }));
  await waitFor(() =>
    expect(added).toEqual({ sub_path: "/media/movies", label: "Movies" }),
  );
});

test("unavailable source renders a visible warning hint", async () => {
  withUnavailableSource();
  renderSources();
  expect(await screen.findByText("NAS Movies")).toBeInTheDocument();
  const hint = await screen.findByText(
    /path not reachable|not reachable|unavailable/i,
  );
  expect(hint.className).toMatch(/amber/);
});

test("rescan button enqueues an incremental scan (no confirm)", async () => {
  let scanned = false;
  server.use(
    http.post("/api/sources/1/rescan", () => {
      scanned = true;
      return HttpResponse.json({ ok: true, data: { queued: true } });
    }),
  );
  renderSources();
  fireEvent.click(await screen.findByRole("button", { name: "Rescan" }));
  await waitFor(() => expect(scanned).toBe(true));
});

test("delete source calls the API after in-app confirm", async () => {
  let deleted = false;
  server.use(
    http.delete("/api/sources/1", () => {
      deleted = true;
      return HttpResponse.json({ ok: true, data: { deleted: true } });
    }),
  );
  renderSources();
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  fireEvent.click(await screen.findByRole("button", { name: "Delete source" }));
  await waitFor(() => expect(deleted).toBe(true));
});

test("rebuild source calls the API after typed confirm ('REBUILD')", async () => {
  let rebuilt = false;
  server.use(
    http.post("/api/sources/1/rebuild", () => {
      rebuilt = true;
      return HttpResponse.json({
        ok: true,
        data: { job_id: 1, status: "rebuild_purging" },
      });
    }),
    http.get("/api/sources/1/rebuild", () =>
      HttpResponse.json({
        ok: true,
        data: {
          status: "rebuild_purging",
          op_job_id: 1,
          videos_total: 5,
          videos_ready: 0,
          paused_reason: null,
        },
      }),
    ),
  );
  renderSources();
  fireEvent.click(await screen.findByRole("button", { name: "Rebuild" }));
  // Confirm button starts disabled (typed-confirm gate)
  const confirmBtn = await screen.findByRole("button", {
    name: "Rebuild source",
  });
  expect(confirmBtn).toBeDisabled();
  // Type the magic word
  fireEvent.change(screen.getByPlaceholderText("Type REBUILD to confirm"), {
    target: { value: "REBUILD" },
  });
  expect(confirmBtn).not.toBeDisabled();
  fireEvent.click(confirmBtn);
  await waitFor(() => expect(rebuilt).toBe(true));
});

test("delete is a no-op when the dialog is cancelled", async () => {
  let deleted = false;
  server.use(
    http.delete("/api/sources/1", () => {
      deleted = true;
      return HttpResponse.json({ ok: true, data: { deleted: true } });
    }),
  );
  renderSources();
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
  await new Promise((r) => setTimeout(r, 30));
  expect(deleted).toBe(false);
});
