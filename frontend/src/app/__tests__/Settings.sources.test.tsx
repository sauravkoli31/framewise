import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { server } from "../../mocks/server";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { Settings } from "../Settings";

function renderSettings() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <Settings />
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

// Override the default sources handler to include one unavailable source
function withUnavailableSource() {
  server.use(
    http.get("/api/sources", () =>
      HttpResponse.json({
        ok: true,
        data: {
          items: [
            {
              id: 1,
              label: "Home videos",
              root_path: "/media/home",
              type: "local",
              status: "idle",
            },
            {
              id: 2,
              label: "NAS Movies",
              root_path: "/mnt/nas/movies",
              type: "local",
              status: "unavailable",
            },
          ],
        },
      }),
    ),
  );
}

test("add-source form: submitting an absolute path calls add.mutate with that path", async () => {
  let added: unknown = null;
  server.use(
    http.post("/api/sources", async ({ request }) => {
      added = await request.json();
      return HttpResponse.json({
        ok: true,
        data: {
          id: 3,
          label: "Movies",
          root_path: "/media/movies",
          type: "local",
          status: "pending",
        },
      });
    }),
  );
  renderSettings();
  // Wait for the form to be present
  expect(await screen.findByLabelText(/folder path/i)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText(/folder path/i), {
    target: { value: "/media/movies" },
  });
  fireEvent.change(screen.getByLabelText(/label/i), {
    target: { value: "Movies" },
  });
  fireEvent.click(screen.getByRole("button", { name: /add source/i }));
  await waitFor(() =>
    expect(added).toEqual({ sub_path: "/media/movies", label: "Movies" }),
  );
});

test("source list: unavailable source renders a visible warning hint", async () => {
  withUnavailableSource();
  renderSettings();
  // The unavailable source should be visible
  expect(await screen.findByText("NAS Movies")).toBeInTheDocument();
  // Should render some text matching /unavailable|not reachable/i
  const hint = await screen.findByText(
    /path not reachable|not reachable|unavailable/i,
  );
  expect(hint).toBeInTheDocument();
  // The hint should have a warning colour class
  expect(hint.className).toMatch(/amber/);
});
