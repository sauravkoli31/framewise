import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import type { ProgressVideo } from "../../lib/api/models";
import { VideoProgressRow } from "../VideoProgressRow";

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

test("renders filename, meta, running status and an animated fill", () => {
  const { container } = render(<VideoProgressRow video={base} />);
  expect(screen.getByText("clip.mp4")).toBeInTheDocument();
  expect(screen.getByText(/1080p/)).toBeInTheDocument();
  expect(screen.getByText("Detecting faces")).toBeInTheDocument();
  expect(screen.getByText("~21s")).toBeInTheDocument();
  expect(container.querySelector(".fw-run-fill")).not.toBeNull();
});

test("falls back to a placeholder when no thumbnail", () => {
  render(<VideoProgressRow video={{ ...base, thumbnail_sha: null }} />);
  expect(screen.queryByAltText("clip.mp4")).toBeNull();
});
