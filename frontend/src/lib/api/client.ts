import type {
  ActivitySnapshot,
  ClusterFace,
  ClusteringQuality,
  ContinueItem,
  FaceDebugPage,
  FeedRow,
  HardwareStatus,
  IdentityAttention,
  LibraryStats,
  MatchMode,
  MlConfig,
  MlConfigTestResult,
  Person,
  ProgressSnapshot,
  RebuildProgress,
  ReferenceDetail,
  ReviewQueueResponse,
  SearchStatus,
  SortMode,
  StorageSnapshotState,
  VideoCard,
  VideoDetail,
  VideoGroup,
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

/** Shared fetch + envelope-unwrap path for every verb below: prefixes `/api`,
 *  parses the JSON envelope, and throws ApiError on `{ ok: false }`. Each verb
 *  only supplies its method/headers/body via `init`. */
async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, init);
  const body = await parseJson(res);
  if (!body.ok)
    throw new ApiError(
      body.error?.code ?? "error",
      body.error?.message ?? "request failed",
      res.status,
    );
  return body.data as T;
}

export function apiGet<T>(path: string): Promise<T> {
  return request<T>(path);
}

export function apiPost<T>(path: string, payload?: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload ?? {}),
  });
}

export function apiPut<T>(path: string, payload?: unknown): Promise<T> {
  return request<T>(path, {
    method: "PUT",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload ?? {}),
  });
}

export function apiDelete<T>(path: string): Promise<T> {
  return request<T>(path, {
    method: "DELETE",
    headers: { "content-type": "application/json" },
  });
}

/** Multipart upload — no explicit content-type so the browser sets the
 *  multipart/form-data boundary. Same envelope-unwrap + ApiError path as
 *  apiPost. */
export function apiUpload<T>(path: string, form: FormData): Promise<T> {
  return request<T>(path, {
    method: "POST",
    body: form,
  });
}

export interface VideoPage {
  items: VideoCard[];
  next_cursor: string | null;
  /** Total matching videos across all pages (numbered pager). Older/mock
   *  responses may omit these — callers default `pages` to 1. */
  total?: number;
  page?: number;
  pages?: number;
}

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
  include_people?: boolean;
  page?: number;
}) {
  const p = new URLSearchParams();
  if (opts.people?.length) {
    p.set("people", opts.people.join(","));
    p.set("match", opts.match ?? "AND");
  }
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
  if (opts.page != null && opts.page >= 1) p.set("page", String(opts.page));
  if (opts.include_people) p.set("include_people", "true");
  const q = p.toString();
  return apiGet<VideoPage>(`/videos${q ? `?${q}` : ""}`);
}

export function saveWatch(id: number, position_s: number, completed = false) {
  return apiPost<{ saved: boolean }>(`/videos/${id}/watch`, {
    position_s,
    completed,
  });
}

export type ReviewSort = "largest" | "match";

export type ReviewQueueParams = {
  cursor?: string | null;
  suggestedPerson?: number;
  sort?: ReviewSort;
};

export function fetchReviewQueue(params: ReviewQueueParams = {}) {
  const p = new URLSearchParams();
  if (params.cursor) p.set("cursor", params.cursor);
  if (params.suggestedPerson != null)
    p.set("suggested_person", String(params.suggestedPerson));
  if (params.sort) p.set("sort", params.sort);
  return apiGet<ReviewQueueResponse>(
    `/clusters/review${p.size ? `?${p}` : ""}`,
  );
}

/** Lightweight first-page data for global badges/strips. Suggestions are
 * intentionally omitted because this query is refreshed after each video. */
export function fetchReviewSummary() {
  return apiGet<ReviewQueueResponse>(
    "/clusters/review?include_suggestions=false",
  );
}

export function fetchIdentityAttention() {
  return apiGet<IdentityAttention>("/identity/attention");
}

export function fetchClusterFaces(cid: number, cursor?: string | null) {
  const q = cursor ? `?cursor=${encodeURIComponent(cursor)}` : "";
  return apiGet<{ faces: ClusterFace[]; next_cursor: string | null }>(
    `/clusters/${cid}/faces${q}`,
  );
}

