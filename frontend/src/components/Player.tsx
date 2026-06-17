import { useEffect, useRef } from "react";
import { useSaveWatch } from "../hooks/queries/videos";
import { streamUrl } from "../lib/format";

export function Player({
  videoId,
  resumeAt,
}: {
  videoId: number;
  resumeAt: number | null;
}) {
  const ref = useRef<HTMLVideoElement>(null);
  const lastSaved = useRef(0);
  const completed = useRef(false);
  const saveWatch = useSaveWatch();

  useEffect(() => {
    // fresh per video: a new id hasn't been completed and has no prior save mark
    completed.current = false;
    lastSaved.current = 0;
    return () => {
      // don't downgrade a just-completed watch back to incomplete on unmount
      if (completed.current) return;
      // intentionally read the LIVE position at cleanup time (not a mount-time copy)
      // eslint-disable-next-line react-hooks/exhaustive-deps
      const t = ref.current?.currentTime ?? 0;
      if (t > 0) void saveWatch(videoId, t);
    };
    // saveWatch is a stable useCallback from useSaveWatch.
  }, [videoId, saveWatch]);

  function onLoadedMetadata() {
    if (resumeAt != null && resumeAt > 0 && ref.current) {
      ref.current.currentTime = resumeAt;
      lastSaved.current = resumeAt; // don't immediately re-POST the position we just restored
    }
  }
  function onTimeUpdate() {
    const t = ref.current?.currentTime ?? 0;
    if (t - lastSaved.current >= 5) {
      lastSaved.current = t;
      void saveWatch(videoId, t);
    }
  }
  function onPause() {
    const t = ref.current?.currentTime ?? 0;
    if (t > 0) void saveWatch(videoId, t);
  }
  function onEnded() {
    completed.current = true;
    void saveWatch(videoId, ref.current?.currentTime ?? 0, true);
  }

  return (
    // biome-ignore lint/a11y/useMediaCaption: user-imported local videos have no caption tracks available
    <video
      ref={ref}
      data-testid="player-video"
      src={streamUrl(videoId)}
      controls
      className="w-full max-h-[70vh] bg-black rounded-[10px]"
      onLoadedMetadata={onLoadedMetadata}
      onTimeUpdate={onTimeUpdate}
      onPause={onPause}
      onEnded={onEnded}
    />
  );
}
