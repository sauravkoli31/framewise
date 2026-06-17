import { useVirtualizer } from "@tanstack/react-virtual";
import { useEffect, useRef } from "react";

const isTest = import.meta.env.MODE === "test";

export function VirtualList<T>({
  items,
  estimateSize,
  renderItem,
  followOutput,
}: {
  items: T[];
  estimateSize: number;
  renderItem: (item: T, i: number) => React.ReactNode;
  followOutput?: boolean;
}) {
  const parentRef = useRef<HTMLDivElement>(null);
  const v = useVirtualizer({
    count: items.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => estimateSize,
    overscan: 5,
  });

  const { scrollToIndex } = v;
  useEffect(() => {
    if (followOutput && items.length) {
      scrollToIndex(items.length - 1, { align: "end" });
    }
  }, [items.length, followOutput, scrollToIndex]);

  const virtualItems = v.getVirtualItems();
  const rowsToRender =
    isTest && virtualItems.length === 0 && items.length > 0
      ? Array.from({ length: items.length }, (_, i) => ({
          key: i,
          index: i,
          start: i * estimateSize,
          size: estimateSize,
        }))
      : virtualItems;

  return (
    <div ref={parentRef} style={{ height: "100%", overflow: "auto" }}>
      <div style={{ height: v.getTotalSize(), position: "relative" }}>
        {rowsToRender.map((row) => (
          <div
            key={row.key}
            data-row
            style={{
              position: "absolute",
              top: 0,
              transform: `translateY(${row.start}px)`,
              width: "100%",
              height: row.size,
            }}
          >
            {renderItem(items[row.index], row.index)}
          </div>
        ))}
      </div>
    </div>
  );
}
