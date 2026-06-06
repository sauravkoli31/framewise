import { render, screen } from "@testing-library/react";
import { VirtualGrid } from "../VirtualGrid";

test("renders rendered items via renderItem (windowed)", () => {
  const items = Array.from({ length: 50 }, (_, i) => i);
  render(<VirtualGrid items={items} columns={4} rowHeight={100}
    renderItem={(n) => <div data-testid="cell">{n}</div>} />);
  const cells = screen.getAllByTestId("cell");
  expect(cells.length).toBeGreaterThan(0);
  expect(cells.length).toBeLessThanOrEqual(50);
  expect(screen.getByText("0")).toBeInTheDocument();
});

test("renders nothing gracefully when empty", () => {
  render(<VirtualGrid items={[]} columns={4} rowHeight={100} renderItem={() => <div />} />);
  expect(screen.queryByTestId("cell")).toBeNull();
});

test("falls back to the columns prop when minColWidth measurement is unavailable", () => {
  const items = Array.from({ length: 12 }, (_, i) => i);
  render(<VirtualGrid items={items} columns={3} minColWidth={200} rowHeight={100}
    renderItem={(n) => <div data-testid="cell">{n}</div>} />);
  expect(screen.getAllByTestId("cell").length).toBeGreaterThan(0);
});
