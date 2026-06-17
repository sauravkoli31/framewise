import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { RouterProvider } from "react-router-dom";
import { ThemeProvider } from "../../theme/ThemeProvider";
import { router } from "../router";

function wrapper({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return (
    <ThemeProvider>
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    </ThemeProvider>
  );
}

test("renders home", () => {
  render(<RouterProvider router={router} />, { wrapper });
  expect(screen.getByTestId("home")).toBeInTheDocument();
});
