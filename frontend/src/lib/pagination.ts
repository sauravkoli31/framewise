function range(start: number, end: number): number[] {
  return Array.from({ length: end - start + 1 }, (_, i) => start + i);
}

/**
 * Build the page-button sequence for a numbered pager: the first and last page
 * are always shown, with a window of `siblings` pages around the current page
 * and an "ellipsis" marker wherever a gap is collapsed.
 */
export function pageRange(
  current: number,
  total: number,
  siblings = 1,
): (number | "ellipsis")[] {
  // first + last + current + 2·siblings + the two ellipses they'd replace.
  const totalNumbers = siblings * 2 + 5;
  if (total <= totalNumbers) return range(1, total);

  const left = Math.max(current - siblings, 1);
  const right = Math.min(current + siblings, total);
  const showLeftEllipsis = left > 2;
  const showRightEllipsis = right < total - 1;
  const edgeCount = 3 + siblings * 2;

  if (!showLeftEllipsis && showRightEllipsis) {
    return [...range(1, edgeCount), "ellipsis", total];
  }
  if (showLeftEllipsis && !showRightEllipsis) {
    return [1, "ellipsis", ...range(total - edgeCount + 1, total)];
  }
  return [1, "ellipsis", ...range(left, right), "ellipsis", total];
}

/** Total numbered pages for `total` items at `size` per page (minimum 1). */
export function pageCount(total: number, size: number): number {
  return Math.max(1, Math.ceil(total / size));
}

/** The `page`-th window (1-based) of `items` at `size` per page. */
export function pageSlice<T>(items: T[], page: number, size: number): T[] {
  const start = (page - 1) * size;
  return items.slice(start, start + size);
}
