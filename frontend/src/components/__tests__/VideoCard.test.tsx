import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, test, vi } from "vitest";
import { VideoCard } from "../VideoCard";

const base = {
  id: 3,
  filename: "Sunset Drive.mp4",
  thumb_sha: "thumbsha",
  status: "ready" as const,
  playable: true,
  duration: 760,
  size: 1_100_000_000,
  fs_created: null,
};

test("renders thumbnail, filename and duration", () => {
  render(
    <MemoryRouter>
      <VideoCard card={base} />
    </MemoryRouter>,
  );
  const img = screen.getByAltText("Sunset Drive.mp4") as HTMLImageElement;
  expect(img.src).toContain("/api/artifacts/thumbnails/thumbsha");
  expect(screen.getByText("Sunset Drive.mp4")).toBeInTheDocument();
  expect(screen.getByText("12:40")).toBeInTheDocument();
});

test("renders face-dots when people are present", () => {
  render(
    <MemoryRouter>
      <VideoCard
        card={{ ...base, people: [{ id: 1, name: "Ana", cover_sha: "x" }] }}
      />
    </MemoryRouter>,
  );
  expect(screen.getByTestId("face-dots")).toBeInTheDocument();
});

test("links to the detail route", () => {
  render(
    <MemoryRouter>
      <VideoCard card={base} />
    </MemoryRouter>,
  );
  const link = screen.getByRole("link");
  expect(link).toHaveAttribute("href", "/library/3");
});

test("shows no preview placeholder when thumb is missing", () => {
  render(
    <MemoryRouter>
      <VideoCard card={{ ...base, thumb_sha: null }} />
    </MemoryRouter>,
  );
  expect(screen.queryByRole("img")).toBeNull();
  expect(screen.getByText("no preview")).toBeInTheDocument();
});

test("shows StatusChip only for non-ready status", () => {
  const { rerender } = render(
    <MemoryRouter>
      <VideoCard
        card={{
          ...base,
          status: "preview_only",
          playable: false,
          thumb_sha: null,
        }}
      />
    </MemoryRouter>,
  );
  expect(screen.getByText("Preview only")).toBeInTheDocument();

  rerender(
    <MemoryRouter>
      <VideoCard card={base} />
    </MemoryRouter>,
  );
  expect(screen.queryByText("Preview only")).toBeNull();
});

test("does not render face-dots when no people", () => {
  render(
    <MemoryRouter>
      <VideoCard card={base} />
    </MemoryRouter>,
  );
  expect(screen.queryByTestId("face-dots")).toBeNull();
});

test("shows a hover-preview overlay after the hover-intent delay, removes it on leave", () => {
  vi.useFakeTimers();
  render(
    <MemoryRouter>
      <VideoCard card={base} />
    </MemoryRouter>,
  );
  const link = screen.getByRole("link");
  expect(screen.queryByTestId("hover-preview")).toBeNull();
  fireEvent.mouseEnter(link);
  act(() => vi.advanceTimersByTime(400));
  const pv = screen.getByTestId("hover-preview") as HTMLImageElement;
  expect(pv.src).toContain("/api/videos/3/preview");
  fireEvent.mouseLeave(link);
  expect(screen.queryByTestId("hover-preview")).toBeNull();
  vi.useRealTimers();
});
