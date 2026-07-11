import { useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { usePeople } from "../hooks/queries/people";
import { useNameCluster } from "../hooks/queries/review";
import {
  type UntagSel,
  useUntagFromVideo,
  useVideoGroupFaces,
  useVideoPeople,
  useVideoUndo,
  videoKeys,
} from "../hooks/queries/videos";
import type { VideoGroup } from "../lib/api/models";
import { artifactUrl } from "../lib/format";
import { NameCombobox } from "./NameCombobox";

/** The untag/faces selector for a group: by person when confirmed, else cluster. */
function selOf(g: VideoGroup): UntagSel {
  return g.person_id != null
    ? { person_id: g.person_id }
    : { cluster_id: g.cluster_id ?? undefined };
}

/**
 * People strip below a video: every face group present (confirmed people AND
 * unnamed groups). Each rounded tile has a top-right ✕ to untag that person/
 * group from THIS video (undoable); clicking the tile opens a modal to review
 * its faces and tag it.
 */
export function VideoPeopleStrip({ videoId }: { videoId: number }) {
  const { data, isLoading } = useVideoPeople(videoId);
  const [active, setActive] = useState<VideoGroup | null>(null);
  const undo = useVideoUndo(videoId);
  const untag = useUntagFromVideo(videoId, {
    onSuccess: (r) => {
      toast.success("Untagged from this video", {
        action: { label: "Undo", onClick: () => undo.mutate(r.undo_token) },
      });
    },
    onError: (e) =>
      toast.error(e instanceof Error ? e.message : "Couldn't untag"),
  });

  const groups = data?.items ?? [];
  if (isLoading || groups.length === 0) return null;

  return (
    <section>
      <h2 className="text-eyebrow mb-3">People</h2>
      <div className="flex flex-wrap gap-4">
        {groups.map((g) => {
          const label = g.name ?? "Unnamed";
          const cover = artifactUrl("crops", g.cover_crop_sha);
          return (
            <div
              key={g.kind === "person" ? `p${g.person_id}` : `c${g.cluster_id}`}
              className="relative w-20 shrink-0"
            >
              <button
                type="button"
                aria-label={`Untag ${g.name ?? "group"}`}
                disabled={untag.isPending}
                onClick={() => untag.mutate(selOf(g))}
                className="absolute -right-1 -top-1 z-10 grid size-6 place-items-center rounded-full border border-border bg-background text-muted-foreground shadow-sm transition hover:bg-accent hover:text-foreground disabled:opacity-50"
              >
                <X className="size-3.5" />
              </button>
              <button
                type="button"
                aria-label={`Review ${g.name ?? "group"}`}
                onClick={() => setActive(g)}
                className="group flex w-full flex-col items-center"
              >
                <div className="size-16 overflow-hidden rounded-full bg-card ring-1 ring-border transition-shadow group-hover:ring-primary">
                  {cover ? (
                    <img
                      src={cover}
                      alt={label}
                      className="size-full object-cover"
                    />
                  ) : (
                    <div className="grid size-full place-items-center text-[13px] text-white/30">
                      {label.slice(0, 1)}
                    </div>
                  )}
                </div>
                <span className="mt-1 max-w-full truncate text-[13px] group-hover:text-primary">
                  {label}
                </span>
                <span className="text-meta">
                  {g.face_count} face{g.face_count === 1 ? "" : "s"}
                </span>
              </button>
            </div>
          );
        })}
      </div>

      {active && (
        <GroupReviewModal
          videoId={videoId}
          group={active}
          onClose={() => setActive(null)}
          onUntag={() => {
            untag.mutate(selOf(active));
            setActive(null);
          }}
        />
      )}
    </section>
  );
}

function GroupReviewModal({
  videoId,
  group,
  onClose,
  onUntag,
}: {
  videoId: number;
  group: VideoGroup;
  onClose: () => void;
  onUntag: () => void;
}) {
  const qc = useQueryClient();
  const { data: facesData } = useVideoGroupFaces(videoId, selOf(group), {
    enabled: true,
  });
  const { data: people } = usePeople();
  const name = useNameCluster(group.cluster_id ?? 0, {
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: videoKeys.people(videoId) });
      toast.success("Tagged");
      onClose();
    },
    onError: (e) =>
      toast.error(e instanceof Error ? e.message : "Couldn't tag"),
  });

  const faces = facesData?.faces ?? [];
  // One thumbnail per stored crop: within-video near-duplicate detections share
  // a crop_sha, so without this a talking-head clip repeats one JPEG dozens of
  // times. Counts and the tag action still cover every underlying face row.
  const uniqueCropFaces = faces.filter(
    (f, i) => faces.findIndex((x) => x.crop_sha === f.crop_sha) === i,
  );
  const busy = name.isPending;
  const taggable = group.kind === "group" && group.cluster_id != null;

  return (
    <Dialog
      open
      onOpenChange={(o) => {
        if (!o) onClose();
      }}
    >
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>
            {group.name ?? "Unnamed group"} · {group.face_count} face
            {group.face_count === 1 ? "" : "s"} in this video
          </DialogTitle>
        </DialogHeader>

        <div className="grid max-h-[40vh] grid-cols-4 gap-2 overflow-auto sm:grid-cols-6">
          {uniqueCropFaces.map((f) => (
            <img
              key={f.id}
              src={artifactUrl("crops", f.crop_sha) ?? ""}
              alt=""
              className="aspect-square w-full rounded object-cover"
            />
          ))}
        </div>

        {taggable && (
          <div className="rounded-[10px] border border-border bg-card p-3">
            <NameCombobox
              people={people?.items ?? []}
              selectedCount={faces.length}
              disabled={busy}
              onPick={(pick) =>
                name.mutate({ pick, version: group.version ?? 0 })
              }
            />
          </div>
        )}

        <DialogFooter>
          <Button variant="destructive" disabled={busy} onClick={onUntag}>
            Untag from this video
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
