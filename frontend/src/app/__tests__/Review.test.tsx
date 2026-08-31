import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { HttpResponse, http } from "msw";
import {
  createMemoryRouter,
  MemoryRouter,
  RouterProvider,
} from "react-router-dom";
import { afterEach, vi } from "vitest";
import { Toaster } from "@/components/ui/sonner";
import { server } from "../../mocks/server";
import {
  type LiveIdentityState,
  LiveIdentityTestContext,
} from "../../state/LiveIdentityContext";
import { RecentActionsProvider } from "../../state/RecentActionsContext";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { Review } from "../Review";

const virtualizerState = vi.hoisted(() => ({
  exposeLastRow: false,
  blockEndRange: false,
}));

vi.mock("@tanstack/react-virtual", () => {
  const virtualizer = ({
    count,
    scrollMargin = 0,
  }: {
    count: number;
    scrollMargin?: number;
  }) => ({
    getVirtualItems: () => {
      if (virtualizerState.exposeLastRow && count > 0) {
        return [{ key: count - 1, index: count - 1, start: (count - 1) * 100 }];
      }
      // Keep the first row rendered while presenting an end marker below the
      // valid range. This lets boundary-navigation tests open their sole row
      // without synthesizing a grid-end request in jsdom.
      if (virtualizerState.blockEndRange && count > 0) {
        return [
          { key: 0, index: 0, start: 0 },
          { key: -2, index: -2, start: -200 },
        ];
      }
      return [];
    },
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
  virtualizerState.blockEndRange = false;
});

function renderReview(
  initial = "/",
  initialLive: LiveIdentityState = { active: false, detectedRevision: 0 },
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  let live = initialLive;
  // Toaster must be mounted so sonner's portal is present in the DOM;
  // without it, toast text and Undo buttons are invisible to queries.
  // ThemeProvider is required because Toaster now calls useTheme().
  const view = () => (
    <MemoryRouter initialEntries={[initial]}>
      <ThemeProvider>
        <QueryClientProvider client={client}>
          <RecentActionsProvider>
            <Toaster />
            <LiveIdentityTestContext.Provider value={live}>
              <Review />
            </LiveIdentityTestContext.Provider>
          </RecentActionsProvider>
        </QueryClientProvider>
      </ThemeProvider>
    </MemoryRouter>
  );
  const result = render(view());
  return {
    ...result,
    client,
    rerenderReview: () => result.rerender(view()),
    setLive: (next: LiveIdentityState) => {
      live = next;
      result.rerender(view());
    },
  };
}

/** Open the first grid tile to expand into the full review screen. */
async function expandReview() {
  const grid = await screen.findByTestId("review-grid");
  fireEvent.click(within(grid).getAllByTestId("review-tile")[0]);
  return screen.findByTestId("face-grid");
}

test("explains that an empty queue can receive groups while scanning", async () => {
  server.use(queueOf());
  renderReview("/", { active: true, detectedRevision: 0 });
  expect(
    await screen.findByText(/new face groups will appear as videos finish/i),
  ).toBeInTheDocument();
});

test("defers live queue refresh until the expanded group is closed", async () => {
  let queueReads = 0;
  server.use(
    http.get("/api/clusters/review", () => {
      queueReads += 1;
      return HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              cluster_id: 91,
              version: 1,
              size: 5,
              faces: 5,
              status: "unreviewed",
              sample_crops: [SHA],
              hero_sha: SHA,
              videos: 1,
            },
          ],
          next_cursor: null,
          total: 1,
        },
      });
    }),
  );
  const view = renderReview("/", { active: true, detectedRevision: 0 });
  await expandReview();
  await waitFor(() => expect(queueReads).toBe(2));

  view.setLive({ active: true, detectedRevision: 1 });
  await new Promise((resolve) => setTimeout(resolve, 0));
  expect(queueReads).toBe(2);

  fireEvent.click(screen.getByRole("button", { name: /back/i }));
  await waitFor(() => expect(queueReads).toBe(4));
});

/** A queue with N clusters (single page). `hero` defaults to a real sha so the
 *  tile thumbnail renders; pass `hero: null` to exercise the sample-crop path. */
const SHA = "abababababababababababababababababababababababababababababababab";
function queueOf(
  ...clusters: Array<{
    id: number;
    version?: number;
    size?: number;
    videos?: number;
    hero?: string | null;
    sample?: string;
  }>
) {
  return http.get("/api/clusters/review", () =>
    HttpResponse.json({
      ok: true,
      data: {
        items: clusters.map((c) => ({
          cluster_id: c.id,
          version: c.version ?? 1,
          size: c.size ?? 5,
          status: "unreviewed",
          sample_crops: c.sample ? [c.sample] : [],
          hero_sha: c.hero === undefined ? SHA : c.hero,
          videos: c.videos ?? 1,
        })),
        next_cursor: null,
        total: clusters.length,
      },
    }),
  );
}

function reviewItem(id: number, suggestions: unknown[] = []) {
  return {
    cluster_id: id,
    version: 1,
    size: 5,
    faces: 5,
    status: "unreviewed",
    sample_crops: [],
    hero_sha: SHA,
    videos: 1,
    suggestions,
  };
}

test("landing loads one largest page until the grid reaches its loaded end", async () => {
  virtualizerState.blockEndRange = true;
  const largestCursors: Array<string | null> = [];
  server.use(
    http.get("/api/clusters/review", ({ request }) => {
      const url = new URL(request.url);
      const sort = url.searchParams.get("sort");
      const cursor = url.searchParams.get("cursor");
      if (sort === "match") {
        return HttpResponse.json({
          ok: true,
          data: { items: [], next_cursor: null, total: 2 },
        });
      }
      largestCursors.push(cursor);
      return HttpResponse.json({
        ok: true,
        data: {
          items: [reviewItem(cursor ? 2 : 1)],
          next_cursor: cursor ? null : "p2",
          total: 2,
        },
      });
    }),
  );

  const view = renderReview();
  await screen.findByTestId("review-grid");
  await waitFor(() => expect(largestCursors).toEqual([null]));

  virtualizerState.blockEndRange = false;
  virtualizerState.exposeLastRow = true;
  view.rerenderReview();
  await waitFor(() => expect(largestCursors).toEqual([null, "p2"]));
});

test("switching equal-sized queues lets the new grid request its next page", async () => {
  virtualizerState.exposeLastRow = true;
  let releaseLargest: (() => void) | undefined;
  const requests: string[] = [];
  server.use(
    http.get("/api/clusters/review", async ({ request }) => {
      const url = new URL(request.url);
      const sort = url.searchParams.get("sort") ?? "largest";
      const cursor = url.searchParams.get("cursor");
      requests.push(`${sort}:${cursor ?? "first"}`);
      if (sort === "largest" && cursor === "largest-p2") {
        await new Promise<void>((resolve) => (releaseLargest = resolve));
      }
      return HttpResponse.json({
        ok: true,
        data: {
          items: [
            reviewItem(
              sort === "match" ? (cursor === "match-p2" ? 12 : 11) : 1,
            ),
          ],
          next_cursor:
            cursor != null
              ? null
              : sort === "match"
                ? "match-p2"
                : "largest-p2",
          total: 2,
        },
      });
    }),
  );

  renderReview();
  await waitFor(() => expect(requests).toContain("largest:largest-p2"));
  fireEvent.click(screen.getByRole("button", { name: /best match/i }));

  try {
    await waitFor(() => expect(requests).toContain("match:match-p2"));
  } finally {
    releaseLargest?.();
  }
});

