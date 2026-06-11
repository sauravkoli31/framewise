import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { Review } from "../Review";

function renderReview() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={client}><Review /></QueryClientProvider>);
}

/** A queue with N clusters (single page). */
function queueOf(...clusters: Array<{ id: number; version?: number; size?: number }>) {
  return http.get("/api/clusters/review", () =>
    HttpResponse.json({ ok: true, data: {
      items: clusters.map((c) => ({
        cluster_id: c.id, version: c.version ?? 1, size: c.size ?? 5,
        status: "unreviewed", sample_crops: [], hero_sha: null, videos: 1,
      })),
      next_cursor: null, total: clusters.length,
    } }));
}

test("shows the head cluster's faces and the name combobox", async () => {
  renderReview();
  expect(await screen.findByTestId("face-grid")).toBeInTheDocument();
  expect(screen.getByRole("combobox")).toBeInTheDocument();
});

test("all faces start selected; clicking toggles one off", async () => {
  renderReview();
  const grid = await screen.findByTestId("face-grid");
  await waitFor(() =>
    expect(within(grid).getAllByRole("button").every((b) => b.getAttribute("aria-pressed") === "true")).toBe(true));
  fireEvent.click(within(grid).getAllByRole("button")[0]);
  expect(within(grid).getAllByRole("button")[0]).toHaveAttribute("aria-pressed", "false");
  expect(screen.getByTestId("selection-count")).toHaveTextContent("1 of 2 selected");
});

test("bulk tools: deselect all, select all, invert", async () => {
  renderReview();
  await screen.findByTestId("face-grid");
  await waitFor(() => expect(screen.getByTestId("selection-count")).toHaveTextContent("2 of 2 selected"));

  fireEvent.click(screen.getByRole("button", { name: /deselect all/i }));
  expect(screen.getByTestId("selection-count")).toHaveTextContent("0 of 2 selected");

  fireEvent.click(screen.getByRole("button", { name: /^select all$/i }));
  expect(screen.getByTestId("selection-count")).toHaveTextContent("2 of 2 selected");

  fireEvent.click(within(screen.getByTestId("face-grid")).getAllByRole("button")[0]); // 1 of 2
  fireEvent.click(screen.getByRole("button", { name: /invert/i }));                    // flip -> 1 of 2
  expect(screen.getByTestId("selection-count")).toHaveTextContent("1 of 2 selected");
  // The previously-deselected face is now selected.
  expect(within(screen.getByTestId("face-grid")).getAllByRole("button")[0]).toHaveAttribute("aria-pressed", "true");
});

test("keyboard 'A' selects all", async () => {
  renderReview();
  await screen.findByTestId("face-grid");
  await waitFor(() => expect(screen.getByTestId("selection-count")).toHaveTextContent("2 of 2 selected"));
  fireEvent.click(screen.getByRole("button", { name: /deselect all/i }));
  expect(screen.getByTestId("selection-count")).toHaveTextContent("0 of 2 selected");
  fireEvent.keyDown(document.body, { key: "a" });
  await waitFor(() => expect(screen.getByTestId("selection-count")).toHaveTextContent("2 of 2 selected"));
});

test("loads ALL faces by paging through the cursor (no 50-cap)", async () => {
  server.use(
    http.get("/api/clusters/:cid/faces", ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      if (!cursor) {
        return HttpResponse.json({ ok: true, data: {
          faces: [{ id: 1, crop_sha: "a", det_score: 1 }, { id: 2, crop_sha: "b", det_score: 1 }],
          next_cursor: "p2",
        } });
      }
      return HttpResponse.json({ ok: true, data: {
        faces: [{ id: 3, crop_sha: "c", det_score: 1 }], next_cursor: null,
      } });
    }),
  );
  renderReview();
  const grid = await screen.findByTestId("face-grid");
  await waitFor(() => expect(within(grid).getAllByRole("button")).toHaveLength(3));
  await waitFor(() => expect(screen.getByTestId("selection-count")).toHaveTextContent("3 of 3 selected"));
});

test("Merge: matching an existing person posts person_id + face_ids and toasts undo", async () => {
  let named: unknown = null;
  server.use(http.post("/api/clusters/1/name", async ({ request }) => {
    named = await request.json();
    return HttpResponse.json({ ok: true, data: { undo_token: "t1", person_id: 1, cluster_version: 2 } });
  }));
  renderReview();
  await screen.findByTestId("face-grid");
  await waitFor(() => expect(screen.getByTestId("selection-count")).toHaveTextContent("2 of 2 selected"));
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Mom" } });
  fireEvent.click(await screen.findByRole("button", { name: /merge into mom/i }));
  await waitFor(() => expect(named).toEqual({ version: 1, person_id: 1, face_ids: [1, 2] }));
  expect(await screen.findByRole("button", { name: /undo/i })).toBeInTheDocument();
});

test("Name new: deselecting a face passes only the selected face_ids on confirm", async () => {
  let named: unknown = null;
  server.use(http.post("/api/clusters/1/name", async ({ request }) => {
    named = await request.json();
    return HttpResponse.json({ ok: true, data: { undo_token: "t1", person_id: 9, cluster_version: 2 } });
  }));
  renderReview();
  const grid = await screen.findByTestId("face-grid");
  await waitFor(() => expect(screen.getByTestId("selection-count")).toHaveTextContent("2 of 2 selected"));
  fireEvent.click(within(grid).getAllByRole("button")[1]);   // deselect face 2
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Newbie" } });
  fireEvent.click(screen.getByRole("button", { name: /name 1 selected/i }));
  await waitFor(() => expect(named).toEqual({ version: 1, name: "Newbie", face_ids: [1] }));
});

