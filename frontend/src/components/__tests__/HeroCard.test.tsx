import { fireEvent, render, screen } from "@testing-library/react";
import { HeroCard } from "../HeroCard";

const HERO = "ab".repeat(32);
const CROP = "cd".repeat(32);

it("renders the hero image and counts badge", () => {
  render(
    <HeroCard
      heroSha={HERO}
      fallbackSha={null}
      faces={42}
      videos={3}
      onExpand={() => {}}
    />,
  );
  expect(screen.getByRole("img")).toHaveAttribute(
    "src",
    `/api/artifacts/hero_crops/${HERO}`,
  );
  expect(screen.getByText("42 faces · 3 videos")).toBeInTheDocument();
});

it("prefers the hero over the fallback when both are present", () => {
  render(
    <HeroCard
      heroSha={HERO}
      fallbackSha={CROP}
      faces={5}
      videos={2}
      onExpand={() => {}}
    />,
  );
  expect(screen.getByRole("img")).toHaveAttribute(
    "src",
    `/api/artifacts/hero_crops/${HERO}`,
  );
});

it("falls back to the sample crop when no hero", () => {
  render(
    <HeroCard
      heroSha={null}
      fallbackSha={CROP}
      faces={1}
      videos={1}
      onExpand={() => {}}
    />,
  );
  expect(screen.getByRole("img")).toHaveAttribute(
    "src",
    `/api/artifacts/crops/${CROP}`,
  );
  expect(screen.getByText("1 face · 1 video")).toBeInTheDocument();
});

it("renders a placeholder when no image at all", () => {
  render(
    <HeroCard
      heroSha={null}
      fallbackSha={null}
      faces={2}
      videos={1}
      onExpand={() => {}}
    />,
  );
  expect(screen.queryByRole("img")).toBeNull();
  expect(screen.getByTestId("hero-card")).toBeInTheDocument();
});

it("calls onExpand on click and is disabled when disabled", () => {
  const spy = vi.fn();
  const { rerender } = render(
    <HeroCard
      heroSha={HERO}
      fallbackSha={null}
      faces={1}
      videos={1}
      onExpand={spy}
    />,
  );
  fireEvent.click(screen.getByTestId("hero-card"));
  expect(spy).toHaveBeenCalledOnce();
  rerender(
    <HeroCard
      heroSha={HERO}
      fallbackSha={null}
      faces={1}
      videos={1}
      onExpand={spy}
      disabled
    />,
  );
  fireEvent.click(screen.getByTestId("hero-card"));
  expect(spy).toHaveBeenCalledOnce(); // still once — disabled button doesn't fire
});