test("an all-Fast-Confirm first page offers a way to load later groups", async () => {
  virtualizerState.blockEndRange = true;
  const largestCursors: Array<string | null> = [];
  const strong = {
    person_id: 1,
    name: "Mom",
    score: 0.99,
    confidence: "strong",
  };
  server.use(
    http.get("/api/clusters/review", ({ request }) => {
      const url = new URL(request.url);
      const sort = url.searchParams.get("sort");
      const cursor = url.searchParams.get("cursor");
      if (sort === "largest") largestCursors.push(cursor);
      if (cursor === "p2") {
        return HttpResponse.json({
          ok: true,
          data: { items: [reviewItem(2)], next_cursor: null, total: 2 },
        });
      }
      return HttpResponse.json({
        ok: true,
        data: {
          items: [reviewItem(1, [strong])],
          next_cursor: sort === "largest" ? "p2" : null,
          total: 2,
        },
      });
    }),
  );

  renderReview();
  const grid = await screen.findByTestId("review-grid");
  expect(within(grid).queryByTestId("review-tile")).toBeNull();
  fireEvent.click(
    await screen.findByRole("button", { name: /load more groups/i }),
  );

  await waitFor(() => expect(largestCursors).toEqual([null, "p2"]));
  expect(await within(grid).findByTestId("review-tile")).toBeInTheDocument();
});

test("Skip reuses an in-flight grid fetch and advances when it resolves", async () => {
  virtualizerState.exposeLastRow = true;
  let releasePageTwo: (() => void) | undefined;
  let pageTwoRequests = 0;
  server.use(
    http.get("/api/clusters/review", async ({ request }) => {
      const url = new URL(request.url);
      if (url.searchParams.get("sort") === "match") {
        return HttpResponse.json({
          ok: true,
          data: { items: [], next_cursor: null, total: 2 },
        });
      }
      if (url.searchParams.get("cursor") === "p2") {
        pageTwoRequests += 1;
        await new Promise<void>((resolve) => (releasePageTwo = resolve));
        return HttpResponse.json({
          ok: true,
          data: { items: [reviewItem(2)], next_cursor: null, total: 2 },
        });
      }
      return HttpResponse.json({
        ok: true,
        data: { items: [reviewItem(1)], next_cursor: "p2", total: 2 },
      });
    }),
  );

  const view = renderReview();
  await waitFor(() => expect(releasePageTwo).toBeTypeOf("function"));
  await expandReview();
  fireEvent.click(screen.getByRole("button", { name: /^skip/i }));
  expect(await screen.findByTestId("review-grid")).toBeInTheDocument();

  releasePageTwo?.();
  await waitFor(() =>
    expect(view.client.getQueryState(["clusters", 2, "faces"])).toBeDefined(),
  );
  expect(pageTwoRequests).toBe(1);
});

test("general sorts and person filters use isolated server queues", async () => {
  const urls: URL[] = [];
  server.use(
    http.get("/api/clusters/review", ({ request }) => {
      urls.push(new URL(request.url));
      return HttpResponse.json({
        ok: true,
        data: { items: [reviewItem(1)], next_cursor: null, total: 1 },
      });
    }),
  );

  renderReview();
  await screen.findByTestId("review-grid");
  fireEvent.click(screen.getByRole("button", { name: /best match/i }));
  await waitFor(() =>
    expect(urls.some((url) => url.searchParams.get("sort") === "match")).toBe(
      true,
    ),
  );

  urls.length = 0;
  renderReview("/review?person=7");
  await waitFor(() => expect(urls.length).toBe(1));
  expect(urls[0].searchParams.get("suggested_person")).toBe("7");
  expect(urls[0].searchParams.has("sort")).toBe(false);
});

test("Fast Confirm evidence switches to the loaded match queue without draining largest", async () => {
  virtualizerState.blockEndRange = true;
  const largestCursors: Array<string | null> = [];
  const strong = {
    person_id: 1,
    name: "Mom",
    score: 0.98,
    confidence: "strong",
  };
  server.use(
    http.get("/api/clusters/review", ({ request }) => {
      const url = new URL(request.url);
      const sort = url.searchParams.get("sort");
      const cursor = url.searchParams.get("cursor");
      if (sort === "largest") largestCursors.push(cursor);
      if (sort === "match" || sort == null) {
        return HttpResponse.json({
          ok: true,
          data: {
            items: [reviewItem(20, [strong])],
            next_cursor: "match-p2",
            total: 2,
          },
        });
      }
      return HttpResponse.json({
        ok: true,
        data: {
          items: [reviewItem(10)],
          next_cursor: "largest-p2",
          total: 2,
        },
      });
    }),
  );

  renderReview();
  fireEvent.click(
    await screen.findByRole("button", { name: /review evidence for mom/i }),
  );

  expect(await screen.findByTestId("face-grid")).toBeInTheDocument();
  expect(screen.getByTestId("review-nav")).toHaveTextContent("Group 1 of 2");
  expect(largestCursors).toEqual([null]);
  fireEvent.click(screen.getByRole("button", { name: /back/i }));
  expect(
    await screen.findByRole("button", { name: /best match/i }),
  ).toHaveAttribute("aria-pressed", "true");
});

test("Next loads one page at a loaded boundary and advances to its first group", async () => {
  virtualizerState.blockEndRange = true;
  const largestCursors: Array<string | null> = [];
  const faceClusters: number[] = [];
  server.use(
    http.get("/api/clusters/review", ({ request }) => {
      const url = new URL(request.url);
      if (url.searchParams.get("sort") === "match") {
        return HttpResponse.json({
          ok: true,
          data: { items: [], next_cursor: null, total: 2 },
        });
      }
      const cursor = url.searchParams.get("cursor");
      largestCursors.push(cursor);
      return HttpResponse.json({
        ok: true,
        data: {
          items: [reviewItem(cursor ? 2 : 1)],
          next_cursor: cursor ? null : "p2",
          total: 2,
        },
      });
    }),
    http.get("/api/clusters/:cid/faces", ({ params }) => {
      faceClusters.push(Number(params.cid));
      return HttpResponse.json({
        ok: true,
        data: { faces: [], next_cursor: null },
      });
    }),
  );

  renderReview();
  await expandReview();
  fireEvent.click(screen.getByRole("button", { name: /next group/i }));

  await waitFor(() => expect(largestCursors).toEqual([null, "p2"]));
  await waitFor(() => expect(faceClusters).toContain(2));
  expect(screen.getByTestId("review-nav")).toHaveTextContent("Group 2 of 2");
});

