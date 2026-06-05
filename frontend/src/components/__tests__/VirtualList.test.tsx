import { render } from "@testing-library/react";
import { VirtualList } from "../VirtualList";

test("renders without crashing for many items", () => {
  const items = Array.from({ length: 5000 }, (_, i) => i);
  const { container } = render(
    <div style={{ height: 300, overflow: "auto" }}>
      <VirtualList items={items} estimateSize={40}
        renderItem={(n) => <div>row-{n}</div>} />
    </div>,
  );
  // virtualization renders a small subset, not all 5000
  expect(container.querySelectorAll("[data-row]").length).toBeLessThan(100);
});
