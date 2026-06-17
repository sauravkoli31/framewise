import { useState } from "react";
import { FilterMenu } from "./FilterMenu";

type Unit = "MB" | "GB";
const FACTOR: Record<Unit, number> = { MB: 1_000_000, GB: 1_000_000_000 };

/** bytes → a human value string in the given unit (rounded to 2dp, trimmed). */
function bytesToUnit(bytes: number | undefined, unit: Unit): string {
  if (bytes == null) return "";
  const v = bytes / FACTOR[unit];
  return String(Number(v.toFixed(2)));
}

/** human value string + unit → bytes (undefined when blank/invalid). */
function unitToBytes(value: string, unit: Unit): number | undefined {
  const n = Number(value);
  if (value.trim() === "" || !Number.isFinite(n) || n < 0) return undefined;
  return Math.round(n * FACTOR[unit]);
}

/**
 * Min/Max size inputs in human units (MB/GB) → `size_min` / `size_max` (bytes).
 * A shared unit toggle applies to both inputs. Emits on every valid edit.
 */
export function SizeFilter({
  sizeMin,
  sizeMax,
  onChange,
}: {
  sizeMin?: number;
  sizeMax?: number;
  onChange: (next: { size_min?: number; size_max?: number }) => void;
}) {
  const [unit, setUnit] = useState<Unit>("MB");
  const [minStr, setMinStr] = useState(() => bytesToUnit(sizeMin, "MB"));
  const [maxStr, setMaxStr] = useState(() => bytesToUnit(sizeMax, "MB"));

  // Keep the text fields in sync when the canonical bytes or unit change
  // externally (URL navigation, clear-all, unit toggle) — render-phase
  // adjustment, not an effect.
  const [prevSync, setPrevSync] = useState({ sizeMin, sizeMax, unit });
  if (
    prevSync.sizeMin !== sizeMin ||
    prevSync.sizeMax !== sizeMax ||
    prevSync.unit !== unit
  ) {
    setPrevSync({ sizeMin, sizeMax, unit });
    setMinStr(bytesToUnit(sizeMin, unit));
    setMaxStr(bytesToUnit(sizeMax, unit));
  }

  function emit(nextMin: string, nextMax: string) {
    onChange({
      size_min: unitToBytes(nextMin, unit),
      size_max: unitToBytes(nextMax, unit),
    });
  }

  const active = sizeMin != null || sizeMax != null;

  return (
    <FilterMenu label="Size" testid="size-filter" badge={active}>
      <div className="space-y-2 w-48">
        <div className="flex items-center justify-end">
          <div className="inline-flex rounded-md overflow-hidden ring-1 ring-border text-[13px]">
            {(["MB", "GB"] as Unit[]).map((u) => (
              <button
                key={u}
                type="button"
                aria-pressed={unit === u}
                onClick={() => setUnit(u)}
                className={`px-2 py-0.5 ${unit === u ? "bg-primary text-primary-foreground" : "opacity-70"}`}
              >
                {u}
              </button>
            ))}
          </div>
        </div>
        <label className="flex items-center gap-2 text-sm">
          <span className="w-8 opacity-60">Min</span>
          <input
            type="number"
            min={0}
            inputMode="decimal"
            aria-label={`Minimum size (${unit})`}
            value={minStr}
            onChange={(e) => {
              setMinStr(e.target.value);
              emit(e.target.value, maxStr);
            }}
            className="flex-1 w-0 bg-background rounded-md px-2 py-1 ring-1 ring-border focus:ring-ring outline-hidden"
          />
        </label>
        <label className="flex items-center gap-2 text-sm">
          <span className="w-8 opacity-60">Max</span>
          <input
            type="number"
            min={0}
            inputMode="decimal"
            aria-label={`Maximum size (${unit})`}
            value={maxStr}
            onChange={(e) => {
              setMaxStr(e.target.value);
              emit(minStr, e.target.value);
            }}
            className="flex-1 w-0 bg-background rounded-md px-2 py-1 ring-1 ring-border focus:ring-ring outline-hidden"
          />
        </label>
        {active && (
          <button
            type="button"
            onClick={() => {
              setMinStr("");
              setMaxStr("");
              onChange({ size_min: undefined, size_max: undefined });
            }}
            className="text-[13px] opacity-60 hover:opacity-100"
          >
            Clear
          </button>
        )}
      </div>
    </FilterMenu>
  );
}