test("a failed boundary load leaves the current group and position unchanged", async () => {
  virtualizerState.blockEndRange = true;
  let pageTwoRequests = 0;
  server.use(
    http.get("/api/clusters/review", ({ request }) => {
      const url = new URL(request.url);
      if (url.searchParams.get("sort") === "match") {
        return HttpResponse.json({
          ok: true,
          data: { items: [], next_cursor: null, total: 2 },
        });
      }
      if (url.searchParams.get("cursor") === "p2") {
        pageTwoRequests += 1;
        return HttpResponse.json(
          { ok: false, error: { code: "load_failed", message: "failed" } },
          { status: 500 },
        );
      }
      return HttpResponse.json({
        ok: true,
        data: { items: [reviewItem(1)], next_cursor: "p2", total: 2 },
      });
    }),
  );

  renderReview();
  await expandReview();
  fireEvent.click(screen.getByRole("button", { name: /next group/i }));

  expect(await screen.findByRole("alert")).toHaveTextContent(
    /couldn.t load more groups/i,
  );
  expect(pageTwoRequests).toBe(1);
  expect(screen.getByTestId("review-nav")).toHaveTextContent("Group 1 of 2");
  expect(screen.getByTestId("face-grid")).toBeInTheDocument();
});

test("ArrowLeft during a delayed boundary load prevents stale advancement", async () => {
  virtualizerState.blockEndRange = true;
  let releasePageTwo: (() => void) | undefined;
  server.use(
    http.get("/api/clusters/review", async ({ request }) => {
      const url = new URL(request.url);
      if (url.searchParams.get("sort") === "match") {
        return HttpResponse.json({
          ok: true,
          data: { items: [], next_cursor: null, total: 3 },
        });
      }
      if (url.searchParams.get("cursor") === "p2") {
        await new Promise<void>((resolve) => (releasePageTwo = resolve));
        return HttpResponse.json({
          ok: true,
          data: { items: [reviewItem(3)], next_cursor: null, total: 3 },
        });
      }
      return HttpResponse.json({
        ok: true,
        data: {
          items: [reviewItem(1), reviewItem(2)],
          next_cursor: "p2",
          total: 3,
        },
      });
    }),
  );

  const view = renderReview();
  const grid = await screen.findByTestId("review-grid");
  fireEvent.click(within(grid).getAllByTestId("review-tile")[1]);
  const nav = await screen.findByTestId("review-nav");
  fireEvent.click(within(nav).getByRole("button", { name: /next group/i }));
  await waitFor(() => expect(releasePageTwo).toBeTypeOf("function"));

  fireEvent.keyDown(window, { key: "ArrowLeft" });
  expect(nav).toHaveTextContent("Group 1 of 3");
  releasePageTwo?.();
  await waitFor(() =>
    expect(
      view.client.getQueryState([
        "clusters",
        "review",
        { person: undefined, sort: "largest" },
      ])?.fetchStatus,
    ).toBe("idle"),
  );
  await act(async () => Promise.resolve());

  expect(nav).toHaveTextContent("Group 1 of 3");
});

test("a sort change during a delayed boundary load prevents stale advancement", async () => {
  virtualizerState.blockEndRange = true;
  let releasePageTwo: (() => void) | undefined;
  server.use(
    http.get("/api/clusters/review", async ({ request }) => {
      const url = new URL(request.url);
      if (url.searchParams.get("sort") === "match") {
        return HttpResponse.json({
          ok: true,
          data: {
            items: [reviewItem(10), reviewItem(11)],
            next_cursor: null,
            total: 2,
          },
        });
      }
      if (url.searchParams.get("cursor") === "p2") {
        await new Promise<void>((resolve) => (releasePageTwo = resolve));
        return HttpResponse.json({
          ok: true,
          data: { items: [reviewItem(3)], next_cursor: null, total: 3 },
        });
      }
      return HttpResponse.json({
        ok: true,
        data: {
          items: [reviewItem(1), reviewItem(2)],
          next_cursor: "p2",
          total: 3,
        },
      });
    }),
  );

  const view = renderReview();
  const largestGrid = await screen.findByTestId("review-grid");
  fireEvent.click(within(largestGrid).getAllByTestId("review-tile")[1]);
  fireEvent.click(screen.getByRole("button", { name: /next group/i }));
  await waitFor(() => expect(releasePageTwo).toBeTypeOf("function"));
  fireEvent.click(screen.getByRole("button", { name: /back/i }));
  fireEvent.click(screen.getByRole("button", { name: /best match/i }));

  const matchGrid = await screen.findByTestId("review-grid");
  fireEvent.click(within(matchGrid).getAllByTestId("review-tile")[0]);
  await screen.findByTestId("review-nav");
  expect(screen.getByTestId("review-nav")).toHaveTextContent("Group 1 of 2");
  releasePageTwo?.();
  await waitFor(() =>
    expect(
      view.client.getQueryState([
        "clusters",
        "review",
        { person: undefined, sort: "largest" },
      ])?.fetchStatus,
    ).toBe("idle"),
  );
  await act(async () => Promise.resolve());

  expect(screen.getByTestId("review-nav")).toHaveTextContent("Group 1 of 2");
});

test.each([
  { label: "largest", initial: "/", person: null },
  { label: "person", initial: "/review?person=7", person: "7" },
])("$label active queue shows an initial failure and retries it", async ({
  initial,
  person,
}) => {
  let attempts = 0;
  server.use(
    http.get("/api/clusters/review", ({ request }) => {
      const url = new URL(request.url);
      const isActive =
        person == null
          ? url.searchParams.get("sort") === "largest"
          : url.searchParams.get("suggested_person") === person;
      if (!isActive) {
        return HttpResponse.json({
          ok: true,
          data: { items: [], next_cursor: null, total: 0 },
        });
      }
      attempts += 1;
      if (attempts === 1) {
        return HttpResponse.json(
          { ok: false, error: { code: "load_failed", message: "failed" } },
          { status: 500 },
        );
      }
      return HttpResponse.json({
        ok: true,
        data: { items: [reviewItem(1)], next_cursor: null, total: 1 },
      });
    }),
  );

  renderReview(initial);

  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent(/couldn.t load review groups/i);
  expect(screen.queryByTestId("empty-state")).toBeNull();
  fireEvent.click(within(alert).getByRole("button", { name: /retry/i }));

  expect(await screen.findByTestId("review-grid")).toBeInTheDocument();
  expect(attempts).toBe(2);
});

test("a match-only initial failure offers Fast Confirm retry without blocking largest", async () => {
  let matchAttempts = 0;
  const strong = {
    person_id: 7,
    name: "Mom",
    score: 0.99,
    confidence: "strong",
  };
  server.use(
    http.get("/api/clusters/review", ({ request }) => {
      const sort = new URL(request.url).searchParams.get("sort");
      if (sort === "match") {
        matchAttempts += 1;
        if (matchAttempts === 1) {
          return HttpResponse.json(
            { ok: false, error: { code: "load_failed", message: "failed" } },
            { status: 500 },
          );
        }
        return HttpResponse.json({
          ok: true,
          data: {
            items: [reviewItem(2, [strong])],
            next_cursor: null,
            total: 1,
          },
        });
      }
      return HttpResponse.json({
        ok: true,
        data: { items: [reviewItem(1)], next_cursor: null, total: 1 },
      });
    }),
  );

  renderReview();

  const grid = await screen.findByTestId("review-grid");
  expect(within(grid).getByTestId("review-tile")).toBeInTheDocument();
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent(/fast confirm.*unavailable/i);
  fireEvent.click(within(alert).getByRole("button", { name: /retry/i }));

  expect(
    await screen.findByRole("region", { name: /likely matches/i }),
  ).toBeInTheDocument();
  expect(matchAttempts).toBe(2);
});

