const LABELS: Record<string, string> = {
  probing: "Processing", detecting_faces: "Detecting faces",
  ready: "Ready", preview_only: "Preview only",
};
export function StatusChip({ status }: { status: keyof typeof LABELS | string }) {
  return <span data-testid="status-chip">{LABELS[status] ?? status}</span>;
}
