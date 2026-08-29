import { ChevronUp, RotateCcw } from "lucide-react";
import { useState } from "react";
import { useRecentActions } from "../state/RecentActionsContext";

const stateLabel = {
  undoable: "Ready to undo",
  undoing: "Undoing…",
  undone: "Undone",
  unavailable: "Undo unavailable",
} as const;

export function RecentActionsTray() {
  const { actions, undoActionById } = useRecentActions();
  const [expanded, setExpanded] = useState(false);
  if (actions.length === 0) return null;

  const visible = expanded ? actions : actions.slice(0, 1);
  return (
    <aside
      aria-label="Recent identity actions"
      className="fixed inset-x-0 bottom-4 z-30 mx-auto w-[min(94vw,42rem)] rounded-2xl border border-border bg-card/95 p-3 shadow-2xl backdrop-blur"
    >
      <div className="mb-2 flex items-center justify-between px-1">
        <p className="text-sm font-semibold">Recent actions</p>
        {actions.length > 1 && (
          <button
            type="button"
            className="inline-flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground"
            aria-expanded={expanded}
            onClick={() => setExpanded((value) => !value)}
          >
            {expanded ? "Show latest" : `Show all ${actions.length}`}
            <ChevronUp
              aria-hidden="true"
              className={`size-3.5 transition-transform motion-reduce:transition-none ${expanded ? "" : "rotate-180"}`}
            />
          </button>
        )}
      </div>
      <div className="max-h-56 space-y-1 overflow-auto" aria-live="polite">
        {visible.map((action) => (
          <div
            key={action.id}
            className="flex items-center gap-3 rounded-xl bg-muted/55 px-3 py-2"
          >
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-medium">{action.message}</p>
              <p className="truncate text-xs text-muted-foreground">
                {action.detail} · {stateLabel[action.state]}
              </p>
              {action.error && (
                <p className="text-xs text-destructive">{action.error}</p>
              )}
            </div>
            {action.state === "undoable" && (
              <button
                type="button"
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-sm font-semibold text-primary hover:bg-primary/10"
                onClick={() => void undoActionById(action.id)}
              >
                <RotateCcw aria-hidden="true" className="size-3.5" /> Undo
              </button>
            )}
          </div>
        ))}
      </div>
    </aside>
  );
}