test("person Select all waits for every page and disables partial bulk naming", async () => {
  virtualizerState.blockEndRange = true;
  let releasePageTwo: (() => void) | undefined;
  server.use(
    http.get("/api/people", () =>
      HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              id: 7,
              name: "Avery",
              cover_face_id: null,
              cover_crop_sha: null,
              face_count: 0,
              video_count: 0,
            },
          ],
        },
      }),
    ),
    http.get("/api/clusters/review", async ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      if (cursor)
        await new Promise<void>((resolve) => (releasePageTwo = resolve));
      return HttpResponse.json({
        ok: true,
        data: {
          items: [reviewItem(cursor ? 2 : 1)],
          next_cursor: cursor ? null : "p2",
          total: 2,
        },
      });
    }),
  );

  renderReview("/review?person=7");
  const grid = await screen.findByTestId("review-grid");
  fireEvent.click(within(grid).getByTestId("review-tile-select"));
  const partialName = await screen.findByRole("button", {
    name: /name 1 as avery/i,
  });
  fireEvent.click(screen.getByRole("button", { name: /select all/i }));

  expect(
    await within(screen.getByTestId("bulk-name-bar")).findByRole("status"),
  ).toHaveTextContent(/loading all groups/i);
  expect(partialName).toBeDisabled();
  expect(screen.getByTestId("bulk-name-bar")).toHaveTextContent(
    "1 group selected",
  );

  await waitFor(() => expect(releasePageTwo).toBeTypeOf("function"));
  releasePageTwo?.();
  expect(
    await screen.findByRole("button", { name: /name 2 as avery/i }),
  ).toBeEnabled();
  expect(screen.getByTestId("bulk-name-bar")).toHaveTextContent(
    "2 groups selected",
  );
});

test("failed Select all keeps loaded selections and offers retry", async () => {
  virtualizerState.blockEndRange = true;
  let pageTwoAttempts = 0;
  server.use(
    http.get("/api/people", () =>
      HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              id: 7,
              name: "Avery",
              cover_face_id: null,
              cover_crop_sha: null,
              face_count: 0,
              video_count: 0,
            },
          ],
        },
      }),
    ),
    http.get("/api/clusters/review", ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      if (cursor && pageTwoAttempts++ === 0) {
        return HttpResponse.json(
          { ok: false, error: { code: "load_failed", message: "failed" } },
          { status: 500 },
        );
      }
      return HttpResponse.json({
        ok: true,
        data: {
          items: [reviewItem(cursor ? 2 : 1)],
          next_cursor: cursor ? null : "p2",
          total: 2,
        },
      });
    }),
  );

  renderReview("/review?person=7");
  const grid = await screen.findByTestId("review-grid");
  fireEvent.click(within(grid).getByTestId("review-tile-select"));
  fireEvent.click(screen.getByRole("button", { name: /select all/i }));

  const bar = screen.getByTestId("bulk-name-bar");
  expect(await within(bar).findByRole("alert")).toHaveTextContent(
    /couldn.t select all groups/i,
  );
  expect(bar).toHaveTextContent("1 group selected");
  fireEvent.click(within(bar).getByRole("button", { name: /retry/i }));
  expect(
    await screen.findByRole("button", { name: /name 2 as avery/i }),
  ).toBeEnabled();
});

test("landing renders a grid of all group tiles and does NOT fetch faces", async () => {
  let facesHit = false;
  server.use(
    http.get("/api/clusters/:cid/faces", () => {
      facesHit = true;
      return HttpResponse.json({
        ok: true,
        data: { faces: [], next_cursor: null },
      });
    }),
  );
  renderReview();
  // The default mock returns 2 untagged groups → 2 tiles on the landing.
  const grid = await screen.findByTestId("review-grid");
  expect(within(grid).getAllByTestId("review-tile")).toHaveLength(2);
  // No face grid, and the faces endpoint was never touched.
  expect(screen.queryByTestId("face-grid")).toBeNull();
  await waitFor(() => expect(facesHit).toBe(false));
});

test("each tile shows the video count, not the face count", async () => {
  server.use(
    queueOf({ id: 1, size: 4, videos: 3 }, { id: 2, size: 9, videos: 1 }),
  );
  renderReview();
  const grid = await screen.findByTestId("review-grid");
  const tiles = within(grid).getAllByTestId("review-tile");
  expect(tiles[0]).toHaveTextContent("3 videos");
  expect(tiles[0]).not.toHaveTextContent("face");
  expect(tiles[1]).toHaveTextContent("1 video");
});

test("clicking a tile expands: faces load and all start selected", async () => {
  renderReview();
  const grid = await expandReview();
  await waitFor(() =>
    expect(
      within(grid)
        .getAllByRole("button")
        .every((b) => b.getAttribute("aria-pressed") === "true"),
    ).toBe(true),
  );
  expect(screen.getByTestId("selection-count")).toHaveTextContent(
    "2 of 2 selected",
  );
});

test("Back returns from the expanded view to the grid", async () => {
  renderReview();
  await expandReview();
  fireEvent.click(screen.getByRole("button", { name: /back/i }));
  await waitFor(() => expect(screen.queryByTestId("face-grid")).toBeNull());
  expect(screen.getByTestId("review-grid")).toBeInTheDocument();
});

test("Escape collapses the expanded view back to the grid", async () => {
  renderReview();
  await expandReview();
  expect(screen.getByTestId("face-grid")).toBeInTheDocument();
  fireEvent.keyDown(document.body, { key: "Escape" });
  await waitFor(() => expect(screen.queryByTestId("face-grid")).toBeNull());
  expect(screen.getByTestId("review-grid")).toBeInTheDocument();
});

test("a second tile can be opened (jumps to that group's faces)", async () => {
  server.use(queueOf({ id: 1 }, { id: 2 }));
  renderReview();
  const grid = await screen.findByTestId("review-grid");
  // Open the SECOND tile (cluster 2).
  fireEvent.click(within(grid).getAllByTestId("review-tile")[1]);
  await screen.findByTestId("face-grid");
  // The in-review nav reflects we're on group 2 of 2.
  const nav = screen.getByTestId("review-nav");
  expect(within(nav).getByText(/group 2 of 2/i)).toBeInTheDocument();
});

