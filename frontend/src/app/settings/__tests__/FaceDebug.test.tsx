import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { server } from "../../../mocks/server";
import { FaceDebug } from "../FaceDebug";

function renderPage() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <FaceDebug />
    </QueryClientProvider>,
  );
}

test("shows compact face cards with exact confidence in API order", async () => {
  server.use(
    http.get("/api/faces/debug", ({ request }) => {
      const params = new URL(request.url).searchParams;
      expect(params.get("min_confidence")).toBe("0.5");
      expect(params.get("max_confidence")).toBe("0.6");
      return HttpResponse.json({
        ok: true,
        data: {
          items: [
            { id: 12, crop_sha: "low", det_score: 0.500001 },
            { id: 15, crop_sha: "high", det_score: 0.599999 },
          ],
          next_cursor: null,
        },
      });
    }),
  );

  renderPage();

  const grid = await screen.findByTestId("face-debug-grid");
  const cards = within(grid).getAllByRole("article");
  expect(cards).toHaveLength(2);
  expect(cards[0]).toHaveTextContent("0.500001");
  expect(cards[0]).toHaveTextContent("Face #12");
  expect(cards[1]).toHaveTextContent("0.599999");
  expect(within(cards[0]).getByRole("img")).toHaveAttribute(
    "src",
    "/api/artifacts/crops/low",
  );
});

test("applies a free-text range with strict comparison semantics", async () => {
  let requests = 0;
  server.use(
    http.get("/api/faces/debug", ({ request }) => {
      requests += 1;
      const params = new URL(request.url).searchParams;
      if (requests === 2) {
        expect(params.get("min_confidence")).toBe("0");
        expect(params.get("max_confidence")).toBe("0.6");
        expect(params.get("max_exclusive")).toBe("true");
      }
      return HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null },
      });
    }),
  );
  renderPage();
  await screen.findByText("No faces in this confidence range.");

  fireEvent.change(screen.getByLabelText("Confidence range expression"), {
    target: { value: "<0.60" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Apply range" }));

  expect(
    await screen.findByText("0.000 ≤ confidence < 0.600"),
  ).toBeInTheDocument();
  expect(requests).toBe(2);
});

test("explains an invalid free-text range without issuing a request", async () => {
  let requests = 0;
  server.use(
    http.get("/api/faces/debug", () => {
      requests += 1;
      return HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null },
      });
    }),
  );
  renderPage();
  await screen.findByText("No faces in this confidence range.");

  fireEvent.change(screen.getByLabelText("Confidence range expression"), {
    target: { value: "not a range" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Apply range" }));

  expect(
    screen.getByText("Enter a confidence range between 0 and 1"),
  ).toBeInTheDocument();
  expect(requests).toBe(1);
});

test("loads the next ascending page on request", async () => {
  const cursors: Array<string | null> = [];
  server.use(
    http.get("/api/faces/debug", ({ request }) => {
      const cursor = new URL(request.url).searchParams.get("cursor");
      cursors.push(cursor);
      return HttpResponse.json({
        ok: true,
        data: cursor
          ? {
              items: [{ id: 2, crop_sha: "two", det_score: 0.52 }],
              next_cursor: null,
            }
          : {
              items: [{ id: 1, crop_sha: "one", det_score: 0.51 }],
              next_cursor: "next-page",
            },
      });
    }),
  );
  renderPage();
  await screen.findByText("Face #1");

  fireEvent.click(screen.getByRole("button", { name: "Load more faces" }));

  expect(await screen.findByText("Face #2")).toBeInTheDocument();
  expect(cursors).toEqual([null, "next-page"]);
});
