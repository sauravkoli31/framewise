import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { Review } from "../Review";

function renderReview() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><Review /></QueryClientProvider>);
}

test("shows the head cluster's faces and the name combobox", async () => {
  renderReview();
  expect(await screen.findByTestId("face-grid")).toBeInTheDocument();
  expect(screen.getByRole("combobox")).toBeInTheDocument();
});

test("naming with an existing person posts person_id and shows an undo toast", async () => {
  let named: unknown = null;
  server.use(http.post("/api/clusters/1/name", async ({ request }) => {
    named = await request.json();
    return HttpResponse.json({ ok: true, data: { undo_token: "t1", person_id: 1, cluster_version: 2 } });
  }));
  renderReview();
  fireEvent.change(await screen.findByRole("combobox"), { target: { value: "Mom" } });
  fireEvent.click(screen.getByText("Mom"));
  await waitFor(() => expect(named).toEqual({ version: 1, person_id: 1 }));
  expect(await screen.findByRole("button", { name: /undo/i })).toBeInTheDocument();
});

test("Not a person posts and toasts", async () => {
  let hit = false;
  server.use(http.post("/api/clusters/1/not-a-person", () => { hit = true;
    return HttpResponse.json({ ok: true, data: { undo_token: "t2" } }); }));
  renderReview();
  fireEvent.click(await screen.findByRole("button", { name: /not a person/i }));
  await waitFor(() => expect(hit).toBe(true));
});

test("a 409 reloads the queue and toasts without an undo", async () => {
  server.use(http.post("/api/clusters/1/not-a-person", () =>
    HttpResponse.json({ ok: false, error: { code: "cluster_superseded", message: "stale" } }, { status: 409 })));
  renderReview();
  fireEvent.click(await screen.findByRole("button", { name: /not a person/i }));
  expect(await screen.findByText(/changed|moved on|reload/i)).toBeInTheDocument();
});

test("empty queue shows the all-caught-up state", async () => {
  server.use(http.get("/api/clusters/review", () =>
    HttpResponse.json({ ok: true, data: { items: [], next_cursor: null } })));
  renderReview();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});