test("after naming from the expanded state, the UI returns to the grid", async () => {
  // The named cluster is removed server-side, so the refetched queue advances
  // and we drop back to the grid landing.
  const remaining = new Set([1, 2]);
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: {
          items: [...remaining].map((id) => ({
            cluster_id: id,
            version: 1,
            size: 5,
            status: "unreviewed",
            sample_crops: [],
            hero_sha: SHA,
            videos: 1,
          })),
          next_cursor: null,
          total: remaining.size,
        },
      }),
    ),
    http.post("/api/clusters/:cid/name", ({ params }) => {
      remaining.delete(Number(params.cid));
      return HttpResponse.json({
        ok: true,
        data: { undo_token: "t", person_id: 1, cluster_version: 2 },
      });
    }),
  );
  renderReview();
  await expandReview();
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Mom" } });
  fireEvent.click(
    await screen.findByRole("button", { name: /merge into mom/i }),
  );
  // The acted-on cluster is gone; we're back on the grid.
  expect(await screen.findByTestId("review-grid")).toBeInTheDocument();
  expect(screen.queryByTestId("face-grid")).toBeNull();
});

test("a tile with no hero_sha falls back to its first sample crop", async () => {
  server.use(queueOf({ id: 1, hero: null, sample: "cc" }));
  renderReview();
  const grid = await screen.findByTestId("review-grid");
  const img = within(grid).getByTestId("review-tile").querySelector("img");
  expect(img?.getAttribute("src")).toContain("/api/artifacts/crops/cc");
});

test("shows the opened cluster's faces and the name combobox", async () => {
  renderReview();
  expect(await expandReview()).toBeInTheDocument();
  expect(screen.getByRole("combobox")).toBeInTheDocument();
});

test("expanded view shows a 'Seen in' card for each video the faces appear in", async () => {
  renderReview();
  await expandReview();
  const seenIn = await screen.findByTestId("seen-in");
  expect(within(seenIn).getByText(/seen in 2 videos/i)).toBeInTheDocument();
  expect(within(seenIn).getByText("beach.mp4")).toBeInTheDocument();
  expect(within(seenIn).getByText("park.mp4")).toBeInTheDocument();
});

test("the landing grid does not render the 'Seen in' video cards", async () => {
  renderReview();
  await screen.findByTestId("review-grid");
  expect(screen.queryByTestId("seen-in")).toBeNull();
});

test("general review: 'Best match' sorts groups by closest matching person", async () => {
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              cluster_id: 1,
              version: 1,
              size: 10,
              status: "unreviewed",
              sample_crops: ["aa"],
              hero_sha: SHA,
              videos: 10,
              suggestions: [],
            },
            {
              cluster_id: 3,
              version: 1,
              size: 8,
              status: "unreviewed",
              sample_crops: ["cc"],
              hero_sha: SHA,
              videos: 8,
              suggestions: [
                { person_id: 2, name: "Dad", score: 0.7, confidence: "likely" },
              ],
            },
            {
              cluster_id: 2,
              version: 1,
              size: 5,
              status: "unreviewed",
              sample_crops: ["bb"],
              hero_sha: SHA,
              videos: 5,
              suggestions: [
                {
                  person_id: 1,
                  name: "Mom",
                  score: 0.95,
                  confidence: "strong",
                },
              ],
            },
          ],
          next_cursor: null,
          total: 3,
        },
      }),
    ),
  );
  renderReview();
  await screen.findByTestId("review-grid");
  const order = () =>
    screen
      .getAllByTestId("review-tile")
      .map((t) => t.getAttribute("aria-label") ?? "");
  // Confident matches live in Fast Confirm; the ambiguous grid keeps the rest.
  expect(order()[0]).toMatch(/seen in 10 videos/);
  const fastOrder = screen
    .getAllByTestId("fast-match-card")
    .map((card) => card.textContent ?? "");
  expect(fastOrder[0]).toContain("Mom");
  fireEvent.click(screen.getByRole("button", { name: /best match/i }));
  await waitFor(() => expect(order()[0]).toMatch(/seen in 10 videos/));
});

function queueWithStrongMatch() {
  return http.get("/api/clusters/review", () =>
    HttpResponse.json({
      ok: true,
      data: {
        items: [
          {
            cluster_id: 1,
            version: 1,
            size: 10,
            status: "unreviewed",
            sample_crops: ["aa"],
            hero_sha: SHA,
            videos: 1,
            suggestions: [],
          },
          {
            cluster_id: 2,
            version: 3,
            size: 5,
            status: "unreviewed",
            sample_crops: ["bb"],
            hero_sha: SHA,
            videos: 1,
            suggestions: [
              { person_id: 7, name: "Mom", score: 0.95, confidence: "strong" },
            ],
          },
        ],
        next_cursor: null,
        total: 2,
      },
    }),
  );
}

test("Fast Confirm is visible by default and pulls high-confidence groups out of the grid", async () => {
  server.use(queueWithStrongMatch());
  renderReview();
  const grid = await screen.findByTestId("review-grid");
  const band = await screen.findByRole("region", { name: /likely matches/i });
  expect(
    within(band).getByRole("button", { name: /confirm mom/i }),
  ).toBeInTheDocument();
  // the strong-match group moves into the band, leaving only the un-matched one in the grid
  await waitFor(() =>
    expect(within(grid).getAllByTestId("review-tile")).toHaveLength(1),
  );
});

test("Fast Confirm names the group as its suggested person", async () => {
  let bulkBody: unknown = null;
  server.use(
    queueWithStrongMatch(),
    http.post("/api/clusters/bulk-assign", async ({ request }) => {
      bulkBody = await request.json();
      return HttpResponse.json({ ok: true, data: { undo_token: "u1" } });
    }),
  );
  renderReview();
  await screen.findByTestId("review-grid");
  const band = await screen.findByRole("region", { name: /likely matches/i });
  fireEvent.click(within(band).getByRole("button", { name: /confirm mom/i }));
  await waitFor(() =>
    expect(bulkBody).toEqual({ cluster_ids: [2], versions: [3], person_id: 7 }),
  );
});

test("the plain landing (no person filter) has no group-select checkboxes", async () => {
  renderReview();
  await screen.findByTestId("review-grid");
  expect(screen.queryAllByTestId("review-tile-select")).toHaveLength(0);
});

test("person-filtered landing: select multiple groups and bulk-name them as the person", async () => {
  let body: unknown = null;
  server.use(
    http.post("/api/clusters/bulk-assign", async ({ request }) => {
      body = await request.json();
      return HttpResponse.json({ ok: true, data: { undo_token: "bulk-1" } });
    }),
  );
  renderReview("/review?person=1"); // person 1 = Mom (default people mock)
  const grid = await screen.findByTestId("review-grid");
  // Each tile is selectable; pick both default groups (cluster ids 1 and 2).
  const checks = within(grid).getAllByTestId("review-tile-select");
  expect(checks).toHaveLength(2);
  fireEvent.click(checks[0]);
  fireEvent.click(checks[1]);
  // The action bar offers a one-click bulk name as the filtered person.
  fireEvent.click(
    await screen.findByRole("button", { name: /name 2 as mom/i }),
  );
  await waitFor(() =>
    expect(body).toEqual({
      cluster_ids: [1, 2],
      versions: [1, 1],
      person_id: 1,
    }),
  );
});

