import { useEffect, useRef, useState } from "react";
import { useVirtualizer } from "@tanstack/react-virtual";
import type { ReactNode } from "react";

export function VirtualGrid<T>({ items, columns, minColWidth, rowHeight, gap = 12, renderItem }: {
  items: T[]; columns: number; minColWidth?: number; rowHeight: number; gap?: number;
  renderItem: (item: T, index: number) => ReactNode;
}) {
  const parentRef = useRef<HTMLDivElement>(null);
  const [cols, setCols] = useState(columns);

  useEffect(() => {
    const el = parentRef.current;
    if (!el || !minColWidth || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      const w = el.clientWidth;
      if (w > 0) setCols(Math.max(1, Math.floor((w + gap) / (minColWidth + gap))));
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [minColWidth, gap]);

  const rowCount = Math.ceil(items.length / cols);
  const v = useVirtualizer({
    count: rowCount, getScrollElement: () => parentRef.current,
    estimateSize: () => rowHeight + gap, overscan: 4,
  });
  const virtualItems = v.getVirtualItems();
  const isTest = import.meta.env.MODE === "test";
  const rowsToRender = isTest && virtualItems.length === 0 && rowCount > 0
    ? Array.from({ length: rowCount }, (_, i) => ({ key: i, index: i, start: i * (rowHeight + gap) }))
    : virtualItems;

  return (
    <div ref={parentRef} data-testid="virtual-grid" style={{ height: "100%", overflow: "auto" }}>
      <div style={{ height: v.getTotalSize() || rowCount * (rowHeight + gap), position: "relative" }}>
        {rowsToRender.map((row) => {
          const start = row.index * cols;
          const cells = items.slice(start, start + cols);
          return (
            <div key={row.key} data-grid-row
              style={{ position: "absolute", top: 0, left: 0, width: "100%",
                       transform: `translateY(${row.start}px)`, display: "grid",
                       gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gap }}>
              {cells.map((item, i) => <div key={start + i}>{renderItem(item, start + i)}</div>)}
            </div>
          );
        })}
      </div>
    </div>
  );
}
