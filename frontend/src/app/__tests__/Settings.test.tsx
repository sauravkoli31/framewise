import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { Settings } from "../Settings";

function renderSettings() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><Settings /></QueryClientProvider>);
}

test("lists sources and can add one", async () => {
  let added: unknown = null;
  server.use(http.post("/api/sources", async ({ request }) => {
    added = await request.json();
    return HttpResponse.json({ ok: true, data: { id: 2, label: "Trips", root_path: "/media/trips",
      type: "local", status: "pending" } });
  }));
  renderSettings();
  expect(await screen.findByText("Home videos")).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText(/folder/i), { target: { value: "trips" } });
  fireEvent.change(screen.getByLabelText(/label/i), { target: { value: "Trips" } });
  fireEvent.click(screen.getByRole("button", { name: /add source/i }));
  await waitFor(() => expect(added).toEqual({ sub_path: "trips", label: "Trips" }));
});

test("scan button enqueues a scan", async () => {
  let scanned = false;
  server.use(http.post("/api/sources/1/scan", () => { scanned = true;
    return HttpResponse.json({ ok: true, data: { queued: true } }); }));
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Scan" }));  // exact: not "Rescan"
  await waitFor(() => expect(scanned).toBe(true));
});

test("delete source calls the API after confirm", async () => {
  let deleted = false;
  vi.spyOn(window, "confirm").mockReturnValue(true);
  server.use(http.delete("/api/sources/1", () => { deleted = true;
    return HttpResponse.json({ ok: true, data: { deleted: true } }); }));
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  await waitFor(() => expect(deleted).toBe(true));
  vi.restoreAllMocks();
});

test("rescan source calls the API after confirm", async () => {
  let rescanned = false;
  vi.spyOn(window, "confirm").mockReturnValue(true);
  server.use(http.post("/api/sources/1/rescan", () => { rescanned = true;
    return HttpResponse.json({ ok: true, data: { rescanned: true } }); }));
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Rescan" }));
  await waitFor(() => expect(rescanned).toBe(true));
  vi.restoreAllMocks();
});

test("delete is a no-op when not confirmed", async () => {
  let deleted = false;
  vi.spyOn(window, "confirm").mockReturnValue(false);
  server.use(http.delete("/api/sources/1", () => { deleted = true;
    return HttpResponse.json({ ok: true, data: { deleted: true } }); }));
  renderSettings();
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  await new Promise((r) => setTimeout(r, 30));
  expect(deleted).toBe(false);
  vi.restoreAllMocks();
});
