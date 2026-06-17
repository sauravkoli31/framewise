import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import type { ProgressVideo } from "../../lib/api/models";
import { VideoProgressPoster } from "../VideoProgressPoster";

const base: ProgressVideo = {
  id: 1,
  filename: "clip.mp4",
  valid: true,
  current_step: "DETECT_FACES",
  eta_seconds: 21,
  thumbnail_sha: "sha1",
  container: "mp4",
  size: 1_100_000_000,
  duration: 740,
  width: 1920,
  height: 1080,
  steps: [
    { name: "PROBE", state: "done", duration_s: 1 },
    { name: "DETECT_FACES", state: "running", duration_s: null },
  ],
};

test("renders the thumbnail, duration and running sub-line", () => {
  render(<VideoProgressPoster video={base} />);
  const img = screen.getByAltText("clip.mp4") as HTMLImageElement;
  expect(img.src).toContain("/api/artifacts/thumbnails/sha1");
  expect(screen.getByText("12:20")).toBeInTheDocument();
  expect(screen.getByText(/Detecting faces · ~21s/)).toBeInTheDocument();
});

test("shows a placeholder when no thumbnail", () => {
  render(<VideoProgressPoster video={{ ...base, thumbnail_sha: null }} />);
  expect(screen.getByText("no preview")).toBeInTheDocument();
});
