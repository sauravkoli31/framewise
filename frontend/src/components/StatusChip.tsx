import { Badge } from "@/components/ui/badge";

const LABELS: Record<string, string> = {
  probing: "Processing", detecting_faces: "Detecting faces",
  ready: "Ready", preview_only: "Preview only",
};

/**
 * Token mapping — works in both light and dark themes.
 *
 * neutral/queued  → muted surface + muted foreground
 * running/active  → accent tint + primary text (cyan in both themes)
 * done/ready      → muted foreground only (near-mono, subtle)
 * failed/error    → destructive tint + destructive text
 */
const CHIP_CLASS: Record<string, string> = {
  ready:           "bg-muted text-muted-foreground",
  preview_only:    "bg-muted text-muted-foreground",
  queued:          "bg-muted text-muted-foreground",
  probing:         "bg-primary/15 text-primary border-primary/30",
  detecting_faces: "bg-primary/15 text-primary border-primary/30",
  running:         "bg-primary/15 text-primary border-primary/30",
  active:          "bg-primary/15 text-primary border-primary/30",
  failed:          "bg-destructive/15 text-destructive border-destructive/30",
  error:           "bg-destructive/15 text-destructive border-destructive/30",
};

export function StatusChip({ status }: { status: keyof typeof LABELS | string }) {
  const label = LABELS[status] ?? status;
  const chipClass = CHIP_CLASS[status] ?? "bg-muted text-muted-foreground";
  return (
    <Badge
      data-testid="status-chip"
      variant="outline"
      className={chipClass}
    >
      {label}
    </Badge>
  );
}
