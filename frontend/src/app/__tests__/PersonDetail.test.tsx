import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { afterEach, vi } from "vitest";
import { server } from "../../mocks/server";
import { PersonDetail } from "../PersonDetail";

const virtualizerState = vi.hoisted(() => ({ exposeLastRow: false }));

vi.mock("@tanstack/react-virtual", () => {
  const virtualizer = ({
    count,
    scrollMargin = 0,
  }: {
    count: number;
    scrollMargin?: number;
  }) => ({
    getVirtualItems: () =>
      virtualizerState.exposeLastRow && count > 0
        ? [{ key: count - 1, index: count - 1, start: (count - 1) * 100 }]
        : [],
    getTotalSize: () => count * 100,
    measure: () => {},
    options: { scrollMargin },
  });
  return {
    useVirtualizer: virtualizer,
    useWindowVirtualizer: virtualizer,
  };
});

afterEach(() => {
  virtualizerState.exposeLastRow = false;
});

const PERSON_WITH_REF = {
  id: 1,
  name: "Mom",
  cover_crop_sha: "coversha1",
  references: [
    {
      id: 10,
      crop_sha: "refcropsha1",
      image_sha: "refimgsha1",
      status: "ready",
    },
  ],
  video_count: 3,
  face_count: 12,
};

const PERSON_NO_REF = {
  id: 2,
  name: "Dad",
  cover_crop_sha: null,
  references: [],
  video_count: 0,
  face_count: 0,
};

function mockPersonEndpoint(
  person: typeof PERSON_WITH_REF | typeof PERSON_NO_REF,
) {
  server.use(
    http.get(`/api/people/${person.id}`, () =>
      HttpResponse.json({ ok: true, data: person }),
    ),
  );
}

function renderDetail(personId: number) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const r = createMemoryRouter(
    [{ path: "/people/:id", element: <PersonDetail /> }],
    { initialEntries: [`/people/${personId}`] },
  );
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={r} />
    </QueryClientProvider>,
  );
}

test("renders person name and reference image", async () => {
  mockPersonEndpoint(PERSON_WITH_REF);
  renderDetail(1);

  expect(await screen.findByText("Mom")).toBeInTheDocument();
  // Cover photo should be rendered via artifactUrl("crops", "coversha1")
  const img = await screen.findByRole("img", { name: /Mom/i });
  expect(img).toHaveAttribute("src", "/api/artifacts/crops/coversha1");
});

test("videos grid reuses VideoResults and shows video data", async () => {
  mockPersonEndpoint(PERSON_WITH_REF);
  renderDetail(1);

  // VideoResults renders a data-testid="video-results" container
  await waitFor(() => {
    expect(screen.getByTestId("video-results")).toBeInTheDocument();
  });
});

test("reference-photo management opens on demand", async () => {
  mockPersonEndpoint(PERSON_WITH_REF);
  renderDetail(1);

  await screen.findByText("Mom");

  expect(screen.queryByTestId("photos-panel")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /add reference photo/i }));
  expect(await screen.findByTestId("photos-panel")).toBeInTheDocument();
});

test("delete reference button calls delete API", async () => {
  let deleteCalled = false;
  server.use(
    http.delete("/api/people/1/references/10", () => {
      deleteCalled = true;
      return HttpResponse.json({ ok: true, data: { deleted: true } });
    }),
  );
  mockPersonEndpoint(PERSON_WITH_REF);
  renderDetail(1);

  const btn = await screen.findByRole("button", { name: /delete reference/i });
  fireEvent.click(btn);

  await waitFor(() => expect(deleteCalled).toBe(true));
});

test("no-reference person shows match-candidates section (no dead-end empty state)", async () => {
  // PersonMatchCandidates fetches this person's likely-match clusters; with none,
  // it shows a soft empty state — NOT the old 'upload a reference photo' dead-end.
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 0 },
      }),
    ),
  );
  mockPersonEndpoint(PERSON_NO_REF);
  renderDetail(2);

  expect(
    await screen.findByText(/no likely matches found in your videos yet/i),
  ).toBeInTheDocument();
  expect(screen.queryByText(/no reference photo yet/i)).toBeNull();
});

test("person candidates load a later page, retry its failure, and select its item", async () => {
  virtualizerState.exposeLastRow = true;
  let pageTwoAttempts = 0;
  let bulkBody: unknown = null;
  server.use(
    http.get("/api/clusters/review", ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      if (cursor === "p2" && pageTwoAttempts++ === 0) {
        return HttpResponse.json(
          { ok: false, error: { code: "load_failed", message: "failed" } },
          { status: 500 },
        );
      }
      return HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              cluster_id: cursor === "p2" ? 20 : 10,
              version: cursor === "p2" ? 4 : 3,
              size: 2,
              faces: 2,
              status: "unreviewed",
              sample_crops: [],
              hero_sha: null,
              videos: 1,
            },
          ],
          next_cursor: cursor === "p2" ? null : "p2",
          total: 2,
        },
      });
    }),
    http.post("/api/clusters/bulk-assign", async ({ request }) => {
      bulkBody = await request.json();
      return HttpResponse.json({ ok: true, data: { undo_token: "bulk-1" } });
    }),
  );
  mockPersonEndpoint(PERSON_NO_REF);

  renderDetail(2);

  expect(
    await screen.findByRole("heading", { name: /likely matches for dad/i }),
  ).toHaveTextContent("(2)");
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent(/couldn.t load more groups/i);
  fireEvent.click(within(alert).getByRole("button", { name: /retry/i }));

  const grid = await screen.findByTestId("review-grid");
  await waitFor(() =>
    expect(within(grid).getAllByTestId("review-tile")).toHaveLength(2),
  );
  expect(pageTwoAttempts).toBe(2);
  fireEvent.click(within(grid).getAllByTestId("review-tile-select")[1]);
  fireEvent.click(screen.getByRole("button", { name: /confirm 1 as dad/i }));

  await waitFor(() =>
    expect(bulkBody).toEqual({
      cluster_ids: [20],
      versions: [4],
      person_id: 2,
    }),
  );
});

test("shows 404 state when person not found", async () => {
  server.use(
    http.get("/api/people/999", () =>
      HttpResponse.json({ ok: false, error: "not found" }, { status: 404 }),
    ),
  );
  renderDetail(999);

  expect(await screen.findByText(/person not found/i)).toBeInTheDocument();
});
