import { useEffect, useRef } from "react";
import { saveWatch } from "../lib/api/client";
import { streamUrl } from "../lib/format";

export function Player({ videoId, resumeAt }: { videoId: number; resumeAt: number | null }) {
  const ref = useRef<HTMLVideoElement>(null);
  const lastSaved = useRef(0);

  useEffect(() => () => {
    const t = ref.current?.currentTime ?? 0;
    if (t > 0) void saveWatch(videoId, t);
  }, [videoId]);

  function onLoadedMetadata() {
    if (resumeAt && ref.current) ref.current.currentTime = resumeAt;
  }
  function onTimeUpdate() {
    const t = ref.current?.currentTime ?? 0;
    if (t - lastSaved.current >= 5) { lastSaved.current = t; void saveWatch(videoId, t); }
  }
  function onPause() {
    const t = ref.current?.currentTime ?? 0;
    if (t > 0) void saveWatch(videoId, t);
  }
  function onEnded() {
    void saveWatch(videoId, ref.current?.currentTime ?? 0, true);
  }

  return (
    <video ref={ref} data-testid="player-video" src={streamUrl(videoId)} controls
      className="w-full max-h-[70vh] bg-black rounded"
      onLoadedMetadata={onLoadedMetadata} onTimeUpdate={onTimeUpdate}
      onPause={onPause} onEnded={onEnded} />
  );
}
