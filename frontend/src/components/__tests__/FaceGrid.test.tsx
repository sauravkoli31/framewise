import { render, screen, fireEvent } from "@testing-library/react";
import { FaceGrid } from "../FaceGrid";
import type { ClusterFace } from "../../lib/api/models";

const faces: ClusterFace[] = [
  { id: 1, crop_sha: "aa", det_score: 0.9 },
  { id: 2, crop_sha: "bb", det_score: 0.8 },
];

test("renders crop images and toggles selection", () => {
  const sel = new Set<number>();
  const onToggle = (id: number) => { if (sel.has(id)) sel.delete(id); else sel.add(id); };
  const { rerender } = render(<FaceGrid faces={faces} selected={sel} onToggle={onToggle} />);
  expect(screen.getAllByRole("img")).toHaveLength(2);
  expect(screen.getAllByRole("img")[0]).toHaveAttribute("src", "/api/artifacts/crops/aa");
  fireEvent.click(screen.getAllByRole("button")[0]);
  rerender(<FaceGrid faces={faces} selected={sel} onToggle={onToggle} />);
  expect(sel.has(1)).toBe(true);
});

test("marks selected faces with aria-pressed", () => {
  render(<FaceGrid faces={faces} selected={new Set([2])} onToggle={() => {}} />);
  const btns = screen.getAllByRole("button");
  expect(btns[1]).toHaveAttribute("aria-pressed", "true");
  expect(btns[0]).toHaveAttribute("aria-pressed", "false");
});
