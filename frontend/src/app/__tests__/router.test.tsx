import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryRouter } from "react-router-dom";
import { routes } from "../router";

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const r = createMemoryRouter(routes, { initialEntries: [path] });
  return render(<QueryClientProvider client={client}><RouterProvider router={r} /></QueryClientProvider>);
}

test("index route renders Home inside Shell", async () => {
  renderAt("/");
  expect(await screen.findByTestId("home")).toBeInTheDocument();
  expect(screen.getByText("◢ Framewise")).toBeInTheDocument();
});

test("/library renders Library", async () => {
  renderAt("/library");
  expect(await screen.findByTestId("library")).toBeInTheDocument();
});

test("/people shows the Plan-5 stub", async () => {
  renderAt("/people");
  expect(await screen.findByTestId("people-stub")).toBeInTheDocument();
});
