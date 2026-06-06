import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { VideoCard } from "../VideoCard";
import type { VideoCard as Card } from "../../lib/api/models";

const base: Card = { id: 7, filename: "trip.mp4", thumb_sha: "abc",
  status: "ready", playable: true, duration: 65 };

function wrap(card: Card) {
  return render(<MemoryRouter><VideoCard card={card} /></MemoryRouter>);
}

test("links to the detail route and shows filename + duration", () => {
  wrap(base);
  const link = screen.getByRole("link");
  expect(link).toHaveAttribute("href", "/library/7");
  expect(screen.getByText("trip.mp4")).toBeInTheDocument();
  expect(screen.getByText("1:05")).toBeInTheDocument();
});

test("renders thumbnail from artifact url when present", () => {
  wrap(base);
  expect(screen.getByRole("img")).toHaveAttribute("src", "/api/artifacts/thumbnails/abc");
});

test("shows a placeholder (no img) when thumb missing, and a Preview-only chip", () => {
  wrap({ ...base, thumb_sha: null, status: "preview_only", playable: false });
  expect(screen.queryByRole("img")).toBeNull();
  expect(screen.getByText("Preview only")).toBeInTheDocument();
});
