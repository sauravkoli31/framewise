import { ChevronLeft, ChevronRight, MoreHorizontal } from "lucide-react";
import { cn } from "@/lib/utils";
import { pageRange } from "@/lib/pagination";
import { Button } from "./ui/button";

/**
 * Numbered pagination control (Previous · 1 2 3 … N · Next), right-aligned by
 * default. Purely presentational — page state is owned by the caller via
 * `page`/`onPageChange`. Renders nothing when there is only one page.
 */
export function Pagination({
  page,
  pages,
  onPageChange,
  className,
  label = "pagination",
}: {
  page: number;
  pages: number;
  onPageChange: (page: number) => void;
  className?: string;
  /** Accessible name for the nav — set distinct labels when a page has more
   *  than one pager (e.g. "faces pagination" / "videos pagination"). */
  label?: string;
}) {
  if (pages <= 1) return null;
  const items = pageRange(page, pages);

  return (
    <nav
      aria-label={label}
      className={cn("flex items-center justify-end gap-1", className)}
    >
      <Button
        variant="ghost"
        size="sm"
        onClick={() => onPageChange(page - 1)}
        disabled={page <= 1}
        aria-label="Go to previous page"
      >
        <ChevronLeft />
        <span className="hidden sm:inline">Previous</span>
      </Button>

      {items.map((it, i) =>
        it === "ellipsis" ? (
          // At most two ellipses (one per side); key by the page they follow.
          <span
            key={`ellipsis-after-${items[i - 1] ?? "start"}`}
            aria-hidden
            className="flex size-9 items-center justify-center text-muted-foreground"
          >
            <MoreHorizontal className="size-4" />
          </span>
        ) : (
          <Button
            key={it}
            variant={it === page ? "outline" : "ghost"}
            size="icon"
            aria-current={it === page ? "page" : undefined}
            onClick={() => onPageChange(it)}
          >
            {it}
          </Button>
        ),
      )}

      <Button
        variant="ghost"
        size="sm"
        onClick={() => onPageChange(page + 1)}
        disabled={page >= pages}
        aria-label="Go to next page"
      >
        <span className="hidden sm:inline">Next</span>
        <ChevronRight />
      </Button>
    </nav>
  );
}
