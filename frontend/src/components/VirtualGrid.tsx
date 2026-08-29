import { useVirtualizer, useWindowVirtualizer } from "@tanstack/react-virtual";
import type { Key, ReactNode } from "react";
import { useEffect, useRef, useState } from "react";

type VirtualGridProps<T> = {
  items: T[];
  columns: number;
  minColWidth?: number;
  /** Fixed row height (existing behavior) — ignored when `aspect` is set. */
  rowHeight?: number;
  /** Cell aspect (w/h). When set, rowHeight = measuredCellWidth / aspect. */
  aspect?: number;
  gap?: number;
  /** Scroll with the page (useWindowVirtualizer) instead of an inner scrollbox. */
  window?: boolean;
  /** Called once when the virtualized range reaches the final rows. */
  onEndReached?: () => void;
  renderItem: (item: T, index: number) => ReactNode;
};

/** Track derived column count, measured container width, and page offsetTop
 *  (for window-scroll scrollMargin) via ResizeObserver — all outside render. */
function useGridLayout(
  parentRef: React.RefObject<HTMLDivElement | null>,
  columns: number,
  minColWidth: number | undefined,
  gap: number,
) {
  const [cols, setCols] = useState(columns);
  const [width, setWidth] = useState(0);
  const [offsetTop, setOffsetTop] = useState(0);
  useEffect(() => {
    const el = parentRef.current;
    if (!el) return;
    setOffsetTop(el.offsetTop);
    if (!minColWidth || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      setOffsetTop(el.offsetTop);
      const w = el.clientWidth;
      if (w > 0) {
        setWidth(w);
        setCols(Math.max(1, Math.floor((w + gap) / (minColWidth + gap))));
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [parentRef, minColWidth, gap]);
  return { cols, width, offsetTop };
}

/** Effective per-row pixel height: aspect-derived from the measured cell width,
 *  or the fixed `rowHeight` prop. */
function rowPx(
  width: number,
  cols: number,
  gap: number,
  aspect: number | undefined,
  rowHeight: number | undefined,
): number {
  if (aspect && width > 0) {
    const cellW = (width - (cols - 1) * gap) / cols;
    return Math.floor(cellW / aspect);
  }
  return rowHeight ?? 0;
}

type RowSlice = { key: Key; index: number; start: number };

/** Notify for each loaded item count once its real virtual range reaches the end. */
function useEndReached(
  itemCount: number,
  rowCount: number,
  lastVisibleRow: number,
  callback?: () => void,
) {
  const notifiedFor = useRef(-1);
  useEffect(() => {
    if (!callback || itemCount === 0 || lastVisibleRow < rowCount - 2) return;
    if (notifiedFor.current === itemCount) return;
    notifiedFor.current = itemCount;
    callback();
  }, [callback, itemCount, lastVisibleRow, rowCount]);
}

/** Shared row rendering — `start` is already scrollMargin-relative. */
function GridRows<T>({
  rows,
  items,
  cols,
  gap,
  renderItem,
}: {
  rows: RowSlice[];
  items: T[];
  cols: number;
  gap: number;
  renderItem: (item: T, index: number) => ReactNode;
}) {
  return (
    <>
      {rows.map((row) => {
        const start = row.index * cols;
        const cells = items.slice(start, start + cols);
        return (
          <div
            key={row.key}
            data-grid-row
            style={{
              position: "absolute",
              top: 0,
              left: 0,
              width: "100%",
              transform: `translateY(${row.start}px)`,
              display: "grid",
              gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`,
              gap,
            }}
          >
            {cells.map((item, i) => {
              // biome-ignore lint/suspicious/noArrayIndexKey: virtualized cells are keyed by absolute list position
              return <div key={start + i}>{renderItem(item, start + i)}</div>;
            })}
          </div>
        );
      })}
    </>
  );
}

const isTest = import.meta.env.MODE === "test";

function ContainerGrid<T>(p: VirtualGridProps<T>) {
  const {
    items,
    columns,
    minColWidth,
    rowHeight,
    aspect,
    gap = 12,
    onEndReached,
    renderItem,
  } = p;
  const parentRef = useRef<HTMLDivElement>(null);
  const { cols, width } = useGridLayout(parentRef, columns, minColWidth, gap);
  const effectiveRowHeight = rowPx(width, cols, gap, aspect, rowHeight);

  const rowCount = Math.ceil(items.length / cols);
  const v = useVirtualizer({
    count: rowCount,
    getScrollElement: () => parentRef.current,
    estimateSize: () => effectiveRowHeight + gap,
    overscan: 4,
  });
  useEffect(() => {
    v.measure();
  }, [v, effectiveRowHeight]);

  const virtualItems = v.getVirtualItems();
  const lastVisibleRow = virtualItems.at(-1)?.index ?? -1;
  useEndReached(items.length, rowCount, lastVisibleRow, onEndReached);
  const rowsToRender: RowSlice[] =
    isTest && virtualItems.length === 0 && rowCount > 0
      ? Array.from({ length: rowCount }, (_, i) => ({
          key: i,
          index: i,
          start: i * (effectiveRowHeight + gap),
        }))
      : virtualItems;

  return (
    <div
      ref={parentRef}
      data-testid="virtual-grid"
      style={{ height: "100%", overflow: "auto" }}
    >
      <div
        style={{
          height: v.getTotalSize() || rowCount * (effectiveRowHeight + gap),
          position: "relative",
        }}
      >
        <GridRows
          rows={rowsToRender}
          items={items}
          cols={cols}
          gap={gap}
          renderItem={renderItem}
        />
      </div>
    </div>
  );
}

function WindowGrid<T>(p: VirtualGridProps<T>) {
  const {
    items,
    columns,
    minColWidth,
    rowHeight,
    aspect,
    gap = 12,
    onEndReached,
    renderItem,
  } = p;
  const parentRef = useRef<HTMLDivElement>(null);
  const { cols, width, offsetTop } = useGridLayout(
    parentRef,
    columns,
    minColWidth,
    gap,
  );
  const effectiveRowHeight = rowPx(width, cols, gap, aspect, rowHeight);

  const rowCount = Math.ceil(items.length / cols);
  const v = useWindowVirtualizer({
    count: rowCount,
    estimateSize: () => effectiveRowHeight + gap,
    overscan: 4,
    scrollMargin: offsetTop,
  });
  useEffect(() => {
    v.measure();
  }, [v, effectiveRowHeight]);

  const scrollMargin = v.options.scrollMargin;
  const virtualItems = v.getVirtualItems();
  const lastVisibleRow = virtualItems.at(-1)?.index ?? -1;
  useEndReached(items.length, rowCount, lastVisibleRow, onEndReached);
  const rowsToRender: RowSlice[] =
    isTest && virtualItems.length === 0 && rowCount > 0
      ? Array.from({ length: rowCount }, (_, i) => ({
          key: i,
          index: i,
          start: i * (effectiveRowHeight + gap),
        }))
      : virtualItems.map((row) => ({
          key: row.key,
          index: row.index,
          start: row.start - scrollMargin,
        }));

  return (
    <div ref={parentRef} data-testid="virtual-grid">
      <div
        style={{
          height: v.getTotalSize() || rowCount * (effectiveRowHeight + gap),
          position: "relative",
        }}
      >
        <GridRows
          rows={rowsToRender}
          items={items}
          cols={cols}
          gap={gap}
          renderItem={renderItem}
        />
      </div>
    </div>
  );
}

export function VirtualGrid<T>(props: VirtualGridProps<T>) {
  return props.window ? (
    <WindowGrid {...props} />
  ) : (
    <ContainerGrid {...props} />
  );
}
