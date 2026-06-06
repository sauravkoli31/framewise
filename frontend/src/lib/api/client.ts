import type {
  ClusterFace, ClusterReviewItem, FeedRow, MatchMode, Person, VideoCard, VideoDetail,
} from "./models";

async function parseJson(res: Response) {
  const ct = res.headers.get("content-type") ?? "";
  if (!res.ok && !ct.includes("application/json")) {
    throw new Error(`request failed: ${res.status}`);
  }
  return res.json();
}

export async function apiGet<T>(path: string): Promise<T> {
  const res = await fetch(`/api${path}`);
  const body = await parseJson(res);
  if (!body.ok) throw new Error(body.error?.message ?? "request failed");
  return body.data as T;
}

export async function apiPost<T>(path: string, payload?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload ?? {}),
  });
  const body = await parseJson(res);
  if (!body.ok) throw new Error(body.error?.message ?? "request failed");
  return body.data as T;
}

export const queryKeys = {
  jobsSummary: ["jobs", "summary"] as const,
};

export interface VideoPage { items: VideoCard[]; next_cursor: string | null; }

export const qk = {
  feed: ["discovery", "feed"] as const,
  people: ["people"] as const,
  video: (id: number) => ["video", id] as const,
  videos: (people: string, match: MatchMode) => ["videos", { people, match }] as const,
  videosByIds: (ids: number[]) => ["videos", "ids", ids] as const,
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

export function fetchVideos(opts: { people?: number[]; match?: MatchMode; ids?: number[]; cursor?: string | null }) {
  const p = new URLSearchParams();
  if (opts.people?.length) { p.set("people", opts.people.join(",")); p.set("match", opts.match ?? "AND"); }
  if (opts.ids?.length) p.set("ids", opts.ids.join(","));
  if (opts.cursor) p.set("cursor", opts.cursor);
  const q = p.toString();
  return apiGet<VideoPage>(`/videos${q ? `?${q}` : ""}`);
}

export function saveWatch(id: number, position_s: number, completed = false) {
  return apiPost<{ saved: boolean }>(`/videos/${id}/watch`, { position_s, completed });
}

export function fetchReviewQueue(cursor?: string | null) {
  const q = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return apiGet<{ items: ClusterReviewItem[]; next_cursor: string | null }>(`/clusters/review${q}`);
}

export function fetchClusterFaces(cid: number, cursor?: string | null) {
  const q = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return apiGet<{ faces: ClusterFace[]; next_cursor: string | null }>(`/clusters/${cid}/faces${q}`);
}

export function renamePerson(id: number, name: string) {
  return apiPost<{ id: number; name: string }>(`/people/${id}/rename`, { name });
}

export const qkReview = {
  queue: ["clusters", "review"] as const,
  clusterFaces: (cid: number) => ["clusters", cid, "faces"] as const,
};

export interface SourceItem { id: number; label: string; root_path: string; type: string; status: string; }

export function fetchSources() {
  return apiGet<{ items: SourceItem[] }>("/sources");
}
export function addSource(sub_path: string, label: string) {
  return apiPost<SourceItem>("/sources", { sub_path, label });
}
export function scanSource(id: number) {
  return apiPost<{ queued: boolean }>(`/sources/${id}/scan`);
}
export const qkSources = ["sources"] as const;
