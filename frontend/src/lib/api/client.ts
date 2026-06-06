import type {
  FeedRow, MatchMode, Person, VideoCard, VideoDetail,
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
