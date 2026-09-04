export type CardStatus =
  | "probing"
  | "detecting_faces"
  | "ready"
  | "preview_only";

export interface VideoCard {
  id: number;
  filename: string;
  thumb_sha: string | null;
  status: CardStatus;
  playable: boolean;
  duration: number | null;
  /**
   * Bytes on disk (spec §5.2). Optional for backward compatibility with
   * existing call sites; the API always populates it. Treat absent/`undefined`
   * the same as "unknown" in UI.
   */
  size?: number;
  /** ISO capture/created date (spec §5.2), or null when unknown. */
  fs_created?: string | null;
  /** Top people detected in this video; present only when the list was fetched
   *  with include_people. */
  people?: VideoCardPerson[];
}

export interface VideoCardPerson {
  id: number;
  name: string;
  cover_sha: string | null;
}

export interface LibraryStats {
  videos: number;
  faces: number;
  people: number;
}

export interface ContinueItem {
  id: number;
  filename: string;
  thumb_sha: string | null;
  duration: number | null;
  position_s: number;
  people?: VideoCardPerson[];
}

export interface FeedRow {
  key: string;
  title: string;
  videos: VideoCard[];
}

export interface PersonRef {
  id: number;
  name: string;
  cover_face_id: number | null;
  cover_crop_sha: string | null;
}

export interface Person extends PersonRef {
  face_count: number;
  video_count: number;
}

export interface Suggestion {
  person_id: number;
  name: string;
  score: number;
  confidence: "strong" | "likely" | "possible";
  /** Independent evidence displayed to the user. Older servers may omit it;
   * every suggestion is still face-derived. */
  match_reasons?: Array<"face" | "path_name">;
}

export interface ClusterReviewItem {
  cluster_id: number;
  version: number;
  size: number;
  /** Current cluster membership; unlike `size`, this changes after ejection. */
  faces: number;
  status: string;
  sample_crops: string[];
  hero_sha: string | null;
  videos: number;
  /** Ranked confirmed-person matches for this unreviewed cluster (may be empty
   *  or absent on older payloads). */
  suggestions?: Suggestion[];
}

export interface IdentityAttention {
  summary: {
    review_total: number;
    confident_total: number;
    people_missing_references: number;
  };
  likely_people: Array<{
    person_id: number;
    name: string;
    cover_crop_sha: string | null;
    group_count: number;
    top_confidence: "strong" | "likely";
  }>;
  missing_references: Array<{
    person_id: number;
    name: string;
    cover_crop_sha: string | null;
    video_count: number;
  }>;
}

export interface ClusterFace {
  id: number;
  crop_sha: string;
  det_score: number;
}

export interface FaceDebugPage {
  items: ClusterFace[];
  next_cursor: string | null;
}

/**
 * A face group present in one video (VideoDetail people strip). Either a
 * confirmed person (`kind: "person"`, has `person_id`/`name`) or a not-yet-named
 * group (`kind: "group"`, has `cluster_id`/`version` for tagging).
 */
export interface VideoGroup {
  kind: "person" | "group";
  person_id: number | null;
  cluster_id: number | null;
  name: string | null;
  cover_crop_sha: string | null;
  face_count: number;
  version: number | null;
}

/**
 * Response shape for `GET /clusters/review`. `total` is the count of ALL
 * unreviewed clusters (the backlog), used by the People banner and the
 * Shell nav badge — distinct from the page length of `items`.
 */
export interface ReviewQueueResponse {
  items: ClusterReviewItem[];
  next_cursor: string | null;
  total: number;
}

export interface VideoDetail {
  id: number;
  filename: string;
  duration: number | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  container: string | null;
  video_codec: string | null;
  audio_codec: string | null;
  size: number | null;
  thumb_sha: string | null;
  playable: boolean;
  status: string;
  people: PersonRef[];
  same_folder: number[];
  similar: number[];
  watch_position_s: number | null;
}

export type MatchMode = "AND" | "OR";

/** Library/Home result ordering. Default is "newest". */
export type SortMode =
  | "newest"
  | "oldest"
  | "longest"
  | "recent_watch"
  | "largest";

/**
 * Full filter set for the Library/Home results grid. Lives in the URL
 * (see spec §7) and is consumed by `fetchVideos`. All fields optional so
 * callers can build it up incrementally; `cursor` carries pagination.
 */
export interface VideoFilters {
  people?: number[];
  clusters?: number[];
  match?: MatchMode;
  q?: string;
  filetype?: string[];
  size_min?: number;
  size_max?: number;
  sort?: SortMode;
  cursor?: string | null;
  /** When true, the API response includes top people per video (for face-dot rendering). */
  include_people?: boolean;
}

