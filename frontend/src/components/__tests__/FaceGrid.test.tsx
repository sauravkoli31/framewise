import { fireEvent, render, screen } from "@testing-library/react";
import type { ClusterFace } from "../../lib/api/models";
import { FaceGrid } from "../FaceGrid";

const faces: ClusterFace[] = [
  { id: 1, crop_sha: "aa", det_score: 0.9 },
  { id: 2, crop_sha: "bb", det_score: 0.8 },
];

test("renders crop images and toggles selection", () => {
  const sel = new Set<number>([1, 2]);
  const onToggle = (id: number) => {
    if (sel.has(id)) sel.delete(id);
    else sel.add(id);
  };
  const { rerender } = render(
    <FaceGrid faces={faces} selected={sel} onToggle={onToggle} />,
  );
  expect(screen.getAllByRole("img")).toHaveLength(2);
  expect(screen.getAllByRole("img")[0]).toHaveAttribute(
    "src",
    "/api/artifacts/crops/aa",
  );
  fireEvent.click(screen.getAllByRole("button")[0]); // deselect face 1
  rerender(<FaceGrid faces={faces} selected={sel} onToggle={onToggle} />);
  expect(sel.has(1)).toBe(false);
});

test("marks selected faces with aria-pressed", () => {
  render(
    <FaceGrid faces={faces} selected={new Set([2])} onToggle={() => {}} />,
  );
  const btns = screen.getAllByRole("button");
  expect(btns[1]).toHaveAttribute("aria-pressed", "true");
  expect(btns[0]).toHaveAttribute("aria-pressed", "false");
});

test("deselected faces show an '↩ unsorted' hint", () => {
  render(
    <FaceGrid faces={faces} selected={new Set([1])} onToggle={() => {}} />,
  );
  // face 1 selected -> a check; face 2 deselected -> the unsorted hint.
  expect(screen.getByText(/unsorted/i)).toBeInTheDocument();
});

test("renders every face passed in (no 50-cap; rendered set == count)", () => {
  const many: ClusterFace[] = Array.from({ length: 73 }, (_, i) => ({
    id: i + 1,
    crop_sha: `c${i}`,
    det_score: 0.5,
  }));
  render(
    <FaceGrid
      faces={many}
      selected={new Set(many.map((f) => f.id))}
      onToggle={() => {}}
    />,
  );
  expect(screen.getAllByRole("button")).toHaveLength(73);
});
