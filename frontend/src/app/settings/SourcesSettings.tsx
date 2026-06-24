import { useState } from "react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import {
  useAddSource,
  useDeleteSource,
  useRebuildProgress,
  useRebuildSource,
  useRescanSource,
  useSources,
} from "../../hooks/queries/sources";
import { Panel } from "./Panel";

const REBUILD_CONFIRM_WORD = "REBUILD";

function RebuildBadge({ sourceId }: { sourceId: number }) {
  const { data } = useRebuildProgress(sourceId, {
    enabled: true,
  });
  if (!data?.status.startsWith("rebuild_")) return null;
  const label =
    data.videos_total > 0
      ? `rebuilding · ${data.videos_ready}/${data.videos_total}`
      : "rebuilding";
  return (
    <Badge variant="secondary" className="text-xs">
      {label}
    </Badge>
  );
}

export function SourcesSettings() {
  const [subPath, setSubPath] = useState("");
  const [label, setLabel] = useState("");
  const [err, setErr] = useState<string | null>(null);

  const { data } = useSources();
  const add = useAddSource({
    onSuccess: () => {
      setSubPath("");
      setLabel("");
      setErr(null);
      toast.success("Source added");
    },
    onError: (e: unknown) => setErr((e as Error).message),
  });
  const rescan = useRescanSource({
    onSuccess: () => toast.success("Rescan started"),
    onError: (e: unknown) =>
      toast.error(`Rescan failed: ${(e as Error).message}`),
  });
  const rebuild = useRebuildSource({
    onSuccess: () => toast.success("Rebuild started"),
    onError: (e: unknown) =>
      toast.error(`Rebuild failed: ${(e as Error).message}`),
  });
  const del = useDeleteSource({
    onSuccess: () => toast.success("Source deleted"),
    onError: (e: unknown) =>
      toast.error(`Delete failed: ${(e as Error).message}`),
  });

  const [pending, setPending] = useState<{
    kind: "delete" | "rebuild";
    id: number;
    label: string;
  } | null>(null);

  // Typed confirm state for rebuild dialog
  const [rebuildConfirmText, setRebuildConfirmText] = useState("");

  const sources = data?.items ?? [];

  function handleDialogOpenChange(open: boolean) {
    if (!open) {
      setPending(null);
      setRebuildConfirmText("");
    }
  }

  function isRebuilding(status: string) {
    return status.startsWith("rebuild_");
  }

  return (
    <div className="space-y-6">
      <Panel label="Sources" title="Video libraries">
        <ul className="space-y-2">
          {sources.map((s) => (
            <li
              key={s.id}
              className="flex items-center justify-between rounded-lg border border-border bg-muted/30 px-4 py-3"
            >
              <div>
                <p className="text-sm font-medium">{s.label}</p>
                {s.status === "unavailable" ? (
                  <p className="text-amber-600 dark:text-amber-400 mt-0.5 text-sm">
                    {s.root_path} · path not reachable — check the mount
                  </p>
                ) : (
                  <p className="text-meta mt-0.5">
                    {s.root_path} · {s.status}
                  </p>
                )}
              </div>
              <div className="flex items-center gap-2">
                {isRebuilding(s.status) && <RebuildBadge sourceId={s.id} />}
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => rescan.mutate(s.id)}
                  title="Pick up newly added or removed files (keeps existing data)"
                >
                  Rescan
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={isRebuilding(s.status)}
                  onClick={() =>
                    setPending({ kind: "rebuild", id: s.id, label: s.label })
                  }
                  title="Purge all indexed data and re-process from scratch"
                >
                  Rebuild
                </Button>
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  onClick={() =>
                    setPending({ kind: "delete", id: s.id, label: s.label })
                  }
                >
                  Delete
                </Button>
              </div>
            </li>
          ))}
          {sources.length === 0 && (
            <li className="text-meta">No sources yet.</li>
          )}
        </ul>
      </Panel>

      <Panel label="Sources" title="Add a source">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            add.mutate({ sub_path: subPath, label });
          }}
          className="space-y-3"
        >
          <label htmlFor="source-path" className="block text-sm">
            Folder path
            <Input
              id="source-path"
              value={subPath}
              onChange={(e) => setSubPath(e.target.value)}
              className="mt-1"
              placeholder="/media/movies"
            />
            <p className="text-meta mt-1 text-xs">
              An absolute path the app can read — e.g.{" "}
              <code>/media/movies</code>, or a mounted SMB/NAS share. In Docker,
              bind-mount it into the api + worker containers first.
            </p>
          </label>
          <label htmlFor="source-label" className="block text-sm">
            Label
            <Input
              id="source-label"
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              className="mt-1"
              placeholder="Home videos"
            />
          </label>
          {err && <p className="text-sm text-destructive">{err}</p>}
          <Button type="submit" disabled={add.isPending || !subPath || !label}>
            Add source
          </Button>
        </form>
      </Panel>

      {/* Delete confirm — simple ConfirmDialog */}
      <ConfirmDialog
        open={pending?.kind === "delete"}
        onOpenChange={(o) => {
          if (!o) setPending(null);
        }}
        destructive
        title={`Delete "${pending?.label ?? ""}"?`}
        description="This removes all indexed data for the source. Your video files are NOT touched."
        confirmLabel="Delete source"
        onConfirm={() => {
          if (pending?.kind === "delete") del.mutate(pending.id);
        }}
      />

      {/* Rebuild confirm — typed confirm dialog ("REBUILD") */}
      <Dialog
        open={pending?.kind === "rebuild"}
        onOpenChange={handleDialogOpenChange}
      >
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>
              Rebuild &ldquo;{pending?.kind === "rebuild" ? pending.label : ""}
              &rdquo;?
            </DialogTitle>
            <DialogDescription>
              This purges all of the source&apos;s indexed data and re-processes
              every file from scratch. Type{" "}
              <strong>{REBUILD_CONFIRM_WORD}</strong> to confirm.
            </DialogDescription>
          </DialogHeader>
          <Input
            value={rebuildConfirmText}
            onChange={(e) => setRebuildConfirmText(e.target.value)}
            placeholder={`Type ${REBUILD_CONFIRM_WORD} to confirm`}
            autoComplete="off"
          />
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => handleDialogOpenChange(false)}
            >
              Cancel
            </Button>
            <Button
              type="button"
              variant="destructive"
              disabled={rebuildConfirmText !== REBUILD_CONFIRM_WORD}
              onClick={() => {
                if (
                  pending?.kind === "rebuild" &&
                  rebuildConfirmText === REBUILD_CONFIRM_WORD
                ) {
                  rebuild.mutate({
                    id: pending.id,
                    confirm: rebuildConfirmText,
                  });
                  handleDialogOpenChange(false);
                }
              }}
            >
              Rebuild source
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