test("person-filtered landing: 'Select all' selects every group", async () => {
  renderReview("/review?person=1");
  await screen.findByTestId("review-grid");
  fireEvent.click(await screen.findByRole("button", { name: /select all/i }));
  expect(
    await screen.findByRole("button", { name: /name 2 as mom/i }),
  ).toBeInTheDocument();
});

test("all faces start selected; clicking toggles one off", async () => {
  renderReview();
  const grid = await expandReview();
  await waitFor(() =>
    expect(
      within(grid)
        .getAllByRole("button")
        .every((b) => b.getAttribute("aria-pressed") === "true"),
    ).toBe(true),
  );
  fireEvent.click(within(grid).getAllByRole("button")[0]);
  expect(within(grid).getAllByRole("button")[0]).toHaveAttribute(
    "aria-pressed",
    "false",
  );
  expect(screen.getByTestId("selection-count")).toHaveTextContent(
    "1 of 2 selected",
  );
});

test("bulk tools: deselect all, select all, invert", async () => {
  renderReview();
  await expandReview();
  await waitFor(() =>
    expect(screen.getByTestId("selection-count")).toHaveTextContent(
      "2 of 2 selected",
    ),
  );

  fireEvent.click(screen.getByRole("button", { name: /deselect all/i }));
  expect(screen.getByTestId("selection-count")).toHaveTextContent(
    "0 of 2 selected",
  );

  fireEvent.click(screen.getByRole("button", { name: /^select all$/i }));
  expect(screen.getByTestId("selection-count")).toHaveTextContent(
    "2 of 2 selected",
  );

  fireEvent.click(
    within(screen.getByTestId("face-grid")).getAllByRole("button")[0],
  ); // 1 of 2
  fireEvent.click(screen.getByRole("button", { name: /invert/i })); // flip -> 1 of 2
  expect(screen.getByTestId("selection-count")).toHaveTextContent(
    "1 of 2 selected",
  );
  // The previously-deselected face is now selected.
  expect(
    within(screen.getByTestId("face-grid")).getAllByRole("button")[0],
  ).toHaveAttribute("aria-pressed", "true");
});

test("keyboard 'A' selects all (in the expanded view)", async () => {
  renderReview();
  await expandReview();
  await waitFor(() =>
    expect(screen.getByTestId("selection-count")).toHaveTextContent(
      "2 of 2 selected",
    ),
  );
  fireEvent.click(screen.getByRole("button", { name: /deselect all/i }));
  expect(screen.getByTestId("selection-count")).toHaveTextContent(
    "0 of 2 selected",
  );
  fireEvent.keyDown(document.body, { key: "a" });
  await waitFor(() =>
    expect(screen.getByTestId("selection-count")).toHaveTextContent(
      "2 of 2 selected",
    ),
  );
});

test("loads ALL faces by paging through the cursor (no 50-cap)", async () => {
  server.use(
    http.get("/api/clusters/:cid/faces", ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      if (!cursor) {
        return HttpResponse.json({
          ok: true,
          data: {
            faces: [
              { id: 1, crop_sha: "a", det_score: 1 },
              { id: 2, crop_sha: "b", det_score: 1 },
            ],
            next_cursor: "p2",
          },
        });
      }
      return HttpResponse.json({
        ok: true,
        data: {
          faces: [{ id: 3, crop_sha: "c", det_score: 1 }],
          next_cursor: null,
        },
      });
    }),
  );
  renderReview();
  const grid = await expandReview();
  await waitFor(() =>
    expect(within(grid).getAllByRole("button")).toHaveLength(3),
  );
  await waitFor(() =>
    expect(screen.getByTestId("selection-count")).toHaveTextContent(
      "3 of 3 selected",
    ),
  );
});

test("the face grid paginates when a cluster has more than one page of faces", async () => {
  server.use(
    http.get("/api/clusters/:cid/faces", () =>
      HttpResponse.json({
        ok: true,
        data: {
          faces: Array.from({ length: 50 }, (_, i) => ({
            id: i + 1,
            crop_sha: "x",
            det_score: 1,
          })),
          next_cursor: null,
        },
      }),
    ),
  );
  renderReview();
  const grid = await expandReview();
  // Page 1 shows the first 48 of 50 faces; selection still spans all 50.
  await waitFor(() =>
    expect(within(grid).getAllByRole("button")).toHaveLength(48),
  );
  await waitFor(() =>
    expect(screen.getByTestId("selection-count")).toHaveTextContent(
      "50 of 50 selected",
    ),
  );
  const pager = screen.getByRole("navigation", { name: /faces pagination/i });
  fireEvent.click(within(pager).getByRole("button", { name: "2" }));
  await waitFor(() =>
    expect(within(grid).getAllByRole("button")).toHaveLength(2),
  );
});

test("the 'Seen in' videos paginate when a cluster appears in many videos", async () => {
  server.use(
    http.get("/api/clusters/:cid/videos", () =>
      HttpResponse.json({
        ok: true,
        data: {
          videos: Array.from({ length: 15 }, (_, i) => ({
            id: i + 1,
            filename: `clip-${i + 1}.mp4`,
            thumb_sha: null,
            status: "ready",
            playable: true,
            duration: 1,
          })),
        },
      }),
    ),
  );
  renderReview();
  await expandReview();
  const seenIn = await screen.findByTestId("seen-in");
  expect(within(seenIn).getByText(/seen in 15 videos/i)).toBeInTheDocument();
  expect(within(seenIn).getByText("clip-1.mp4")).toBeInTheDocument();
  expect(within(seenIn).queryByText("clip-13.mp4")).toBeNull();
  const pager = within(seenIn).getByRole("navigation", {
    name: /videos pagination/i,
  });
  fireEvent.click(within(pager).getByRole("button", { name: "2" }));
  await waitFor(() =>
    expect(within(seenIn).getByText("clip-13.mp4")).toBeInTheDocument(),
  );
  expect(within(seenIn).queryByText("clip-1.mp4")).toBeNull();
});

test("name / skip / not-a-person live in the sticky actions panel", async () => {
  renderReview();
  await expandReview();
  const panel = screen.getByTestId("review-actions");
  expect(within(panel).getByRole("combobox")).toBeInTheDocument();
  expect(
    within(panel).getByRole("button", { name: /skip/i }),
  ).toBeInTheDocument();
  expect(
    within(panel).getByRole("button", { name: /not a person/i }),
  ).toBeInTheDocument();
});

test("Merge: matching an existing person posts person_id + face_ids and toasts undo", async () => {
  let named: unknown = null;
  server.use(
    http.post("/api/clusters/1/name", async ({ request }) => {
      named = await request.json();
      return HttpResponse.json({
        ok: true,
        data: { undo_token: "t1", person_id: 1, cluster_version: 2 },
      });
    }),
  );
  renderReview();
  await expandReview();
  await waitFor(() =>
    expect(screen.getByTestId("selection-count")).toHaveTextContent(
      "2 of 2 selected",
    ),
  );
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Mom" } });
  fireEvent.click(
    await screen.findByRole("button", { name: /merge into mom/i }),
  );
  await waitFor(() =>
    expect(named).toEqual({ version: 1, person_id: 1, face_ids: [1, 2] }),
  );
  expect(
    await screen.findByRole("button", { name: /undo/i }),
  ).toBeInTheDocument();
});

