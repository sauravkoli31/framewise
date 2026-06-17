import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import {
  createMemoryRouter,
  RouterProvider,
  useSearchParams,
} from "react-router-dom";
import { server } from "../../mocks/server";
import { Library } from "../Library";

// Mirrors the live URL into the DOM so tests can assert on persisted filter state.
function UrlProbe() {
  const [params] = useSearchParams();
  return <div data-testid="url-probe">{params.toString()}</div>;
}

function renderLib(initial = "/library") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const r = createMemoryRouter(
    [
      {
        path: "/library",
        element: (
          <>
            <Library />
            <UrlProbe />
          </>
        ),
      },
    ],
    { initialEntries: [initial] },
  );
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={r} />
    </QueryClientProvider>,
  );
}

function url() {
  return screen.getByTestId("url-probe").textContent ?? "";
}

test("renders the grid of videos", async () => {
  renderLib();
  expect(await screen.findByText("video-1.mp4")).toBeInTheDocument();
});

test("selecting a person re-queries with the people param and writes the URL", async () => {
  let lastQuery = "";
  server.use(
    http.get("/api/videos", ({ request }) => {
      lastQuery = new URL(request.url).search;
      return HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              id: 1,
              filename: "video-1.mp4",
              thumb_sha: null,
              status: "ready",
              playable: true,
              duration: 1,
            },
          ],
          next_cursor: null,
        },
      });
    }),
  );
  renderLib();
  fireEvent.click(await screen.findByText("Mom"));
  await waitFor(() => expect(lastQuery).toContain("people=1"));
  await waitFor(() => expect(url()).toContain("people=1"));
});

test("empty filter result shows the no-matches empty state", async () => {
  server.use(
    http.get("/api/videos", () =>
      HttpResponse.json({ ok: true, data: { items: [], next_cursor: null } }),
    ),
  );
  renderLib();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
  expect(screen.getByText("No videos match")).toBeInTheDocument();
});

test("server error shows the couldn't-load state (distinct from no-matches)", async () => {
  server.use(
    http.get("/api/videos", () =>
      HttpResponse.json(
        { ok: false, error: { code: "boom", message: "down" } },
        { status: 500 },
      ),
    ),
  );
  renderLib();
  expect(await screen.findByText(/couldn’t load videos/i)).toBeInTheDocument();
});

// A multi-page handler: each request echoes the requested page back as an item,
// so tests can assert which page the grid is showing.
function paged(total = 120, pages = 2) {
  return http.get("/api/videos", ({ request }) => {
    const page = Number(new URL(request.url).searchParams.get("page") ?? "1");
    return HttpResponse.json({
      ok: true,
      data: {
        items: [
          {
            id: page,
            filename: `page-${page}.mp4`,
            thumb_sha: null,
            status: "ready",
            playable: true,
            duration: 1,
          },
        ],
        next_cursor: null,
        total,
        page,
        pages,
      },
    });
  });
}

test("clicking a page in the pager requests that page and writes ?page to the URL", async () => {
  let lastQuery = "";
  server.use(
    http.get("/api/videos", ({ request }) => {
      lastQuery = new URL(request.url).search;
      const page = Number(new URL(request.url).searchParams.get("page") ?? "1");
      return HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              id: page,
              filename: `page-${page}.mp4`,
              thumb_sha: null,
              status: "ready",
              playable: true,
              duration: 1,
            },
          ],
          next_cursor: null,
          total: 120,
          page,
          pages: 2,
        },
      });
    }),
  );
  renderLib();
  expect(await screen.findByText("page-1.mp4")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "2" }));
  await waitFor(() => expect(lastQuery).toContain("page=2"));
  await waitFor(() => expect(url()).toContain("page=2"));
  expect(await screen.findByText("page-2.mp4")).toBeInTheDocument();
});

test("changing a filter resets pagination back to the first page", async () => {
  server.use(paged());
  renderLib("/library?page=2");
  expect(await screen.findByText("page-2.mp4")).toBeInTheDocument();
  expect(url()).toContain("page=2");
  // any filter change drops ?page so results restart at page 1
  fireEvent.click(await screen.findByRole("button", { name: /^Sort:/ }));
  fireEvent.click(await screen.findByRole("radio", { name: "Oldest" }));
  await waitFor(() => expect(url()).toContain("sort=oldest"));
  await waitFor(() => expect(url()).not.toContain("page="));
});

test("search updates results and writes q to the URL (debounced)", async () => {
  renderLib();
  // default mock returns video-1..3
  expect(await screen.findByText("video-2.mp4")).toBeInTheDocument();
  const input = screen.getByRole("searchbox");
  fireEvent.change(input, { target: { value: "video-1" } });
  await waitFor(() => expect(url()).toContain("q=video-1"));
  // handler filters by filename substring -> only video-1 remains
  await waitFor(() =>
    expect(screen.queryByText("video-2.mp4")).not.toBeInTheDocument(),
  );
  expect(screen.getByText("video-1.mp4")).toBeInTheDocument();
});

