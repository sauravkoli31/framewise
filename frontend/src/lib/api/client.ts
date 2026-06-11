import type {
  ActivitySnapshot,
  ClusterFace, FeedRow, MatchMode, Person, ReviewQueueResponse, SortMode,
  VideoCard, VideoDetail,
} from "./models";

async function parseJson(res: Response) {
  const ct = res.headers.get("content-type") ?? "";
  if (!res.ok && !ct.includes("application/json")) {
    throw new Error(`request failed: ${res.status}`);
  }
  return res.json();
}

export class ApiError extends Error {
  code: string;
  status: number;
  constructor(code: string, message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
  }
}

export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`);
  const body = await parseJson(res);
  if (!body.ok) throw new ApiError(body.error?.code ?? "error", body.error?.message ?? "request failed", res.status);
  return body.data as T;
}

export async function apiPost<T>(path: string, payload?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload ?? {}),
  });
  const body = await parseJson(res);
  if (!body.ok) throw new ApiError(body.error?.code ?? "error", body.error?.message ?? "request failed", res.status);
  return body.data as T;
}

export async function apiDelete<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`, { method: "DELETE", headers: { "content-type": "application/json" } });
  const body = await parseJson(res);
  if (!body.ok) throw new ApiError(body.error?.code ?? "error", body.error?.message ?? "request failed", res.status);
  return body.data as T;
}

export interface VideoPage { items: VideoCard[]; next_cursor: string | null; }

export const qk = {
  feed: ["discovery", "feed"] as const,
  people: ["people"] as const,
  video: (id: number) => ["video", id] as const,
  videos: (people: string, match: MatchMode) => ["videos", { people, match }] as const,
  videosByIds: (ids: number[]) => ["videos", "ids", ids] as const,
  jobsSummary: ["jobs", "summary"] as const,
};

export function fetchFeed() {
  return apiGet<{ rows: FeedRow[] }>("/discovery/feed");
}

export function fetchPeople() {
  return apiGet<{ items: Person[] }>("/people");
}

export function fetchVideo(id: number) {
  return apiGet<VideoDetail>(`/videos/${id}`);
}

export function fetchVideos(opts: {
  people?: number[];
  match?: MatchMode;
  ids?: number[];
  cursor?: string | null;
  q?: string;
  clusters?: number[];
  filetype?: string[];
  size_min?: number;
  size_max?: number;
  sort?: SortMode;
}) {
  const p = new URLSearchParams();
  if (opts.people?.length) { p.set("people", opts.people.join(",")); p.set("match", opts.match ?? "AND"); }
  if (opts.clusters?.length) {
    p.set("clusters", opts.clusters.join(","));
    if (!opts.people?.length) p.set("match", opts.match ?? "AND");
  }
  if (opts.ids?.length) p.set("ids", opts.ids.join(","));
  if (opts.q) p.set("q", opts.q);
  if (opts.filetype?.length) p.set("filetype", opts.filetype.join(","));
  if (opts.size_min != null) p.set("size_min", String(opts.size_min));
  if (opts.size_max != null) p.set("size_max", String(opts.size_max));
  if (opts.sort) p.set("sort", opts.sort);
  if (opts.cursor) p.set("cursor", opts.cursor);
  const q = p.toString();
  return apiGet<VideoPage>(`/videos${q ? `?${q}` : ""}`);
}

export function saveWatch(id: number, position_s: number, completed = false) {
  return apiPost<{ saved: boolean }>(`/videos/${id}/watch`, { position_s, completed });
}

export function fetchReviewQueue(cursor?: string | null) {
  const q = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return apiGet<ReviewQueueResponse>(`/clusters/review${q}`);
}

export function fetchClusterFaces(cid: number, cursor?: string | null) {
  const q = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return apiGet<{ faces: ClusterFace[]; next_cursor: string | null }>(`/clusters/${cid}/faces${q}`);
}

export function fetchClusterHero(cid: number) {
  return apiGet<{ face_id: number | null; hero_sha: string | null }>(`/clusters/${cid}/hero`);
}

export function renamePerson(id: number, name: string) {
  return apiPost<{ id: number; name: string }>(`/people/${id}/rename`, { name });
}

export const qkReview = {
  queue: ["clusters", "review"] as const,
  // Lightweight "first page + total" read for the nav badge / People banner /
  // Library people-strip. MUST be a distinct key from `queue` (which Review uses
  // as an infinite query) so the two result shapes never share a cache entry —
  // it's still prefix-matched by invalidations of `queue`.
  summary: ["clusters", "review", "summary"] as const,
  clusterFaces: (cid: number) => ["clusters", cid, "faces"] as const,
};

export interface SourceItem { id: number; label: string; root_path: string; type: string; status: string; }

export function fetchSources() {
  return apiGet<{ items: SourceItem[] }>("/sources");
}
export function addSource(sub_path: string, label: string) {
  return apiPost<SourceItem>("/sources", { sub_path, label });
}
export function rescanSource(id: number) {   // incremental: pick up new/deleted files
  return apiPost<{ queued: boolean }>(`/sources/${id}/rescan`);
}
export function rebuildSource(id: number) {  // destructive: purge + scan from scratch
  return apiPost<{ rebuilt: boolean }>(`/sources/${id}/rebuild`);
}
export function deleteSource(id: number) {
  return apiDelete<{ deleted: boolean }>(`/sources/${id}`);
}
export const qkSources = ["sources"] as const;

export interface NameResult { undo_token: string; person_id: number; cluster_version: number; }

export function nameCluster(cid: number, version: number,
                            opts: { person_id?: number; name?: string; face_ids?: number[] }) {
  const { face_ids, ...rest } = opts;
  const body: Record<string, unknown> = { version, ...rest };
  if (face_ids) body.face_ids = face_ids;
  return apiPost<NameResult>(`/clusters/${cid}/name`, body);
}
export function notAPerson(cid: number, version: number) {
  return apiPost<{ undo_token: string }>(`/clusters/${cid}/not-a-person`, { version });
}
export function ejectFaces(cid: number, version: number, face_ids: number[]) {
  return apiPost<{ undo_token: string; ejected: number }>(`/clusters/${cid}/eject`, { version, face_ids });
}
export function undoAction(undo_token: string) {
  return apiPost<{ undone: string }>(`/actions/undo`, { undo_token });
}

export function fetchActivity(afterId = 0) {
  return apiGet<ActivitySnapshot>(`/activity?after_id=${afterId}`);
}
export const qkActivity = ["activity"] as const;
