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

test("review banner shows count + link when total > 0", async () => {
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 3 },
      }),
    ),
  );
  renderPeople();
  const banner = await screen.findByTestId("review-banner");
  expect(banner).toHaveTextContent("3 face groups waiting to be named");
  const link = within(banner).getByRole("link", { name: /review now/i });
  expect(link).toHaveAttribute("href", "/review");
});

test("review banner uses singular for a single group", async () => {
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 1 },
      }),
    ),
  );
  renderPeople();
  const banner = await screen.findByTestId("review-banner");
  expect(banner).toHaveTextContent("1 face group waiting to be named");
  expect(banner).not.toHaveTextContent("face groups");
});

test("review banner hidden when total is 0", async () => {
  server.use(
    http.get("/api/clusters/review", () =>
      HttpResponse.json({
        ok: true,
        data: { items: [], next_cursor: null, total: 0 },
      }),
    ),
  );
  renderPeople();
  // people grid renders, but no banner
  await screen.findByTestId("people");
  expect(screen.queryByTestId("review-banner")).not.toBeInTheDocument();
});
