import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { server } from "../../mocks/server";
import { PersonDetail } from "../PersonDetail";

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
};

const PERSON_NO_REF = {
  id: 2,
  name: "Dad",
  cover_crop_sha: null,
  references: [],
  video_count: 0,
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

test("PhotosPanel is mounted and enrich affordance (Add photos toggle) is present", async () => {
  mockPersonEndpoint(PERSON_WITH_REF);
  renderDetail(1);

  await screen.findByText("Mom");

  // The right-rail PhotosPanel is always in the DOM (hidden via CSS at narrow widths)
  expect(screen.getByTestId("photos-panel")).toBeInTheDocument();

  // The narrow-viewport "Add photos" toggle button is the entry point for < lg
  const toggle = screen.getByTestId("add-photos-toggle");
  expect(toggle).toBeInTheDocument();

  // Clicking toggle reveals a second panel
  const panelsBefore = screen.queryAllByTestId("photos-panel");
  fireEvent.click(toggle);
  const panelsAfter = screen.queryAllByTestId("photos-panel");
  expect(panelsAfter.length).toBeGreaterThan(panelsBefore.length);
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

test("shows 404 state when person not found", async () => {
  server.use(
    http.get("/api/people/999", () =>
      HttpResponse.json({ ok: false, error: "not found" }, { status: 404 }),
    ),
  );
  renderDetail(999);

  expect(await screen.findByText(/person not found/i)).toBeInTheDocument();
});