test("keyboard pick: ArrowDown + Enter merges the highlighted person with face_ids", async () => {
  let named: unknown = null;
  server.use(http.post("/api/clusters/1/name", async ({ request }) => {
    named = await request.json();
    return HttpResponse.json({ ok: true, data: { undo_token: "t1", person_id: 1, cluster_version: 2 } });
  }));
  renderReview();
  await screen.findByTestId("face-grid");
  await waitFor(() => expect(screen.getByTestId("selection-count")).toHaveTextContent("2 of 2 selected"));
  const input = screen.getByRole("combobox");
  fireEvent.change(input, { target: { value: "Mom" } });
  fireEvent.keyDown(input, { key: "ArrowDown" });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(named).toEqual({ version: 1, person_id: 1, face_ids: [1, 2] }));
});

test("Same as previous: after naming, a one-click quick action re-uses that person", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  server.use(
    http.post("/api/clusters/:cid/name", async ({ request }) => {
      bodies.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json({ ok: true, data: { undo_token: "t", person_id: 1, cluster_version: 2 } });
    }),
    queueOf({ id: 1 }, { id: 2 }),
  );
  renderReview();
  await screen.findByTestId("face-grid");
  // Name cluster 1 -> Mom.
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Mom" } });
  fireEvent.click(await screen.findByRole("button", { name: /merge into mom/i }));
  await waitFor(() => expect(bodies.length).toBe(1));
  // The quick action now appears; click it for the next cluster.
  const same = await screen.findByRole("button", { name: /same as "mom"/i });
  fireEvent.click(same);
  await waitFor(() => expect(bodies.length).toBe(2));
  expect(bodies[1]).toMatchObject({ person_id: 1 });
});

test("Skip advances to the next group without a server call; Skipped menu jumps back", async () => {
  server.use(queueOf({ id: 1, size: 4 }, { id: 2, size: 9 }));
  renderReview();
  await screen.findByTestId("face-grid");
  const nav = screen.getByTestId("review-nav");
  expect(within(nav).getByText(/group 1 of 2/i)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /^skip/i }));
  expect(within(nav).getByText(/group 2 of 2/i)).toBeInTheDocument();

  // The Skipped menu now lists cluster 1; jump back to it.
  fireEvent.click(screen.getByRole("button", { name: /skipped \(1\)/i }));
  fireEvent.click(screen.getByRole("menuitem", { name: /group 1/i }));
  expect(within(nav).getByText(/group 1 of 2/i)).toBeInTheDocument();
});

test("prev/next navigation moves the pointer", async () => {
  server.use(queueOf({ id: 1 }, { id: 2 }));
  renderReview();
  await screen.findByTestId("face-grid");
  const nav = screen.getByTestId("review-nav");
  expect(within(nav).getByText(/group 1 of 2/i)).toBeInTheDocument();
  fireEvent.click(within(nav).getByRole("button", { name: /next group/i }));
  expect(within(nav).getByText(/group 2 of 2/i)).toBeInTheDocument();
  fireEvent.click(within(nav).getByRole("button", { name: /previous group/i }));
  expect(within(nav).getByText(/group 1 of 2/i)).toBeInTheDocument();
});

test("Not a person posts and toasts", async () => {
  let hit = false;
  server.use(http.post("/api/clusters/1/not-a-person", () => { hit = true;
    return HttpResponse.json({ ok: true, data: { undo_token: "t2" } }); }));
  renderReview();
  await screen.findByTestId("face-grid");
  fireEvent.click(screen.getByRole("button", { name: /not a person/i }));
  await waitFor(() => expect(hit).toBe(true));
});

test("a 409 reloads the queue and toasts without an undo", async () => {
  server.use(http.post("/api/clusters/1/not-a-person", () =>
    HttpResponse.json({ ok: false, error: { code: "cluster_superseded", message: "stale" } }, { status: 409 })));
  renderReview();
  await screen.findByTestId("face-grid");
  fireEvent.click(screen.getByRole("button", { name: /not a person/i }));
  expect(await screen.findByText(/changed|moved on|reload/i)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /undo/i })).toBeNull();
});

test("empty queue shows the all-caught-up state", async () => {
  server.use(http.get("/api/clusters/review", () =>
    HttpResponse.json({ ok: true, data: { items: [], next_cursor: null, total: 0 } })));
  renderReview();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});

test("clicking Undo calls the API and clears the toast", async () => {
  let undone = false;
  server.use(http.post("/api/actions/undo", () => { undone = true;
    return HttpResponse.json({ ok: true, data: { undone: "name" } }); }));
  renderReview();
  await screen.findByTestId("face-grid");
  fireEvent.click(screen.getByRole("button", { name: /not a person/i }));
  fireEvent.click(await screen.findByRole("button", { name: /undo/i }));
  await waitFor(() => expect(undone).toBe(true));
  await waitFor(() => expect(screen.queryByRole("button", { name: /undo/i })).toBeNull());
});
