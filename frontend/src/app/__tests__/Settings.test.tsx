import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { server } from "../../mocks/server";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { Settings } from "../Settings";

function renderSettings() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <Settings />
      </QueryClientProvider>
    </ThemeProvider>,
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
  renderSettings();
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

test("rescan button enqueues an incremental scan (no confirm)", async () => {
  let scanned = false;
  server.use(
    http.post("/api/sources/1/rescan", () => {
      scanned = true;
      return HttpResponse.json({ ok: true, data: { queued: true } });
    }),
  );
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Rescan" })); // incremental, non-destructive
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
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Delete" })); // list button -> opens dialog
  fireEvent.click(await screen.findByRole("button", { name: "Delete source" })); // dialog confirm
  await waitFor(() => expect(deleted).toBe(true));
});

test("rebuild source calls the API after in-app confirm", async () => {
  let rebuilt = false;
  server.use(
    http.post("/api/sources/1/rebuild", () => {
      rebuilt = true;
      return HttpResponse.json({ ok: true, data: { rebuilt: true } });
    }),
  );
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Rebuild" })); // list button
  fireEvent.click(
    await screen.findByRole("button", { name: "Rebuild source" }),
  ); // dialog confirm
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
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
  await new Promise((r) => setTimeout(r, 30));
  expect(deleted).toBe(false);
});

test("appearance section renders the theme toggle", async () => {
  renderSettings();
  expect(
    await screen.findByRole("button", { name: /toggle light or dark theme/i }),
  ).toBeInTheDocument();
});
