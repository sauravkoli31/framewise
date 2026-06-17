import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import type { MatchMode } from "../../lib/api/models";
import { PeopleFilter } from "../PeopleFilter";

function setup(
  onChange: (selected: number[], match?: MatchMode) => void = () => {},
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <PeopleFilter selected={[]} match="AND" onChange={onChange} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

test("lists people from the API and toggles selection", async () => {
  const changes: number[][] = [];
  setup((sel) => changes.push(sel));
  const mom = await screen.findByText("Mom");
  fireEvent.click(mom);
  expect(changes.at(-1)).toEqual([1]);
});

test("toggles AND/OR match", async () => {
  let lastMatch = "AND";
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <PeopleFilter
          selected={[1, 2]}
          match="AND"
          onChange={(_s, m) => {
            if (m) lastMatch = m;
          }}
        />
      </MemoryRouter>
    </QueryClientProvider>,
  );
  fireEvent.click(await screen.findByRole("button", { name: /OR/i }));
  expect(lastMatch).toBe("OR");
});
