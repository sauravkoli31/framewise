import { Database, HardDrive, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useSystemStorage } from "@/hooks/queries/storage";
import { formatBytes } from "@/lib/format";

const categoryLabels = {
  thumbnails: "Thumbnails",
  face_crops: "Face crops",
  preview_frames: "Preview frames",
  detection_frames: "Detection frames",
  preview_cache: "Preview cache",
  hero_crops: "Person covers",
  reference_images: "Reference images",
  pending_uploads: "Pending uploads",
  other: "Other",
} as const;

function CountMetric({
  label,
  value,
  hint,
}: {
  label: string;
  value: number | string;
  hint?: React.ReactNode;
}) {
  return (
    <div className="rounded-lg border border-border bg-muted/30 px-3 py-2.5">
      <p className="text-meta">{label}</p>
      <p className="font-display text-xl font-semibold tabular-nums">
        {typeof value === "number" ? value.toLocaleString() : value}
      </p>
      {hint && (
        <div className="text-meta mt-1 flex flex-wrap gap-x-2">{hint}</div>
      )}
    </div>
  );
}

export function StorageStatus() {
  const { data, isLoading, isError, isFetching, refresh } = useSystemStorage();

  if (isLoading || (data?.status === "refreshing" && !data.snapshot)) {
    return (
      <p className="text-sm text-muted-foreground" aria-live="polite">
        Measuring storage…
      </p>
    );
  }

  if (isError || !data?.snapshot) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          Storage metrics are unavailable. Check the API and try again.
        </p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => refresh()}
          disabled={isFetching}
          aria-label="Refresh storage metrics"
        >
          <RefreshCw className={isFetching ? "animate-spin" : undefined} />
          Try again
        </Button>
      </div>
    );
  }

  const { storage, library, jobs } = data.snapshot;
  const categories = Object.entries(categoryLabels) as Array<
    [keyof typeof categoryLabels, string]
  >;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3 rounded-lg border border-brand/25 bg-brand/5 p-4">
        <div>
          <p className="text-eyebrow mb-1">Managed footprint</p>
          <p className="font-display text-3xl font-bold tracking-tight tabular-nums">
            {formatBytes(storage.total_bytes)}
          </p>
          <p className="text-meta mt-1">Artifacts and database combined</p>
        </div>
        <Button
          variant="outline"
          size="sm"
          onClick={() => refresh()}
          disabled={isFetching}
          aria-label="Refresh storage metrics"
        >
          <RefreshCw
            className={
              isFetching || data.status === "refreshing"
                ? "animate-spin"
                : undefined
            }
          />
          {data.status === "refreshing" ? "Updating…" : "Refresh"}
        </Button>
      </div>

      <div className="grid gap-2 sm:grid-cols-2">
        <div className="flex items-center gap-3 rounded-lg border border-border px-3 py-2.5">
          <HardDrive
            className="size-4 text-muted-foreground"
            aria-hidden="true"
          />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-medium">Data directory</p>
            <p className="text-meta">Generated media and caches</p>
          </div>
          <span className="font-medium tabular-nums">
            {formatBytes(storage.data_directory_bytes)}
          </span>
        </div>
        <div className="flex items-center gap-3 rounded-lg border border-border px-3 py-2.5">
          <Database
            className="size-4 text-muted-foreground"
            aria-hidden="true"
          />
          <div className="min-w-0 flex-1">
            <p className="text-sm font-medium">PostgreSQL</p>
            <p className="text-meta">Metadata and face embeddings</p>
          </div>
          <span className="font-medium tabular-nums">
            {formatBytes(storage.database_bytes)}
          </span>
        </div>
      </div>

      <div>
        <p className="text-eyebrow mb-2">Data directory breakdown</p>
        <dl className="grid gap-x-5 gap-y-1 sm:grid-cols-2">
          {categories.map(([key, label]) => (
            <div
              key={key}
              className="flex items-center justify-between gap-3 border-b border-border/60 py-1.5 text-sm"
            >
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="font-medium tabular-nums">
                {formatBytes(storage.categories[key])}
              </dd>
            </div>
          ))}
        </dl>
      </div>

      <div>
        <p className="text-eyebrow mb-2">Library & processing</p>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
          <CountMetric
            label="Videos"
            value={library.videos.active}
            hint={
              <>
                <span>{library.videos.ready} ready</span>
                <span>{library.videos.processing} processing</span>
                <span>{library.videos.failed} failed</span>
                <span>{library.videos.deleted} deleted</span>
              </>
            }
          />
          <CountMetric
            label="Indexed media"
            value={formatBytes(library.videos.source_bytes)}
            hint="Original video files"
          />
          <CountMetric label="Named people" value={library.named_people} />
          <CountMetric label="Detected faces" value={library.faces} />
          <CountMetric
            label="Groups to review"
            value={library.unreviewed_groups}
          />
          <CountMetric label="Sources" value={library.sources} />
          <CountMetric
            label="Reference images"
            value={library.reference_images}
          />
          <CountMetric
            label="Jobs"
            value={jobs.queued + jobs.running}
            hint={
              <>
                <span>{jobs.queued} queued</span>
                <span>{jobs.running} running</span>
                <span>{jobs.failed} failed</span>
              </>
            }
          />
        </div>
      </div>
    </div>
  );
}
