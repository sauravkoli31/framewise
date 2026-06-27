import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { CandidateTile } from "../CandidateTile";

test("renders the crop image with correct src and loading=lazy", () => {
  render(
    <CandidateTile
      imgSha="aabbcc"
      count={3}
      selected={false}
      onToggle={vi.fn()}
    />,
  );
  const img = screen.getByRole("img");
  expect(img).toHaveAttribute("src", "/api/artifacts/crops/aabbcc");
  expect(img).toHaveAttribute("loading", "lazy");
});

test("uses the hero_crops kind when kind='hero_crops' (cluster hero, regression: was hardcoded crops -> 404)", () => {
  render(
    <CandidateTile
      imgSha="heroaabbcc"
      kind="hero_crops"
      count={4}
      selected={false}
      onToggle={vi.fn()}
    />,
  );
  expect(screen.getByRole("img")).toHaveAttribute(
    "src",
    "/api/artifacts/hero_crops/heroaabbcc",
  );
});

test("defaults to the crops kind when kind is omitted", () => {
  render(
    <CandidateTile
      imgSha="cropsha"
      count={1}
      selected={false}
      onToggle={vi.fn()}
    />,
  );
  expect(screen.getByRole("img")).toHaveAttribute(
    "src",
    "/api/artifacts/crops/cropsha",
  );
});

test("renders the count", () => {
  render(
    <CandidateTile
      imgSha="aabbcc"
      count={7}
      selected={false}
      onToggle={vi.fn()}
    />,
  );
  expect(screen.getByText(/7/)).toBeInTheDocument();
});

test("calls onToggle when clicked", () => {
  const onToggle = vi.fn();
  render(
    <CandidateTile
      imgSha="aabbcc"
      count={2}
      selected={false}
      onToggle={onToggle}
    />,
  );
  fireEvent.click(screen.getByRole("button"));
  expect(onToggle).toHaveBeenCalledTimes(1);
});

test("reflects selected state via aria-pressed", () => {
  const { rerender } = render(
    <CandidateTile
      imgSha="aabbcc"
      count={2}
      selected={false}
      onToggle={vi.fn()}
    />,
  );
  expect(screen.getByRole("button")).toHaveAttribute("aria-pressed", "false");

  rerender(
    <CandidateTile
      imgSha="aabbcc"
      count={2}
      selected={true}
      onToggle={vi.fn()}
    />,
  );
  expect(screen.getByRole("button")).toHaveAttribute("aria-pressed", "true");
});

test("renders optional label when provided", () => {
  render(
    <CandidateTile
      imgSha="aabbcc"
      count={1}
      selected={false}
      onToggle={vi.fn()}
      label="Strong match"
    />,
  );
  expect(screen.getByText("Strong match")).toBeInTheDocument();
});

test("count badge uses the provided noun (countNoun='video')", () => {
  render(
    <CandidateTile
      imgSha="aabbcc"
      count={3}
      countNoun="video"
      selected={false}
      onToggle={vi.fn()}
    />,
  );
  expect(screen.getByText("3 videos")).toBeInTheDocument();
});

test("count badge defaults to the 'face' noun", () => {
  render(
    <CandidateTile
      imgSha="aabbcc"
      count={1}
      selected={false}
      onToggle={vi.fn()}
    />,
  );
  expect(screen.getByText("1 face")).toBeInTheDocument();
});
