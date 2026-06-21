import { useCallback, useRef, useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { useCreateSearch, useUploadReference } from "@/hooks/queries/people";
import { validateImageFile } from "@/lib/imageValidation";
import { useMatchReview } from "@/state/MatchReviewContext";
import { useActiveSearch } from "@/state/useActiveSearch";
import { PhotoRow } from "./PhotoRow";

export function PhotosPanel() {
  const inputRef = useRef<HTMLInputElement>(null);
  const [entries, setEntries] = useState<number[]>([]);
  const [readySet, setReadySet] = useState<Set<number>>(new Set());

  const upload = useUploadReference();
  const createSearch = useCreateSearch();
  const { setSearchId } = useActiveSearch();
  const { personId, setReferenceIds } = useMatchReview();

  const onReady = useCallback((id: number, ready: boolean) => {
    setReadySet((s) => {
      const n = new Set(s);
      ready ? n.add(id) : n.delete(id);
      return n;
    });
  }, []);

  async function onFiles(files: FileList | null) {
    if (!files?.length) return;
    const results = await Promise.allSettled(
      Array.from(files).map(async (file) => {
        const err = validateImageFile(file);
        if (err) throw new Error(err);
        const form = new FormData();
        form.append("file", file);
        return (await upload.mutateAsync(form)).reference_id;
      }),
    );
    const ids: number[] = [];
    for (const r of results) {
      if (r.status === "fulfilled") {
        ids.push(r.value);
      } else {
        toast.error(r.reason?.message ?? "Upload failed");
      }
    }
    if (ids.length) setEntries((prev) => [...prev, ...ids]);
  }

  // Remove is client-side state drop only — we do NOT call the delete API
  // because these are unattached references (no person_id yet) and
  // useDeleteReference requires both person_id + ref_id. Orphaned unattached
  // uploads are reclaimed by the backend's reap_unattached_references sweeper.
  function onRemove(id: number) {
    setEntries((p) => p.filter((x) => x !== id));
    setReadySet((s) => {
      const n = new Set(s);
      n.delete(id);
      return n;
    });
  }

  function onStartOver() {
    setEntries([]);
    setReadySet(new Set());
    setSearchId(null);
  }

  async function onFind() {
    const ids = entries.filter((id) => readySet.has(id));
    if (!ids.length) return;
    const body =
      personId != null
        ? { reference_ids: ids, person_id: personId }
        : { reference_ids: ids };
    const { search_id } = await createSearch.mutateAsync(body);
    setReferenceIds(ids);
    setSearchId(search_id);
  }

  const hasUnready = entries.length > 0 && readySet.size === 0;

  return (
    <aside
      data-testid="photos-panel"
      className="sticky top-4 flex max-h-[calc(100vh-2rem)] w-72 shrink-0 flex-col gap-3 rounded-xl border bg-card p-3"
    >
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Photos</h2>
        <div className="flex gap-1">
          {entries.length > 0 && (
            <Button size="sm" variant="ghost" onClick={onStartOver}>
              Start over
            </Button>
          )}
          <Button
            size="sm"
            variant="secondary"
            onClick={() => inputRef.current?.click()}
          >
            Add photos
          </Button>
        </div>
      </div>

      <input
        ref={inputRef}
        data-testid="photos-input"
        type="file"
        accept="image/jpeg,image/png"
        multiple
        className="sr-only"
        onChange={(e) => onFiles(e.target.files)}
      />

      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
        <div className="grid grid-cols-2 gap-2">
          {entries.map((id) => (
            <PhotoRow key={id} id={id} onReady={onReady} onRemove={onRemove} />
          ))}
        </div>

        {entries.length === 0 && (
          <p className="text-xs text-muted-foreground">
            Add one or more clear photos of a person to find their videos.
          </p>
        )}

        {hasUnready && (
          <p className="text-xs text-muted-foreground">
            No usable photos yet — add a clearer, front-facing one.
          </p>
        )}
      </div>

      <Button
        data-testid="find-videos"
        disabled={readySet.size === 0 || createSearch.isPending}
        onClick={onFind}
      >
        Find videos
      </Button>
    </aside>
  );
}
