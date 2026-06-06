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