test("Name new: deselecting a face passes only the selected face_ids on confirm", async () => {
  let named: unknown = null;
  server.use(
    http.post("/api/clusters/1/name", async ({ request }) => {
      named = await request.json();
      return HttpResponse.json({
        ok: true,
        data: { undo_token: "t1", person_id: 9, cluster_version: 2 },
      });
    }),
  );
  renderReview();
  const grid = await expandReview();
  await waitFor(() =>
    expect(screen.getByTestId("selection-count")).toHaveTextContent(
      "2 of 2 selected",
    ),
  );
  fireEvent.click(within(grid).getAllByRole("button")[1]); // deselect face 2
  fireEvent.change(screen.getByRole("combobox"), {
    target: { value: "Newbie" },
  });
  fireEvent.click(screen.getByRole("button", { name: /name 1 selected/i }));
  await waitFor(() =>
    expect(named).toEqual({ version: 1, name: "Newbie", face_ids: [1] }),
  );
});

test("keyboard pick: ArrowDown + Enter merges the highlighted person with face_ids", async () => {
  let named: unknown = null;
  server.use(
    http.post("/api/clusters/1/name", async ({ request }) => {
      named = await request.json();
      return HttpResponse.json({
        ok: true,
        data: { undo_token: "t1", person_id: 1, cluster_version: 2 },
      });
    }),
  );
  renderReview();
  await expandReview();
  await waitFor(() =>
    expect(screen.getByTestId("selection-count")).toHaveTextContent(
      "2 of 2 selected",
    ),
  );
  const input = screen.getByRole("combobox");
  fireEvent.change(input, { target: { value: "Mom" } });
  fireEvent.keyDown(input, { key: "ArrowDown" });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() =>
    expect(named).toEqual({ version: 1, person_id: 1, face_ids: [1, 2] }),
  );
});

test("Same as previous: after naming, a one-click quick action re-uses that person", async () => {
  const bodies: Array<Record<string, unknown>> = [];
  server.use(
    http.post("/api/clusters/:cid/name", async ({ request }) => {
      bodies.push((await request.json()) as Record<string, unknown>);
      return HttpResponse.json({
        ok: true,
        data: { undo_token: "t", person_id: 1, cluster_version: 2 },
      });
    }),
    queueOf({ id: 1 }, { id: 2 }),
  );
  renderReview();
  // Open cluster 1 and name it Mom.
  await expandReview();
  fireEvent.change(screen.getByRole("combobox"), { target: { value: "Mom" } });
  fireEvent.click(
    await screen.findByRole("button", { name: /merge into mom/i }),
  );
  await waitFor(() => expect(bodies.length).toBe(1));
  // Back on the grid. Open the remaining group and use the "Same as" quick action.
  const grid = await screen.findByTestId("review-grid");
  fireEvent.click(within(grid).getAllByTestId("review-tile")[0]);
  await screen.findByTestId("face-grid");
  const same = await screen.findByRole("button", { name: /same as "mom"/i });
  fireEvent.click(same);
  await waitFor(() => expect(bodies.length).toBe(2));
  expect(bodies[1]).toMatchObject({ person_id: 1 });
});

test("Skip advances to the next group; Skipped menu jumps back", async () => {
  server.use(queueOf({ id: 1, size: 4 }, { id: 2, size: 9 }));
  renderReview();
  // Open cluster 1, then skip it from inside the expanded view.
  const grid = await screen.findByTestId("review-grid");
  fireEvent.click(within(grid).getAllByTestId("review-tile")[0]);
  await screen.findByTestId("face-grid");
  fireEvent.click(screen.getByRole("button", { name: /^skip/i }));
  // Skip collapses back to the grid, advancing the pointer to cluster 2.
  await screen.findByTestId("review-grid");
  // Re-open the now-current group and confirm the nav shows group 2 + a skipped entry.
  fireEvent.click(
    within(await screen.findByTestId("review-grid")).getAllByTestId(
      "review-tile",
    )[1],
  );
  await screen.findByTestId("face-grid");
  const nav = screen.getByTestId("review-nav");
  expect(within(nav).getByText(/group 2 of 2/i)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: /skipped \(1\)/i }));
  fireEvent.click(screen.getByRole("menuitem", { name: /group 1/i }));
  expect(within(nav).getByText(/group 1 of 2/i)).toBeInTheDocument();
});

test("prev/next navigation moves the pointer inside the expanded view", async () => {
  server.use(queueOf({ id: 1 }, { id: 2 }));
  renderReview();
  await expandReview();
  const nav = screen.getByTestId("review-nav");
  expect(within(nav).getByText(/group 1 of 2/i)).toBeInTheDocument();
  fireEvent.click(within(nav).getByRole("button", { name: /next group/i }));
  expect(within(nav).getByText(/group 2 of 2/i)).toBeInTheDocument();
  fireEvent.click(within(nav).getByRole("button", { name: /previous group/i }));
  expect(within(nav).getByText(/group 1 of 2/i)).toBeInTheDocument();
});

test("Not a person posts, toasts, and returns to the grid", async () => {
  let hit = false;
  server.use(
    http.post("/api/clusters/1/not-a-person", () => {
      hit = true;
      return HttpResponse.json({ ok: true, data: { undo_token: "t2" } });
    }),
  );
  renderReview();
  await expandReview();
  fireEvent.click(screen.getByRole("button", { name: /not a person/i }));
  await waitFor(() => expect(hit).toBe(true));
  expect(await screen.findByTestId("review-grid")).toBeInTheDocument();
});

test("a 409 reloads the queue and toasts without an undo", async () => {
  server.use(
    http.post("/api/clusters/1/not-a-person", () =>
      HttpResponse.json(
        { ok: false, error: { code: "cluster_superseded", message: "stale" } },
        { status: 409 },
      ),
    ),
  );
  renderReview();
  await expandReview();
  fireEvent.click(screen.getByRole("button", { name: /not a person/i }));
  expect(
    await screen.findByText(/changed|moved on|reload/i),
  ).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /undo/i })).toBeNull();
});

test("empty queue shows the all-caught-up state", async () => {
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 0 },
      }),
    ),
  );
  renderReview();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});

test("Esc two-step: first Esc closes combobox dropdown, second Esc collapses to the grid", async () => {
  renderReview();
  await expandReview();
  expect(screen.getByTestId("face-grid")).toBeInTheDocument();

  // Type in the combobox to open the dropdown.
  const input = screen.getByRole("combobox");
  fireEvent.change(input, { target: { value: "Mom" } });
  expect(screen.getByRole("listbox")).toBeInTheDocument();

  // First Esc: closes the dropdown but the review stays expanded.
  fireEvent.keyDown(input, { key: "Escape" });
  expect(screen.queryByRole("listbox")).toBeNull();
  expect(screen.getByTestId("face-grid")).toBeInTheDocument();

  // Second Esc on document body: Review's window listener collapses to the grid.
  fireEvent.keyDown(document.body, { key: "Escape" });
  await waitFor(() => expect(screen.queryByTestId("face-grid")).toBeNull());
  expect(screen.getByTestId("review-grid")).toBeInTheDocument();
});

