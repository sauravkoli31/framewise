import { Badge } from "@/components/ui/badge";

const LABELS: Record<string, string> = {
  probing: "Processing", detecting_faces: "Detecting faces",
  ready: "Ready", preview_only: "Preview only",
};

const VARIANTS: Record<string, "default" | "secondary" | "outline"> = {
  ready: "default",
  detecting_faces: "secondary",
  probing: "secondary",
  preview_only: "outline",
};

export function StatusChip({ status }: { status: keyof typeof LABELS | string }) {
  const label = LABELS[status] ?? status;
  const variant = VARIANTS[status] ?? "outline";
  return (
    <Badge data-testid="status-chip" variant={variant}>
      {label}
    </Badge>
  );
}
