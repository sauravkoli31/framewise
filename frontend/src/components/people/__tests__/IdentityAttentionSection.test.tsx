import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test } from "vitest";
import { IdentityAttentionSection } from "../IdentityAttentionSection";

test("links likely groups and missing references to focused flows", async () => {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <IdentityAttentionSection />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(
    await screen.findByRole("link", {
      name: /review 1 likely groups for mom/i,
    }),
  ).toHaveAttribute("href", "/review?person=1");
  expect(
    screen.getByRole("link", { name: /add reference photo for dad/i }),
  ).toHaveAttribute("href", "/people/2#references");
});
