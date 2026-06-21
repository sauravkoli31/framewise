import { X } from "lucide-react";
import { useEffect } from "react";
import { useReference } from "@/hooks/queries/people";
import { PhotoThumb } from "./PhotoThumb";

export function PhotoRow({
  id,
  onReady,
  onRemove,
}: {
  id: number;
  onReady: (id: number, ready: boolean) => void;
  onRemove: (id: number) => void;
}) {
  const { data } = useReference(id, { enabled: id > 0 });

  // Report readiness via effect — never during render — to avoid state updates
  // in render and maintain the referential stability guarantee for useCallback.
  useEffect(() => {
    onReady(id, data?.status === "ready");
  }, [id, data?.status, onReady]);

  return (
    <div className="group relative">
      <button
        type="button"
        aria-label="Remove photo"
        onClick={() => onRemove(id)}
        className="absolute right-1 top-1 z-10 flex size-5 items-center justify-center rounded-md border bg-background/90 opacity-0 shadow-sm transition group-hover:opacity-100 focus-visible:opacity-100"
      >
        <X className="size-3" />
      </button>
      {!data || data.status === "pending" ? (
        <div className="aspect-square animate-pulse rounded-lg bg-muted" />
      ) : data.status === "failed" ? (
        <div className="flex aspect-square items-center justify-center rounded-lg border border-destructive/40 bg-destructive/10 p-1 text-center text-[10px] text-destructive">
          {data.failure_reason === "low_confidence"
            ? "Face too unclear — try a sharper photo"
            : data.failure_reason === "no_face"
              ? "No face found"
              : "Couldn't process"}
        </div>
      ) : (
        <PhotoThumb reference={data} />
      )}
    </div>
  );
}