test("Type filter sets filetype[] and queries it", async () => {
  let lastQuery = "";
  server.use(
    http.get("/api/videos", ({ request }) => {
      lastQuery = new URL(request.url).search;
      return HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null },
      });
    }),
  );
  renderLib();
  fireEvent.click(await screen.findByRole("button", { name: /^Type/ }));
  fireEvent.click(await screen.findByLabelText("mov"));
  await waitFor(() => expect(url()).toContain("filetype=mov"));
  await waitFor(() => expect(lastQuery).toContain("filetype=mov"));
});

test("Size filter converts human units to bytes in the URL", async () => {
  renderLib();
  fireEvent.click(await screen.findByRole("button", { name: /^Size/ }));
  fireEvent.change(await screen.findByLabelText(/Minimum size \(MB\)/), {
    target: { value: "5" },
  });
  // 5 MB -> 5_000_000 bytes
  await waitFor(() => expect(url()).toContain("size_min=5000000"));
});

test("Sort selection writes sort to the URL and queries it", async () => {
  let lastQuery = "";
  server.use(
    http.get("/api/videos", ({ request }) => {
      lastQuery = new URL(request.url).search;
      return HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null },
      });
    }),
  );
  renderLib();
  fireEvent.click(await screen.findByRole("button", { name: /^Sort:/ }));
  fireEvent.click(await screen.findByRole("radio", { name: "Oldest" }));
  await waitFor(() => expect(url()).toContain("sort=oldest"));
  await waitFor(() => expect(lastQuery).toContain("sort=oldest"));
});

test("Newest sort (default) is not persisted to the URL", async () => {
  renderLib("/library?sort=oldest");
  expect(await screen.findByText("video-1.mp4")).toBeInTheDocument();
  fireEvent.click(await screen.findByRole("button", { name: /^Sort:/ }));
  fireEvent.click(await screen.findByRole("radio", { name: "Newest" }));
  await waitFor(() => expect(url()).not.toContain("sort="));
});

test("PeopleStrip multi-select: named + unnamed group set people[]/clusters[] with default AND", async () => {
  let lastQuery = "";
  server.use(
    http.get("/api/videos", ({ request }) => {
      lastQuery = new URL(request.url).search;
      return HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null },
      });
    }),
  );
  renderLib();
  fireEvent.click(await screen.findByText("Mom"));
  fireEvent.click(await screen.findByRole("button", { name: /Group 1/ }));
  await waitFor(() => {
    expect(url()).toContain("people=1");
    expect(url()).toContain("clusters=1");
    expect(url()).toContain("match=AND");
  });
  await waitFor(() => {
    expect(lastQuery).toContain("people=1");
    expect(lastQuery).toContain("clusters=1");
  });
  // order badges appear on both selected chips
  expect(screen.getAllByTestId("order-badge").length).toBe(2);
});

test("PeopleStrip All/Any toggle flips match to OR once 2+ selected", async () => {
  renderLib();
  fireEvent.click(await screen.findByText("Mom"));
  fireEvent.click(await screen.findByText("Dad"));
  // toggle appears only with 2+
  fireEvent.click(await screen.findByRole("button", { name: "Any" }));
  await waitFor(() => expect(url()).toContain("match=OR"));
});

test("hydrates the full filter set from the URL on load", async () => {
  let lastQuery = "";
  server.use(
    http.get("/api/videos", ({ request }) => {
      lastQuery = new URL(request.url).search;
      return HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null },
      });
    }),
  );
  renderLib(
    "/library?q=foo&people=1&clusters=2&match=OR&filetype=mp4&size_min=1000000&sort=largest",
  );
  await waitFor(() => {
    expect(lastQuery).toContain("q=foo");
    expect(lastQuery).toContain("people=1");
    expect(lastQuery).toContain("clusters=2");
    expect(lastQuery).toContain("match=OR");
    expect(lastQuery).toContain("filetype=mp4");
    expect(lastQuery).toContain("size_min=1000000");
    expect(lastQuery).toContain("sort=largest");
  });
  // search box reflects the hydrated q
  expect((screen.getByRole("searchbox") as HTMLInputElement).value).toBe("foo");
});

test("Library shows the person-review banner for a single selected person", async () => {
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
    http.get("*/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 2 },
      }),
    ),
  );
  renderLib("/library?people=3");
  expect(await screen.findByTestId("person-review-banner")).toBeInTheDocument();
});

test("Library hides the person-review banner when two people are selected", async () => {
  server.use(
    http.get("*/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 2 },
      }),
    ),
  );
  renderLib("/library?people=3,4");
  await screen.findByTestId("library");
  expect(screen.queryByTestId("person-review-banner")).not.toBeInTheDocument();
});
