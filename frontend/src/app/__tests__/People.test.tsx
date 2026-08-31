import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { server } from "../../mocks/server";
import { People } from "../People";

function renderPeople() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const r = createMemoryRouter([{ path: "/people", element: <People /> }], {
    initialEntries: ["/people"],
  });
  return render(
    <QueryClientProvider client={client}>
      <RouterProvider router={r} />
    </QueryClientProvider>,
  );
}

test("lists people with a link to their videos", async () => {
  renderPeople();
  const mom = await screen.findByText("Mom");
  const link = mom.closest("a");
  expect(link).toHaveAttribute("href", "/library?people=1");
});

test("renames a person", async () => {
  let renamed: unknown = null;
  server.use(
    http.post("/api/people/1/rename", async ({ request }) => {
      renamed = await request.json();
      return HttpResponse.json({ ok: true, data: { id: 1, name: "Mum" } });
    }),
  );
  renderPeople();
  fireEvent.click(
    (await screen.findAllByRole("button", { name: /rename/i }))[0],
  );
  const input = await screen.findByRole("textbox");
  fireEvent.change(input, { target: { value: "Mum" } });
  fireEvent.submit(input.closest("form")!);
  await waitFor(() => expect(renamed).toEqual({ name: "Mum" }));
});

test("rename control is an icon button pinned top-right, revealed on hover", async () => {
  renderPeople();
  const btn = (await screen.findAllByRole("button", { name: /rename/i }))[0];
  expect(btn.querySelector("svg")).toBeInTheDocument(); // an icon, not a text label
  expect(btn).not.toHaveTextContent("rename");
  expect(btn.className).toMatch(/absolute/); // pinned to the corner
  expect(btn.className).toMatch(/top-2/);
  expect(btn.className).toMatch(/right-2/);
  expect(btn.className).toMatch(/opacity-0/); // hidden until the card is hovered
  expect(btn.className).toMatch(/group-hover:opacity-100/);
  expect(btn.className).toMatch(/focus-visible:opacity-100/); // still reachable by keyboard
});

test("empty state when no people", async () => {
  server.use(
    http.get("/api/people", () =>
      HttpResponse.json({ ok: true, data: { items: [] } }),
    ),
  );
  renderPeople();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});

test("shows unreviewed groups as ready even when no people are named", async () => {
  server.use(
    http.get("/api/people", () =>
      HttpResponse.json({ ok: true, data: { items: [] } }),
    ),
    http.get("/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 3 },
      }),
    ),
  );
  renderPeople();

  const link = await screen.findByRole("link", {
    name: /3 face groups ready to review/i,
  });
  expect(link).toHaveAttribute("href", "/review");
  expect(screen.getByTestId("empty-state")).toBeInTheDocument();
});

test("needs-attention lane links to a focused person review", async () => {
  renderPeople();
  const link = await screen.findByRole("link", {
    name: /review 1 likely groups for mom/i,
  });
  expect(link).toHaveAttribute("href", "/review?person=1");
});

test("photo creation is on demand instead of a permanent rail", async () => {
  renderPeople();
  expect(screen.queryByTestId("photos-panel")).not.toBeInTheDocument();
  fireEvent.click(
    await screen.findByRole("button", { name: /add person from photos/i }),
  );
  expect(await screen.findByTestId("photos-panel")).toBeInTheDocument();
});

test("needs-attention lane is hidden when there is no identity work", async () => {
  server.use(
    http.get("/api/identity/attention", () =>
      HttpResponse.json({
        ok: true,
        data: {
          summary: {
            review_total: 0,
            confident_total: 0,
            people_missing_references: 0,
          },
          likely_people: [],
          missing_references: [],
        },
      }),
    ),
  );
  renderPeople();
  await screen.findByTestId("people");
  expect(
    screen.queryByRole("heading", { name: /needs attention/i }),
  ).not.toBeInTheDocument();
});
