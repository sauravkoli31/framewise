import { render, screen, fireEvent } from "@testing-library/react";
import { ImageSizeSlider } from "../ImageSizeSlider";
import { FaceGrid } from "../FaceGrid";
import type { ClusterFace } from "../../lib/api/models";

test("slider emits the chosen numeric value", () => {
  let got = 0;
  render(<ImageSizeSlider value={72} onChange={(n) => { got = n; }} min={48} max={160} />);
  const range = screen.getByRole("slider") as HTMLInputElement;
  expect(range.value).toBe("72");
  fireEvent.change(range, { target: { value: "120" } });
  expect(got).toBe(120);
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
