import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryRouter, RouterProvider } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { server } from "../../mocks/server";
import { People } from "../People";

function renderPeople() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter([{ path: "/people", element: <People /> }], { initialEntries: ["/people"] });
  return render(<QueryClientProvider client={client}><RouterProvider router={r} /></QueryClientProvider>);
}

test("lists people with a link to their videos", async () => {
  renderPeople();
  const mom = await screen.findByText("Mom");
  const link = mom.closest("a");
  expect(link).toHaveAttribute("href", "/library?people=1");
});

test("renames a person", async () => {
  let renamed: unknown = null;
  server.use(http.post("/api/people/1/rename", async ({ request }) => {
    renamed = await request.json();
    return HttpResponse.json({ ok: true, data: { id: 1, name: "Mum" } });
  }));
  renderPeople();
  fireEvent.click((await screen.findAllByRole("button", { name: /rename/i }))[0]);
  const input = await screen.findByRole("textbox");
  fireEvent.change(input, { target: { value: "Mum" } });
  fireEvent.submit(input.closest("form")!);
  await waitFor(() => expect(renamed).toEqual({ name: "Mum" }));
});

test("empty state when no people", async () => {
  server.use(http.get("/api/people", () =>
    HttpResponse.json({ ok: true, data: { items: [] } })));
  renderPeople();
  expect(await screen.findByTestId("empty-state")).toBeInTheDocument();
});
