import { useRef } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";

export function VirtualList<T>({ items, estimateSize, renderItem }: {
  items: T[]; estimateSize: number; renderItem: (item: T, i: number) => React.ReactNode;
}) {
  const parentRef = useRef<HTMLDivElement>(null);
  const v = useVirtualizer({
    count: items.length, getScrollElement: () => parentRef.current,
    estimateSize: () => estimateSize, overscan: 5,
  });
  return (
    <div ref={parentRef} style={{ height: "100%", overflow: "auto" }}>
      <div style={{ height: v.getTotalSize(), position: "relative" }}>
        {v.getVirtualItems().map((row) => (
          <div key={row.key} data-row
            style={{ position: "absolute", top: 0, transform: `translateY(${row.start}px)`,
                     width: "100%", height: row.size }}>
            {renderItem(items[row.index], row.index)}
          </div>
        ))}
      </div>
    </div>
  );
}
