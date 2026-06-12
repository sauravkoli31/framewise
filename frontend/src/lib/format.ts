export function artifactUrl(kind: "thumbnails" | "crops" | "hero_crops", sha: string | null): string | null {
  return sha ? `/api/artifacts/${kind}/${sha}` : null;
}

export function streamUrl(videoId: number): string {
  return `/api/videos/${videoId}/stream`;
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
