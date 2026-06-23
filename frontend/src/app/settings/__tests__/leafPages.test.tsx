import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { ThemeProvider } from "../../../theme/ThemeProvider";
import { AppearanceSettings } from "../AppearanceSettings";
import { ProcessingSettings } from "../ProcessingSettings";
import { SystemSettings } from "../SystemSettings";

function renderWithProviders(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <ThemeProvider>
      <QueryClientProvider client={client}>{ui}</QueryClientProvider>
    </ThemeProvider>,
  );
}

test("Appearance page renders the theme toggle", async () => {
  renderWithProviders(<AppearanceSettings />);
  expect(
    await screen.findByRole("button", { name: /toggle light or dark theme/i }),
  ).toBeInTheDocument();
});

test("Processing page renders the ML Processing panel", async () => {
  renderWithProviders(<ProcessingSettings />);
  expect(
    await screen.findByRole("heading", { name: "ML Processing" }),
  ).toBeInTheDocument();
});

test("System page renders the Hardware panel", async () => {
  renderWithProviders(<SystemSettings />);
  expect(
    await screen.findByRole("heading", { name: "Hardware" }),
  ).toBeInTheDocument();
});
