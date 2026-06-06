import { useVirtualizer } from "@tanstack/react-virtual";
import { useRef } from "react";
import type { ReactNode } from "react";

export function VirtualGrid<T>({ items, columns, rowHeight, gap = 12, renderItem }: {
  items: T[]; columns: number; rowHeight: number; gap?: number;
  renderItem: (item: T, index: number) => ReactNode;
}) {
  const parentRef = useRef<HTMLDivElement>(null);
  const rowCount = Math.ceil(items.length / columns);
  const v = useVirtualizer({
    count: rowCount,
    getScrollElement: () => parentRef.current,
    estimateSize: () => rowHeight + gap,
    overscan: 4,
  });
  const virtualItems = v.getVirtualItems();
  // Fall back to rendering all rows when the virtualizer has no scroll height
  // (e.g. jsdom zero-height container in tests).
  const rowsToRender = virtualItems.length === 0 && rowCount > 0
    ? Array.from({ length: rowCount }, (_, i) => ({ key: i, index: i, start: i * (rowHeight + gap) }))
    : virtualItems;

  return (
    <div ref={parentRef} data-testid="virtual-grid" style={{ height: "100%", overflow: "auto" }}>
      <div style={{ height: v.getTotalSize() || rowCount * (rowHeight + gap), position: "relative" }}>
        {rowsToRender.map((row) => {
          const rowStart = row.index * columns;
          const cells = items.slice(rowStart, rowStart + columns);
          return (
            <div key={row.key} data-grid-row
              style={{ position: "absolute", top: 0, left: 0, width: "100%",
                       transform: `translateY(${row.start}px)`,
                       display: "grid", gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))`,
                       gap }}>
              {cells.map((item, cellOffset) => {
                const itemIndex = rowStart + cellOffset;
                return <div key={itemIndex}>{renderItem(item, itemIndex)}</div>;
              })}
            </div>
          );
        })}
      </div>
    </div>
  );
}