export function fetchFaceDebug(params: {
  minConfidence: number;
  maxConfidence: number;
  minExclusive?: boolean;
  maxExclusive?: boolean;
  cursor?: string | null;
}) {
  const query = new URLSearchParams({
    min_confidence: String(params.minConfidence),
    max_confidence: String(params.maxConfidence),
  });
  if (params.minExclusive) query.set("min_exclusive", "true");
  if (params.maxExclusive) query.set("max_exclusive", "true");
  if (params.cursor) query.set("cursor", params.cursor);
  return apiGet<FaceDebugPage>(`/faces/debug?${query}`);
}

export function fetchClusterHero(cid: number) {
  return apiGet<{ face_id: number | null; hero_sha: string | null }>(
    `/clusters/${cid}/hero`,
  );
}

/** Distinct videos this cluster's faces appear in, most-seen-in first. */
export function fetchClusterVideos(cid: number) {
  return apiGet<{ videos: VideoCard[] }>(`/clusters/${cid}/videos`);
}

export function renamePerson(id: number, name: string) {
  return apiPost<{ id: number; name: string }>(`/people/${id}/rename`, {
    name,
  });
}

export interface SourceItem {
  id: number;
  label: string;
  root_path: string;
  type: string;
  status: string;
}

export function fetchSources() {
  return apiGet<{ items: SourceItem[] }>("/sources");
}
export function addSource(sub_path: string, label: string) {
  return apiPost<SourceItem>("/sources", { sub_path, label });
}
export function rescanSource(id: number) {
  // incremental: pick up new/deleted files
  return apiPost<{ queued: boolean }>(`/sources/${id}/rescan`);
}
export function rebuildSource(id: number, confirm: string) {
  // destructive: purge + re-scan; backend requires confirm=="REBUILD"
  return apiPost<{ job_id: number; status: string; already?: boolean }>(
    `/sources/${id}/rebuild`,
    { mode: "rescan", confirm },
  );
}
export function fetchRebuildProgress(id: number) {
  return apiGet<RebuildProgress>(`/sources/${id}/rebuild`);
}
export function deleteSource(id: number) {
  return apiDelete<{ deleted: boolean }>(`/sources/${id}`);
}

export function retryFailedJobs() {
  // requeue every terminally-failed job so the worker reprocesses them
  return apiPost<{ requeued: number }>("/jobs/retry-failed");
}

export interface NameResult {
  undo_token: string;
  person_id: number;
  cluster_version: number;
}

export function nameCluster(
  cid: number,
  version: number,
  opts: { person_id?: number; name?: string; face_ids?: number[] },
) {
  const { face_ids, ...rest } = opts;
  const body: Record<string, unknown> = { version, ...rest };
  if (face_ids) body.face_ids = face_ids;
  return apiPost<NameResult>(`/clusters/${cid}/name`, body);
}
export function notAPerson(cid: number, version: number) {
  return apiPost<{ undo_token: string }>(`/clusters/${cid}/not-a-person`, {
    version,
  });
}
/** Assign every face of the given clusters to an existing person, in one
 *  undo-logged action. `clusterIds[i]` is checked against `versions[i]`. */
export function bulkAssignClusters(
  clusterIds: number[],
  versions: number[],
  personId: number,
) {
  return apiPost<{ undo_token: string }>("/clusters/bulk-assign", {
    cluster_ids: clusterIds,
    versions,
    person_id: personId,
  });
}

// ─── Reference-image API ─────────────────────────────────────────────────────

export function uploadReference(form: FormData) {
  return apiUpload<{ reference_id: number; status: string }>(
    "/people/references",
    form,
  );
}

export function fetchReference(id: number) {
  return apiGet<ReferenceDetail>(`/people/references/${id}`);
}

export function createSearch(body: {
  reference_ids: number[];
  person_id?: number;
}) {
  return apiPost<{ search_id: number; status: string; deduped: boolean }>(
    "/people/searches",
    body,
  );
}

export function fetchSearch(id: number) {
  return apiGet<SearchStatus>(`/people/searches/${id}`);
}

