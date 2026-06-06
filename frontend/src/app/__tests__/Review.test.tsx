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
  fireEvent.mouseDown(screen.getByText("Mom"));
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

import { within } from "@testing-library/react";

test("409 toast has no Undo button", async () => {
  server.use(http.post("/api/clusters/1/not-a-person", () =>
    HttpResponse.json({ ok: false, error: { code: "cluster_superseded", message: "stale" } }, { status: 409 })));
  renderReview();
  fireEvent.click(await screen.findByRole("button", { name: /not a person/i }));
  expect(await screen.findByText(/changed|reload/i)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /undo/i })).toBeNull();
});

test("clicking Undo calls the API and clears the toast", async () => {
  let undone = false;
  server.use(http.post("/api/actions/undo", () => { undone = true;
    return HttpResponse.json({ ok: true, data: { undone: "name" } }); }));
  renderReview();
  fireEvent.click(await screen.findByRole("button", { name: /not a person/i }));
  fireEvent.click(await screen.findByRole("button", { name: /undo/i }));
  await waitFor(() => expect(undone).toBe(true));
  await waitFor(() => expect(screen.queryByRole("button", { name: /undo/i })).toBeNull());
});

test("eject sends the bumped cluster version on the second eject", async () => {
  let version = 1;
  const ejectVersions: number[] = [];
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({ ok: true, data: { items: [
        { cluster_id: 1, version, size: 5, status: "unreviewed", sample_crops: [] },
      ], next_cursor: null } })),
    http.post("/api/clusters/1/eject", async ({ request }) => {
      const b = (await request.json()) as { version: number };
      ejectVersions.push(b.version);
      version += 1;   // cluster stays unreviewed, version bumps
      return HttpResponse.json({ ok: true, data: { undo_token: "t", ejected: 1 } });
    }),
  );
  renderReview();
  const grid = await screen.findByTestId("face-grid");
  fireEvent.click((await within(grid).findAllByRole("button"))[0]);   // select a face (wait for crops)
  fireEvent.click(screen.getByRole("button", { name: /remove .*selected/i }));
  await waitFor(() => expect(ejectVersions).toEqual([1]));
  const grid2 = await screen.findByTestId("face-grid");
  fireEvent.click((await within(grid2).findAllByRole("button"))[0]);  // re-select after reload
  fireEvent.click(screen.getByRole("button", { name: /remove .*selected/i }));
  await waitFor(() => expect(ejectVersions).toEqual([1, 2]));         // picked up the bumped version
});
