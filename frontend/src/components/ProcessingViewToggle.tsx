import { LayoutGrid, List } from "lucide-react";
import { cn } from "@/lib/utils";
import type { ProcessingView } from "../hooks/useProcessingView";

const OPTIONS = [
  { value: "list", Icon: List, label: "List" },
  { value: "grid", Icon: LayoutGrid, label: "Grid" },
] as const;

/** Segmented List/Grid control. Presentational — state is owned by the caller. */
export function ProcessingViewToggle({
  value,
  onChange,
}: {
  value: ProcessingView;
  onChange: (v: ProcessingView) => void;
}) {
  return (
    // biome-ignore lint/a11y/useSemanticElements: labeled segmented button group; role=group is correct ARIA here, not a form fieldset
    <div
      role="group"
      aria-label="View"
      data-testid="processing-view-toggle"
      className="inline-flex gap-0.5 rounded-[10px] border border-border bg-muted p-0.5"
    >
      {OPTIONS.map(({ value: v, Icon, label }) => (
        <button
          key={v}
          type="button"
          data-testid={`view-${v}`}
          aria-pressed={value === v}
          onClick={() => onChange(v)}
          className={cn(
            "inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-[13px] font-semibold transition-colors",
            value === v
              ? "bg-primary text-primary-foreground"
              : "text-muted-foreground hover:text-foreground",
          )}
        >
          <Icon className="size-[15px]" />
          {label}
        </button>
      ))}
    </div>
  );
}