export function attachReferences(
  personId: number,
  body: {
    reference_ids: number[];
    cluster_ids: number[];
    versions: number[];
    set_cover: boolean;
  },
) {
  return apiPost<{ undo_token: string }>(
    `/people/${personId}/attach-references`,
    body,
  );
}

export function fetchReferenceMatches(id: number, personId?: number) {
  const p = new URLSearchParams();
  if (personId != null) p.set("person_id", String(personId));
  const q = p.toString();
  return apiGet<{ items: import("./models").ReferenceMatch[] }>(
    `/people/references/${id}/matches${q ? `?${q}` : ""}`,
  );
}

export function createPersonFromReference(payload: {
  name: string;
  reference_ids: number[];
  cluster_ids: number[];
  versions: number[];
  set_cover: boolean;
}) {
  return apiPost<{ id: number; name: string; undo_token: string }>(
    "/people",
    payload,
  );
}

export function attachReference(
  person_id: number,
  ref_id: number,
  payload: {
    cluster_ids: number[];
    versions: number[];
    set_cover: boolean;
  },
) {
  return apiPost<{ undo_token: string }>(
    `/people/${person_id}/references/${ref_id}/attach`,
    payload,
  );
}

export function deleteReference(person_id: number, ref_id: number) {
  return apiDelete<{ deleted: boolean }>(
    `/people/${person_id}/references/${ref_id}`,
  );
}

export function fetchPerson(id: number) {
  return apiGet<import("./models").PersonDetail>(`/people/${id}`);
}

/** All face groups (confirmed people + unnamed groups) present in a video. */
export function fetchVideoPeople(videoId: number) {
  return apiGet<{ items: VideoGroup[] }>(`/videos/${videoId}/people`);
}
/** One group's faces within a single video (review/tag modal). */
export function fetchVideoGroupFaces(
  videoId: number,
  sel: { person_id?: number; cluster_id?: number },
) {
  const p = new URLSearchParams();
  if (sel.person_id != null) p.set("person_id", String(sel.person_id));
  if (sel.cluster_id != null) p.set("cluster_id", String(sel.cluster_id));
  return apiGet<{ faces: ClusterFace[] }>(
    `/videos/${videoId}/group-faces?${p.toString()}`,
  );
}
/** Untag a person/group from one video (ignore its faces there). Undo-logged. */
export function untagFromVideo(
  videoId: number,
  sel: { person_id?: number; cluster_id?: number },
) {
  return apiPost<{ undo_token: string; untagged: number }>(
    `/videos/${videoId}/untag`,
    sel,
  );
}
export function ejectFaces(cid: number, version: number, face_ids: number[]) {
  return apiPost<{ undo_token: string; ejected: number }>(
    `/clusters/${cid}/eject`,
    { version, face_ids },
  );
}
export function undoAction(undo_token: string) {
  return apiPost<{ undone: string }>(`/actions/undo`, { undo_token });
}

export function fetchActivity(afterId = 0) {
  return apiGet<ActivitySnapshot>(`/activity?after_id=${afterId}`);
}

export function fetchHardware() {
  return apiGet<HardwareStatus>("/system/hardware");
}

export function fetchSystemStorage(refresh = false) {
  return apiGet<StorageSnapshotState>(
    `/system/storage${refresh ? "?refresh=true" : ""}`,
  );
}

export function fetchProgress() {
  return apiGet<ProgressSnapshot>("/progress");
}

export function fetchLibraryStats() {
  return apiGet<LibraryStats>("/library/stats");
}

export function fetchContinue() {
  return apiGet<{ item: ContinueItem | null }>("/library/continue");
}

export function fetchClusteringQuality() {
  return apiGet<ClusteringQuality>("/clustering/quality");
}

export function fetchMlConfig() {
  return apiGet<MlConfig>("/ml-config");
}

export function updateMlConfig(body: {
  mode: string;
  remote_uri: string;
  remote_token?: string | null;
  timeout_seconds: number;
  batch_size: number;
}) {
  return apiPut<MlConfig>("/ml-config", body);
}

export function testMlConfig(body: {
  remote_uri: string;
  remote_token?: string | null;
  timeout_seconds?: number;
}) {
  return apiPost<MlConfigTestResult>("/ml-config/test", body);
}
