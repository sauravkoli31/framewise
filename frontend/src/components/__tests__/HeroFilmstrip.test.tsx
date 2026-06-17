import { fireEvent, render, screen } from "@testing-library/react";
import type { FilmstripItem } from "../HeroFilmstrip";
import { HeroFilmstrip } from "../HeroFilmstrip";

const HERO_SHA = "ab".repeat(32);
const SAMPLE_SHA = "cd".repeat(32);

const items: FilmstripItem[] = [
  { cluster_id: 1, hero_sha: HERO_SHA, sample: null },
  { cluster_id: 2, hero_sha: null, sample: SAMPLE_SHA },
  { cluster_id: 3, hero_sha: null, sample: null },
];

it("renders one tile (button) per item", () => {
  render(<HeroFilmstrip items={items} overflow={0} onJump={() => {}} />);
  expect(screen.getAllByRole("button")).toHaveLength(3);
});

it("tile image src prefers hero_crops/<hero_sha>", () => {
  render(<HeroFilmstrip items={[items[0]]} overflow={0} onJump={() => {}} />);
  const tile = screen.getByRole("button", { name: /group 1/i });
  const img = tile.querySelector("img");
  expect(img).not.toBeNull();
  expect(img).toHaveAttribute("src", `/api/artifacts/hero_crops/${HERO_SHA}`);
});

it("prefers hero_crops when both hero_sha and sample are non-null", () => {
  const bothItem: FilmstripItem = {
    cluster_id: 99,
    hero_sha: HERO_SHA,
    sample: SAMPLE_SHA,
  };
  render(<HeroFilmstrip items={[bothItem]} overflow={0} onJump={() => {}} />);
  const tile = screen.getByRole("button", { name: /group 99/i });
  const img = tile.querySelector("img");
  expect(img).not.toBeNull();
  expect(img).toHaveAttribute("src", `/api/artifacts/hero_crops/${HERO_SHA}`);
});

it("tile falls back to crops/<sample> when no hero_sha", () => {
  render(<HeroFilmstrip items={[items[1]]} overflow={0} onJump={() => {}} />);
  const tile = screen.getByRole("button", { name: /group 2/i });
  const img = tile.querySelector("img");
  expect(img).not.toBeNull();
  expect(img).toHaveAttribute("src", `/api/artifacts/crops/${SAMPLE_SHA}`);
});

it("renders a div placeholder (no img) when both shas are null", () => {
  render(<HeroFilmstrip items={[items[2]]} overflow={0} onJump={() => {}} />);
  const tile = screen.getByRole("button", { name: /group 3/i });
  expect(tile.querySelector("img")).toBeNull();
  expect(tile.querySelector("div")).not.toBeNull();
});

it("renders +N overflow badge only when overflow > 0", () => {
  const { rerender } = render(
    <HeroFilmstrip items={items} overflow={0} onJump={() => {}} />,
  );
  expect(screen.queryByText(/^\+\d/)).toBeNull();

  rerender(<HeroFilmstrip items={items} overflow={5} onJump={() => {}} />);
  expect(screen.getByText("+5")).toBeInTheDocument();
});

it("clicking a tile calls onJump with the cluster_id", () => {
  const spy = vi.fn();
  render(<HeroFilmstrip items={items} overflow={0} onJump={spy} />);
  fireEvent.click(screen.getByRole("button", { name: /group 2/i }));
  expect(spy).toHaveBeenCalledWith(2);
});

it("disabled blocks onJump from firing", () => {
  const spy = vi.fn();
  render(<HeroFilmstrip items={items} overflow={0} onJump={spy} disabled />);
  // disabled + pointer-events-none: fireEvent still dispatches but button is disabled
  screen.getAllByRole("button").forEach((btn) => {
    fireEvent.click(btn);
  });
  expect(spy).not.toHaveBeenCalled();
});

it("renders nothing (no container) when items is empty", () => {
  render(<HeroFilmstrip items={[]} overflow={0} onJump={() => {}} />);
  expect(screen.queryByTestId("hero-filmstrip")).toBeNull();
});
