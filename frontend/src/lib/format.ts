export function artifactUrl(
  kind: "thumbnails" | "crops" | "hero_crops" | "reference",
  sha: string | null,
): string | null {
  return sha ? `/api/artifacts/${kind}/${sha}` : null;
}

export function streamUrl(videoId: number): string {
  return `/api/videos/${videoId}/stream`;
}

/** bytes -> "1.4 GB" (base-1024); null/NaN -> "" */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes == null || Number.isNaN(bytes) || bytes < 0) return "";
  if (bytes === 0) return "0 B";
  const units = ["B", "KB", "MB", "GB", "TB", "PB"];
  const i = Math.min(
    Math.floor(Math.log(bytes) / Math.log(1024)),
    units.length - 1,
  );
  const v = bytes / 1024 ** i;
  return `${Number(v.toFixed(i === 0 ? 0 : 1))} ${units[i]}`;
}

/**
 * Human-friendly container/format label. Prefers the file extension (clean,
 * e.g. "MP4"/"MKV") over ffprobe's raw comma-listed `format_name`
 * (e.g. "mov,mp4,m4a,3gp,3g2,mj2"); falls back to the container's first token.
 * Returns null when neither is known.
 */
export function formatContainer(
  filename: string | null | undefined,
  container: string | null | undefined,
): string | null {
  const ext = filename?.includes(".")
    ? filename.split(".").pop() || null
    : null;
  return (ext || container?.split(",")[0] || null)?.toUpperCase() ?? null;
}

/** seconds -> "m:ss" or "h:mm:ss"; null/NaN -> "" */
export function formatDuration(s: number | null | undefined): string {
  if (s == null || Number.isNaN(s) || s < 0) return "";
  const total = Math.floor(s);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const sec = total % 60;
  const mm = h > 0 ? String(m).padStart(2, "0") : String(m);
  return (h > 0 ? `${h}:` : "") + `${mm}:${String(sec).padStart(2, "0")}`;
}
