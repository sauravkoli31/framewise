import { Cpu, Zap } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { formatBytes } from "@/lib/format";
import { useHardware } from "../hooks/queries/hardware";
import type {
  HardwareGpuMetrics,
  HardwareSystemMetrics,
} from "../lib/api/models";

/** A labelled live-metric tile (value + optional sub-line). */
function Metric({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-lg border bg-muted/30 px-3 py-2">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-lg font-semibold tabular-nums">{value}</p>
      {hint && <p className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

/** A thin progress bar for percentage metrics. */
function PercentBar({ percent }: { percent: number }) {
  const clamped = Math.max(0, Math.min(100, percent));
  return (
    <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-muted">
      <div className="h-full rounded-full bg-brand" style={{ width: `${clamped}%` }} />
    </div>
  );
}

/** Live system (CPU / RAM / load) metrics — renders only the present fields. */
function SystemMetrics({ sys }: { sys: HardwareSystemMetrics }) {
  const tiles: React.ReactNode[] = [];

  if (sys.cpu_percent != null) {
    tiles.push(
      <div key="cpu" className="rounded-lg border bg-muted/30 px-3 py-2">
        <p className="text-xs text-muted-foreground">CPU</p>
        <p className="text-lg font-semibold tabular-nums">{Math.round(sys.cpu_percent)}%</p>
        {sys.cpu_count != null && (
          <p className="text-xs text-muted-foreground">{sys.cpu_count} cores</p>
        )}
        <PercentBar percent={sys.cpu_percent} />
      </div>,
    );
  }

  if (sys.ram_used_bytes != null && sys.ram_total_bytes != null) {
    const pct = sys.ram_percent ?? (sys.ram_used_bytes / sys.ram_total_bytes) * 100;
    tiles.push(
      <div key="ram" className="rounded-lg border bg-muted/30 px-3 py-2">
        <p className="text-xs text-muted-foreground">RAM</p>
        <p className="text-lg font-semibold tabular-nums">{Math.round(pct)}%</p>
        <p className="text-xs text-muted-foreground">
          {formatBytes(sys.ram_used_bytes)} / {formatBytes(sys.ram_total_bytes)}
        </p>
        <PercentBar percent={pct} />
      </div>,
    );
  }

  if (sys.load_avg && sys.load_avg.length > 0) {
    tiles.push(
      <Metric
        key="load"
        label="Load average"
        value={sys.load_avg.map((n) => n.toFixed(2)).join("  ")}
        hint="1m · 5m · 15m"
      />,
    );
  }

  if (tiles.length === 0) {
    return <p className="text-sm text-muted-foreground">Live metrics unavailable.</p>;
  }
  return <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">{tiles}</div>;
}

/** Live GPU metrics — utilization, memory, temperature (when reported). */
function GpuMetrics({
  gpu,
  showTemp,
}: {
  gpu: HardwareGpuMetrics;
  showTemp: boolean;
}) {
  const tiles: React.ReactNode[] = [];

  if (gpu.utilization_percent != null) {
    tiles.push(
      <div key="util" className="rounded-lg border bg-muted/30 px-3 py-2">
        <p className="text-xs text-muted-foreground">GPU utilization</p>
        <p className="text-lg font-semibold tabular-nums">
          {Math.round(gpu.utilization_percent)}%
        </p>
        <PercentBar percent={gpu.utilization_percent} />
      </div>,
    );
  }

  // Vendor-dependent memory keys: nvidia reports used/total; apple reports in-use.
  const memUsed = gpu.memory_used_bytes ?? gpu.memory_in_use_bytes;
  if (memUsed != null) {
    tiles.push(
      <Metric
        key="vram"
        label="GPU memory"
        value={
          gpu.memory_total_bytes != null
            ? `${formatBytes(memUsed)} / ${formatBytes(gpu.memory_total_bytes)}`
            : formatBytes(memUsed)
        }
      />,
    );
  }

  if (showTemp && gpu.temperature_c != null) {
    tiles.push(<Metric key="temp" label="GPU temperature" value={`${Math.round(gpu.temperature_c)}°C`} />);
  }

  if (tiles.length === 0) return null;
  return (
    <div>
      <p className="mb-1.5 text-sm font-medium">
        GPU{gpu.vendor ? ` · ${gpu.vendor}` : ""}
      </p>
      <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">{tiles}</div>
    </div>
  );
}

export function HardwareStatus() {
  const { data, isLoading, isError } = useHardware();

  return (
    <Card data-testid="hardware-status">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Cpu className="size-4" aria-hidden="true" />
          Hardware
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        {isLoading && <p className="text-sm text-muted-foreground">Loading hardware status…</p>}
        {isError && !data && (
          <p className="text-sm text-muted-foreground">Hardware status unavailable.</p>
        )}

        {data && (
          <>
            {/* In use */}
            <div>
              <p className="mb-1.5 text-sm font-medium">In use</p>
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm">{data.accelerator.active_label}</span>
                <Badge variant={data.accelerator.using_gpu ? "default" : "secondary"}>
                  {data.accelerator.using_gpu ? (
                    <>
                      <Zap className="size-3" aria-hidden="true" />
                      GPU
                    </>
                  ) : (
                    "CPU"
                  )}
                </Badge>
              </div>
            </div>

            {/* Available providers */}
            <div>
              <p className="mb-1.5 text-sm font-medium">Available providers</p>
              <ul className="space-y-1">
                {data.accelerator.available.map((p) => {
                  const isActive = p.provider === data.accelerator.active;
                  return (
                    <li
                      key={p.provider}
                      className="flex items-center justify-between rounded-md border bg-muted/30 px-3 py-1.5 text-sm"
                    >
                      <span className="truncate">{p.label}</span>
                      <span className="flex shrink-0 items-center gap-1.5">
                        {p.accelerator && (
                          <Badge variant="outline" className="text-[10px]">
                            accelerator
                          </Badge>
                        )}
                        {isActive && (
                          <Badge variant="default" className="text-[10px]">
                            active
                          </Badge>
                        )}
                      </span>
                    </li>
                  );
                })}
              </ul>
            </div>

            {/* Live metrics */}
            <div>
              <p className="mb-1.5 text-sm font-medium">Live metrics</p>
              <div className="space-y-3">
                <SystemMetrics sys={data.metrics.system} />
                {data.metrics.gpu && (
                  <GpuMetrics
                    gpu={data.metrics.gpu}
                    showTemp={data.metrics.temperature_available}
                  />
                )}
              </div>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
