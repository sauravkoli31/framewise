import { ChevronDown, RotateCw, Users } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { useClusteringQuality } from "../hooks/queries/clustering";
import type { ClusteringQuality, QualityLevel } from "../lib/api/models";

/** Verdict-level → badge variant + label. poor=red, fair=amber, good=brand, unknown=muted. */
const LEVEL_BADGE: Record<
  QualityLevel,
  {
    variant: "destructive" | "secondary" | "outline";
    className: string;
    label: string;
  }
> = {
  poor: { variant: "destructive", className: "", label: "Poor" },
  fair: {
    variant: "outline",
    className: "border-amber-500/50 text-amber-400",
    label: "Fair",
  },
  good: {
    variant: "outline",
    className: "border-brand/60 text-brand",
    label: "Good",
  },
  unknown: { variant: "secondary", className: "", label: "Unknown" },
};

/** Render a similarity number to 2 decimals, or "—" when null/undefined. */
function fmt(n: number | null | undefined): string {
  return n == null ? "—" : n.toFixed(2);
}

/** A small labelled metric tile (value + optional sub-line). */
function Metric({
  label,
  value,
  hint,
}: {
  label: string;
  value: string;
  hint?: string;
}) {
  return (
    <div className="rounded-lg border border-border bg-muted/30 px-3 py-2">
      <p className="text-eyebrow mb-0.5">{label}</p>
      <p className="font-display text-lg font-semibold tabular-nums">{value}</p>
      {hint && <p className="text-[13px] text-muted-foreground">{hint}</p>}
    </div>
  );
}

function QualityBody({ q }: { q: ClusteringQuality }) {
  const badge = LEVEL_BADGE[q.verdict.level] ?? LEVEL_BADGE.unknown;
  const hasCross = q.cross_video_pairs > 0;
  const genuineMed = hasCross ? fmt(q.genuine_cross_video.p50) : "—";
  const impostorP95 = fmt(q.impostor.p95);
  const overlap = q.operating_points.distributions_overlap;

  return (
    <div className="space-y-4">
      {/* Verdict */}
      <div className="space-y-1">
        <div className="flex items-center gap-2">
          <Badge
            variant={badge.variant}
            className={cn("uppercase", badge.className)}
          >
            {badge.label}
          </Badge>
          <span className="font-semibold">{q.verdict.headline}</span>
        </div>
        <p className="text-sm text-muted-foreground">{q.verdict.detail}</p>
      </div>

      {/* Metrics */}
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Metric label="Groups" value={String(q.persons_total)} />
        <Metric label="Ungrouped faces" value={String(q.noise_faces)} />
        <Metric
          label="Single-video people"
          value={String(q.single_video_persons)}
          hint={`of ${q.persons_total}`}
        />
        <Metric
          label="Separation"
          value={
            hasCross ? `${genuineMed} vs ${impostorP95}` : `— vs ${impostorP95}`
          }
          hint={overlap ? "distributions overlap" : "same-person vs others"}
        />
      </div>

      {/* Call to action for poor footage — one line, not preachy. */}
      {q.verdict.level === "poor" && (
        <p className="text-[13px] text-muted-foreground">
          A stronger embedding model (AdaFace) would separate these faces
          better.
        </p>
      )}
    </div>
  );
}

export function ClusteringQualityCard() {
  const { data, isLoading, isError, isFetching, refetch } =
    useClusteringQuality();
  const [open, setOpen] = useState(true);

  return (
    <div
      data-testid="clustering-quality"
      className="bg-card border border-border rounded-[10px]"
    >
      {/* Header */}
      <div className="flex items-center justify-between gap-2 px-4 py-3">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          aria-expanded={open}
          className="flex items-center gap-2 text-left"
        >
          <Users className="size-4" aria-hidden="true" />
          <span className="font-display font-semibold">Grouping quality</span>
          <ChevronDown
            className={cn(
              "size-4 text-muted-foreground transition-transform",
              open && "rotate-180",
            )}
            aria-hidden="true"
          />
        </button>
        <Button
          type="button"
          variant="ghost"
          size="xs"
          onClick={() => refetch()}
          disabled={isFetching}
          aria-label="Refresh grouping quality"
        >
          <RotateCw
            className={cn("size-3.5", isFetching && "animate-spin")}
            aria-hidden="true"
          />
          Refresh
        </Button>
      </div>

      {open && (
        <div className="px-4 pb-4">
          {isLoading && (
            <div className="space-y-4">
              <Skeleton className="h-5 w-2/3" />
              <Skeleton className="h-4 w-full" />
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {[0, 1, 2, 3].map((i) => (
                  <Skeleton key={i} className="h-16" />
                ))}
              </div>
            </div>
          )}
          {isError && !data && (
            <p className="text-sm text-muted-foreground">
              Grouping quality unavailable.
            </p>
          )}
          {data && <QualityBody q={data} />}
        </div>
      )}
    </div>
  );
}