test("accepting a suggestion names the cluster with that person_id", async () => {
  let body: Record<string, unknown> | null = null;
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              cluster_id: 1,
              version: 4,
              size: 5,
              status: "unreviewed",
              sample_crops: ["aa"],
              hero_sha: SHA,
              videos: 1,
              suggestions: [
                {
                  person_id: 9,
                  name: "Mom",
                  score: 0.41,
                  confidence: "likely",
                  match_reasons: ["face", "path_name"],
                },
              ],
            },
          ],
          next_cursor: null,
          total: 1,
        },
      }),
    ),
    http.get("/api/clusters/:cid/faces", () =>
      HttpResponse.json({
        ok: true,
        data: {
          faces: [{ id: 100, crop_sha: "aa", det_score: 0.9 }],
          next_cursor: null,
        },
      }),
    ),
    http.post("/api/clusters/:cid/name", async ({ request }) => {
      body = (await request.json()) as Record<string, unknown>;
      return HttpResponse.json({
        ok: true,
        data: { undo_token: "t", person_id: 9, cluster_version: 5 },
      });
    }),
  );
  renderReview();
  fireEvent.click(
    await screen.findByRole("button", { name: /review evidence for mom/i }),
  );
  await screen.findByTestId("face-grid");
  const chip = await screen.findByTestId("suggestion-chip");
  expect(chip).toHaveTextContent("Mom");
  expect(within(chip).getByText("Face match · Likely")).toBeInTheDocument();
  expect(within(chip).getByText("Path name match")).toBeInTheDocument();
  fireEvent.click(chip);
  await waitFor(() => expect(body).toMatchObject({ person_id: 9, version: 4 }));
});

test("fast lane shows the top suggestion and confidence", async () => {
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              cluster_id: 1,
              version: 1,
              size: 5,
              status: "unreviewed",
              sample_crops: ["aa"],
              hero_sha: SHA,
              videos: 1,
              suggestions: [
                {
                  person_id: 9,
                  name: "Mom",
                  score: 0.41,
                  confidence: "likely",
                },
                {
                  person_id: 8,
                  name: "Aunt",
                  score: 0.33,
                  confidence: "possible",
                },
              ],
            },
          ],
          next_cursor: null,
          total: 1,
        },
      }),
    ),
  );
  renderReview();
  const lane = await screen.findByRole("region", { name: /likely matches/i });
  expect(lane).toHaveTextContent("Likely");
  expect(lane).toHaveTextContent("Mom");
});

test("clicking Undo calls the API and clears the toast", async () => {
  let undone = false;
  server.use(
    http.post("/api/actions/undo", () => {
      undone = true;
      return HttpResponse.json({ ok: true, data: { undone: "name" } });
    }),
  );
  renderReview();
  await expandReview();
  fireEvent.click(screen.getByRole("button", { name: /not a person/i }));
  fireEvent.click(await screen.findByRole("button", { name: /undo/i }));
  await waitFor(() => expect(undone).toBe(true));
  await waitFor(() =>
    expect(screen.queryByRole("button", { name: /undo/i })).toBeNull(),
  );
});

// ---------------------------------------------------------------------------
// ?person= filter + clearable chip
// ---------------------------------------------------------------------------

function renderReviewWithRouter(initial: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter([{ path: "/review", element: <Review /> }], {
    initialEntries: [initial],
  });
  const result = render(
    <ThemeProvider>
      <QueryClientProvider client={qc}>
        <RecentActionsProvider>
          <Toaster />
          <RouterProvider router={r} />
        </RecentActionsProvider>
      </QueryClientProvider>
    </ThemeProvider>,
  );
  return { ...result, client: qc, router: r };
}

test("a person-queue change during a delayed boundary load prevents stale advancement", async () => {
  virtualizerState.blockEndRange = true;
  let releasePageTwo: (() => void) | undefined;
  server.use(
    http.get("/api/clusters/review", async ({ request }) => {
      const url = new URL(request.url);
      if (url.searchParams.get("suggested_person") === "7") {
        return HttpResponse.json({
          ok: true,
          data: {
            items: [reviewItem(70), reviewItem(71)],
            next_cursor: null,
            total: 2,
          },
        });
      }
      if (url.searchParams.get("sort") === "match") {
        return HttpResponse.json({
          ok: true,
          data: { items: [], next_cursor: null, total: 3 },
        });
      }
      if (url.searchParams.get("cursor") === "p2") {
        await new Promise<void>((resolve) => (releasePageTwo = resolve));
        return HttpResponse.json({
          ok: true,
          data: { items: [reviewItem(3)], next_cursor: null, total: 3 },
        });
      }
      return HttpResponse.json({
        ok: true,
        data: {
          items: [reviewItem(1), reviewItem(2)],
          next_cursor: "p2",
          total: 3,
        },
      });
    }),
  );

  const view = renderReviewWithRouter("/review");
  const largestGrid = await screen.findByTestId("review-grid");
  fireEvent.click(within(largestGrid).getAllByTestId("review-tile")[1]);
  fireEvent.click(screen.getByRole("button", { name: /next group/i }));
  await waitFor(() => expect(releasePageTwo).toBeTypeOf("function"));

  await act(async () => view.router.navigate("/review?person=7"));
  const personGrid = await screen.findByTestId("review-grid");
  fireEvent.click(within(personGrid).getAllByTestId("review-tile")[0]);
  const personNav = await screen.findByTestId("review-nav");
  expect(personNav).toHaveTextContent("Group 1 of 2");
  releasePageTwo?.();
  await waitFor(() =>
    expect(
      view.client.getQueryState([
        "clusters",
        "review",
        { person: undefined, sort: "largest" },
      ])?.fetchStatus,
    ).toBe("idle"),
  );
  await act(async () => Promise.resolve());

  expect(screen.getByTestId("review-nav")).toHaveTextContent("Group 1 of 2");
});

test("review page with ?person filters the queue and shows a clearable chip", async () => {
  let seenUrl = "";
  server.use(
    http.get("*/api/people", () =>
      HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              id: 3,
              name: "Mom",
              cover_face_id: null,
              cover_crop_sha: null,
              video_count: 5,
            },
          ],
        },
      }),
    ),
    http.get("*/api/clusters/review", ({ request }) => {
      seenUrl = request.url;
      return HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 0 },
      });
    }),
  );
  renderReviewWithRouter("/review?person=3");
  const chip = await screen.findByTestId("review-person-filter");
  expect(chip).toHaveTextContent("Mom");
  expect(seenUrl).toContain("suggested_person=3");
  // the clear control returns to the unfiltered review
  expect(screen.getByRole("link", { name: /clear/i })).toHaveAttribute(
    "href",
    "/review",
  );
});
