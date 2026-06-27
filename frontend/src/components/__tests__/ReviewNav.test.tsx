import { fireEvent, render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { ReviewNav, type SkippedItem } from "../ReviewNav";

const noop = () => {};

function renderNav(skipped: SkippedItem[]) {
  return render(
    <ReviewNav
      position={1}
      total={5}
      canPrev={false}
      canNext={true}
      onPrev={noop}
      onNext={noop}
      skipped={skipped}
      onJump={noop}
    />,
  );
}

test("skipped menu labels each group by its video count, not faces", () => {
  renderNav([{ cluster_id: 7, position: 3, videos: 2 }]);
  fireEvent.click(screen.getByRole("button", { name: /skipped/i }));
  const item = screen.getByRole("menuitem");
  expect(item).toHaveTextContent("Group 3 · 2 videos");
  expect(item).not.toHaveTextContent("face");
});

test("singular video count reads '1 video'", () => {
  renderNav([{ cluster_id: 8, position: 1, videos: 1 }]);
  fireEvent.click(screen.getByRole("button", { name: /skipped/i }));
  expect(screen.getByRole("menuitem")).toHaveTextContent("Group 1 · 1 video");
});