export interface JobRow {
  id: number;
  type: string;
  status: string;
  attempts: number;
  error: string | null;
  video_id: number | null;
  filename: string | null;
  created_at: string | null;
  started_at: string | null;
  finished_at: string | null;
}
export interface LogLine {
  id: number;
  job_id: number | null;
  video_id: number | null;
  kind: string;
  level: string;
  message: string;
  created_at: string | null;
}
export interface ActivitySnapshot {
  totals: { queued: number; running: number; done: number; failed: number };
  running: JobRow[];
  recent: JobRow[];
  logs: LogLine[];
  last_log_id: number;
}

/**
 * `GET /api/system/hardware`. Two halves: a static-ish `accelerator` (which ONNX
 * provider is in use + what's available) and best-effort live `metrics`. Every
 * metrics field is OPTIONAL and vendor-dependent — `system` may be `{}`, `gpu`
 * may be absent, and GPU keys differ by vendor. Render only what's present.
 */
export interface HardwareProvider {
  provider: string;
  label: string;
  accelerator: boolean;
}

export interface HardwareAccelerator {
  active: string;
  active_label: string;
  using_gpu: boolean;
  selected_providers: string[];
  available: HardwareProvider[];
}

/** Live system metrics — all optional; `system` may be an empty object. */
export interface HardwareSystemMetrics {
  cpu_percent?: number;
  cpu_count?: number;
  ram_used_bytes?: number;
  ram_total_bytes?: number;
  ram_percent?: number;
  load_avg?: number[];
}

/**
 * Live GPU metrics — present only when a GPU is detected. Memory/temperature
 * keys vary by vendor (apple: `memory_in_use_bytes`, no temp;
 * nvidia: `memory_used_bytes` + `memory_total_bytes` + `temperature_c`).
 */
export interface HardwareGpuMetrics {
  vendor?: string;
  utilization_percent?: number;
  memory_in_use_bytes?: number;
  memory_used_bytes?: number;
  memory_total_bytes?: number;
  temperature_c?: number;
}

export interface HardwareMetrics {
  system: HardwareSystemMetrics;
  gpu?: HardwareGpuMetrics;
  temperature_available: boolean;
}

export interface HardwareStatus {
  accelerator: HardwareAccelerator | null;
  metrics: HardwareMetrics;
  mode?: "local" | "remote";
  health?: string;
}

export interface StorageSnapshot {
  storage: {
    total_bytes: number;
    data_directory_bytes: number;
    database_bytes: number;
    categories: {
      thumbnails: number;
      face_crops: number;
      preview_frames: number;
      detection_frames: number;
      preview_cache: number;
      hero_crops: number;
      reference_images: number;
      pending_uploads: number;
      other: number;
    };
  };
  library: {
    videos: {
      active: number;
      ready: number;
      processing: number;
      failed: number;
      deleted: number;
      source_bytes: number;
    };
    named_people: number;
    faces: number;
    unreviewed_groups: number;
    sources: number;
    reference_images: number;
  };
  jobs: {
    queued: number;
    running: number;
    failed: number;
  };
}

export interface StorageSnapshotState {
  status: "refreshing" | "ready";
  refreshed_at: string | null;
  snapshot: StorageSnapshot | null;
}

export interface MlConfig {
  mode: "local" | "remote";
  remote_uri: string;
  token_set: boolean;
  timeout_seconds: number;
  batch_size: number;
}

export interface MlConfigTestResult {
  ok: boolean;
  hardware: unknown | null;
  error: string | null;
}

/**
 * `GET /api/clustering/quality`. A grouping-quality readout: how reliably the
 * face clusterer separates same-person from different-person faces on this
 * footage, plus a plain-language `verdict`. Percentile fields (`p5`/`p50`/`p95`)
 * may be `null`, and `cross_video_pairs` may be 0 — in which case `verdict.level`
 * is "unknown" and the genuine distribution is empty. EXPENSIVE on the backend
 * (scans faces): query with a long staleTime and NO polling.
 */
export interface QualityPercentiles {
  /** Count of pairs/persons the percentiles were measured over. */
  n: number;
  p5: number | null;
  p50: number | null;
  p95: number | null;
}

export interface QualityOperatingPoints {
  far_1pct: number | null;
  far_0_1pct: number | null;
  eer: number | null;
  genuine_recall_at_far_1pct: number | null;
  distributions_overlap: boolean;
  suggested_merge_cos: number | null;
}

