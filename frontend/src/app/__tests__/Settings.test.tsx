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
  fireEvent.click(await screen.findByRole("button", { name: /scan/i }));
  await waitFor(() => expect(scanned).toBe(true));
});
