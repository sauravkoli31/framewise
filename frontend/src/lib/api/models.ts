export type CardStatus = "probing" | "detecting_faces" | "ready" | "preview_only";

export interface VideoCard {
  id: number;
  filename: string;
  thumb_sha: string | null;
  status: CardStatus;
  playable: boolean;
  duration: number | null;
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
}

export interface Person extends PersonRef {
  face_count: number;
  cover_crop_sha: string | null;
}

export interface ClusterReviewItem {
  cluster_id: number;
  version: number;
  size: number;
  status: string;
  sample_crops: string[];
}

export interface ClusterFace {
  id: number;
  crop_sha: string;
  det_score: number;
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
