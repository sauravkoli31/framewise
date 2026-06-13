import { render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "react-router-dom";
import { router } from "../router";
import { ThemeProvider } from "../../theme/ThemeProvider";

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
