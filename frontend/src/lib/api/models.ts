export type CardStatus = "probing" | "detecting_faces" | "ready" | "preview_only";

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
}

export interface ClusterReviewItem {
  cluster_id: number;
  version: number;
  size: number;
  status: string;
  sample_crops: string[];
  hero_sha: string | null;
  videos: number;
}

export interface ClusterFace {
  id: number;
  crop_sha: string;
  det_score: number;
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
export type SortMode = "newest" | "oldest" | "longest" | "recent_watch" | "largest";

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
}

export interface JobRow {
  id: number; type: string; status: string; attempts: number;
  error: string | null; video_id: number | null; filename: string | null;
  created_at: string | null; started_at: string | null; finished_at: string | null;
}
export interface LogLine {
  id: number; job_id: number | null; video_id: number | null;
  kind: string; level: string; message: string; created_at: string | null;
}
export interface ActivitySnapshot {
  totals: { queued: number; running: number; done: number; failed: number };
  running: JobRow[]; recent: JobRow[]; logs: LogLine[]; last_log_id: number;
}
