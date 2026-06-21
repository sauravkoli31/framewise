import { useState } from "react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { HardwareStatus } from "../components/HardwareStatus";
import { MlProcessingPanel } from "../components/MlProcessingPanel";
import { ThemeToggle } from "../components/ThemeToggle";
import {
  useAddSource,
  useDeleteSource,
  useRebuildSource,
  useRescanSource,
  useSources,
} from "../hooks/queries/sources";

// ── Shared panel wrapper ────────────────────────────────────────────────────
function Panel({
  label,
  title,
  children,
}: {
  label: string;
  title: string;
  children: React.ReactNode;
}) {
  return (
    <section className="bg-card border border-border rounded-[10px] p-5 space-y-4">
      <div>
        <p className="text-eyebrow mb-0.5">{label}</p>
        <h2 className="font-display text-lg font-bold tracking-tight">
          {title}
        </h2>
      </div>
      {children}
    </section>
  );
}

export function Settings() {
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

  const sources = data?.items ?? [];

  return (
    <div className="max-w-2xl space-y-6">
      {/* Page header */}
      <div>
        <p className="text-eyebrow mb-1">Configuration</p>
        <h1 className="font-display text-2xl font-bold tracking-tight">
          Settings
        </h1>
      </div>

      {/* ── Appearance ─────────────────────────────────────────────────── */}
      <Panel label="Appearance" title="Theme">
        <div className="flex items-center justify-between gap-4">
          <div>
            <p className="text-sm font-medium">Color theme</p>
            <p className="text-meta mt-0.5">
              Switch between light and dark mode.
            </p>
          </div>
          <ThemeToggle />
        </div>
      </Panel>

      {/* ── Sources ────────────────────────────────────────────────────── */}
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
              <div className="flex gap-2">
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

      {/* ── Add source ─────────────────────────────────────────────────── */}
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

      {/* ── ML Processing ──────────────────────────────────────────────── */}
      <MlProcessingPanel />

      {/* ── Hardware ───────────────────────────────────────────────────── */}
      <Panel label="System" title="Hardware">
        <HardwareStatus />
      </Panel>

      <ConfirmDialog
        open={pending !== null}
        onOpenChange={(o) => {
          if (!o) setPending(null);
        }}
        destructive={pending?.kind === "delete"}
        title={
          pending?.kind === "delete"
            ? `Delete "${pending.label}"?`
            : `Rebuild "${pending?.label ?? ""}"?`
        }
        description={
          pending?.kind === "delete"
            ? "This removes all indexed data for the source. Your video files are NOT touched."
            : "This purges all of the source's indexed data and re-processes every file from scratch."
        }
        confirmLabel={
          pending?.kind === "delete" ? "Delete source" : "Rebuild source"
        }
        onConfirm={() => {
          if (pending?.kind === "delete") del.mutate(pending.id);
          else if (pending?.kind === "rebuild") rebuild.mutate(pending.id);
        }}
      />
    </div>
  );
}
