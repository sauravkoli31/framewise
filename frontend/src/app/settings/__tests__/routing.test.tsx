import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { createMemoryRouter, Navigate, RouterProvider } from "react-router-dom";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { AppearanceSettings } from "../AppearanceSettings";
import { ProcessingSettings } from "../ProcessingSettings";
import { SettingsLayout } from "../SettingsLayout";
import { SourcesSettings } from "../SourcesSettings";
import { SystemSettings } from "../SystemSettings";

const settingsRoute = {
  path: "/settings",
  element: <SettingsLayout />,
  children: [
    { index: true, element: <Navigate to="appearance" replace /> },
    { path: "appearance", element: <AppearanceSettings /> },
    { path: "sources", element: <SourcesSettings /> },
    { path: "processing", element: <ProcessingSettings /> },
    { path: "system", element: <SystemSettings /> },
  ],
};

function renderAt(path: string): ReactElement | ReturnType<typeof render> {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createMemoryRouter([settingsRoute], {
    initialEntries: [path],
  });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>
        <RouterProvider router={router} />
      </QueryClientProvider>
    </ThemeProvider>,
  );
}

test("/settings redirects to the appearance page", async () => {
  renderAt("/settings");
  expect(
    await screen.findByRole("button", { name: /toggle light or dark theme/i }),
  ).toBeInTheDocument();
});

test("/settings/sources renders the sources page", async () => {
  renderAt("/settings/sources");
  expect(
    await screen.findByRole("heading", { name: "Video libraries" }),
  ).toBeInTheDocument();
});

test("/settings/processing renders the ML processing page", async () => {
  renderAt("/settings/processing");
  expect(
    await screen.findByRole("heading", { name: "ML Processing" }),
  ).toBeInTheDocument();
});

test("/settings/system renders the hardware page", async () => {
  renderAt("/settings/system");
  expect(
    await screen.findByRole("heading", { name: "Hardware" }),
  ).toBeInTheDocument();
});
