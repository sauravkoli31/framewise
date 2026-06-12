import { render, screen, fireEvent } from "@testing-library/react";
import { ImageSizeSlider } from "../ImageSizeSlider";
import { FaceGrid } from "../FaceGrid";
import type { ClusterFace } from "../../lib/api/models";

test("slider emits the chosen numeric value", () => {
  let got = 0;
  render(<ImageSizeSlider value={72} onChange={(n) => { got = n; }} min={48} max={160} />);
  // Fix #1: thumb must carry the accessible name passed via aria-label
  const thumb = screen.getByRole("slider", { name: "Image size" });
  // Radix Slider thumb surfaces aria-valuenow, not .value
  expect(thumb).toHaveAttribute("aria-valuenow", "72");
  // ArrowRight increments by one step (step=4 in ImageSizeSlider)
  fireEvent.keyDown(thumb, { key: "ArrowRight" });
  expect(got).toBe(76); // 72 + 4
  // Keyboard End jumps to max; assert onChange is called with the numeric max value
  fireEvent.keyDown(thumb, { key: "End" });
  expect(got).toBe(160);
});

test("FaceGrid tileMin drives the auto-fill column min width", () => {
  const faces: ClusterFace[] = [{ id: 1, crop_sha: "aa", det_score: 0.9 }];
  render(<FaceGrid faces={faces} selected={new Set([1])} onToggle={() => {}} tileMin={120} />);
  const grid = screen.getByTestId("face-grid");
  expect(grid.style.gridTemplateColumns).toContain("120px");
});

test("FaceGrid defaults to a 72px tile min when tileMin is omitted", () => {
  const faces: ClusterFace[] = [{ id: 1, crop_sha: "aa", det_score: 0.9 }];
  render(<FaceGrid faces={faces} selected={new Set([1])} onToggle={() => {}} />);
  expect(screen.getByTestId("face-grid").style.gridTemplateColumns).toContain("72px");
});