export type QualityLevel = "unknown" | "poor" | "fair" | "good";

export interface QualityVerdict {
  level: QualityLevel;
  headline: string;
  detail: string;
}

export interface ClusteringQuality {
  persons_total: number;
  single_video_persons: number;
  cross_video_pairs: number;
  genuine_cross_video: QualityPercentiles;
  impostor: QualityPercentiles;
  operating_points: QualityOperatingPoints;
  noise_faces: number;
  size2_clusters: number;
  caveat: string;
  verdict: QualityVerdict;
}

export type ReferenceStatus = "pending" | "ready" | "failed";

/** Full details for a single reference image (GET /people/references/:id). */
export interface ReferenceDetail {
  status: ReferenceStatus;
  crop_sha: string | null;
  image_sha: string | null;
  bbox: [number, number, number, number] | null;
  image_w: number | null;
  image_h: number | null;
  det_score: number | null;
  quality_flags: number | null;
  faces_detected: number | null;
  failure_reason: string | null;
}

/** One video appearing in a reference-image search result. */
export interface SearchVideoMatch {
  video_id: number;
  filename: string;
  thumbnail_sha: string | null;
  duration: number | null;
  score: number;
  tier: "strong" | "likely" | "possible";
  face_count: number;
}

/** One cluster appearing in a reference-image search result. */
export interface SearchClusterMatch {
  cluster_id: number;
  version: number;
  score: number;
  tier: "strong" | "likely" | "possible";
  size: number;
  hero_sha: string | null;
  sample_crops: string[];
  video_count: number;
}

/** Full search result set returned once a search is ready. */
export interface SearchResult {
  videos: SearchVideoMatch[];
  clusters: SearchClusterMatch[];
  counts: {
    videos: number;
    strong: number;
    likely: number;
    possible: number;
    videos_truncated: boolean;
    clusters_truncated: boolean;
  };
  references: { usable: number; total: number };
}

/** Polling response for GET /people/searches/:id. */
export interface SearchStatus {
  status: "pending" | "running" | "ready" | "failed";
  scanned: number;
  total: number;
  percent: number;
  person_id: number | null;
  reference_ids: number[];
  failure_reason: string | null;
  result: SearchResult | null;
}

export interface ReferenceMatch {
  cluster_id: number;
  version: number;
  score: number;
  tier: string;
  size: number;
  hero_sha: string | null;
  sample_crops: string[];
  video_count: number;
}

export interface PersonDetail {
  id: number;
  name: string;
  cover_crop_sha: string | null;
  references: {
    id: number;
    crop_sha: string | null;
    image_sha: string | null;
    status: string;
  }[];
  video_count: number;
  face_count: number;
}

export interface RebuildProgress {
  status: string;
  op_job_id: number | null;
  videos_total: number;
  videos_ready: number;
  paused_reason: string | null;
}

export interface ProgressStep {
  name: "PROBE" | "THUMBNAIL" | "SAMPLE_FRAMES" | "DETECT_FACES" | "CLUSTER";
  state: "done" | "running" | "pending" | "failed";
  duration_s: number | null;
}
export interface ProgressVideo {
  id: number;
  filename: string;
  valid: boolean | null;
  current_step: string | null;
  eta_seconds: number;
  thumbnail_sha: string | null;
  container: string | null;
  size: number | null;
  duration: number | null;
  width: number | null;
  height: number | null;
  steps: ProgressStep[];
}
export interface ProgressSource {
  id: number;
  label: string;
  counts: {
    discovered: number;
    valid: number;
    invalid: number;
    pending: number;
    detected: number;
    done: number;
  };
  percent_done: number;
  eta_seconds: number;
  invalid_files: { filename: string; reason: string }[];
  videos: ProgressVideo[];
}
export interface ProgressSnapshot {
  updated_at: string;
  rates: {
    detect_per_frame_s: number;
    sample_per_frame_s: number;
    probe_s: number;
    thumbnail_s: number;
    recluster_s: number;
    calibrated: boolean;
  };
  // Two-phase progress: `detected`/`detect_total` track per-video detection;
  // `done` is the count clustered by the global recluster; `clustering_active`
  // is true while that recluster job is running.
  totals: {
    sources: number;
    videos: number;
    done: number;
    in_progress: number;
    pending: number;
    invalid: number;
    detected: number;
    detect_total: number;
    clustering_active: boolean;
    percent_done: number;
    eta_seconds: number;
  };
  sources: ProgressSource[];
}
