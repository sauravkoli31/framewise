import { useInfiniteQuery } from "@tanstack/react-query";
import { ScanFace } from "lucide-react";
import { type FormEvent, useMemo, useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { fetchFaceDebug } from "@/lib/api/client";
import type { ConfidenceRange } from "@/lib/confidenceRange";
import { parseConfidenceRange } from "@/lib/confidenceRange";
import { artifactUrl } from "@/lib/format";
import { Panel } from "./Panel";

const DEFAULT_RANGE: ConfidenceRange = {
  min: 0.5,
  max: 0.6,
  minExclusive: false,
  maxExclusive: false,
};

function RangeRail({ range }: { range: ConfidenceRange }) {
  const left = `${range.min * 100}%`;
  const width = `${Math.max(0, range.max - range.min) * 100}%`;
  const summary = `${range.min.toFixed(3)} ${range.minExclusive ? "<" : "≤"} confidence ${range.maxExclusive ? "<" : "≤"} ${range.max.toFixed(3)}`;
  return (
    <div className="rounded-lg border border-border bg-muted/35 px-4 py-3">
      <div className="mb-2 flex items-center justify-between gap-4">
        <span className="text-meta text-foreground">{summary}</span>
        <span className="text-meta">ascending</span>
      </div>
      <div
        className="relative h-2 overflow-hidden rounded-full bg-gradient-to-r from-slate-300 via-sky-300 to-primary dark:from-slate-700 dark:via-sky-800"
        aria-hidden="true"
      >
        <div
          className="absolute inset-y-0 bg-foreground/85"
          style={{ left, width }}
        />
      </div>
      <div className="mt-1 flex justify-between text-[11px] tabular-nums text-muted-foreground">
        <span>0.000</span>
        <span>1.000</span>
      </div>
    </div>
  );
}

export function FaceDebug() {
  const [range, setRange] = useState<ConfidenceRange>(DEFAULT_RANGE);
  const [minimum, setMinimum] = useState("0.50");
  const [maximum, setMaximum] = useState("0.60");
  const [expression, setExpression] = useState("0.50 - 0.60");
  const [rangeError, setRangeError] = useState<string | null>(null);

  const query = useInfiniteQuery({
    queryKey: [
      "faces",
      "debug",
      range.min,
      range.max,
      range.minExclusive,
      range.maxExclusive,
    ],
    queryFn: ({ pageParam }) =>
      fetchFaceDebug({
        minConfidence: range.min,
        maxConfidence: range.max,
        minExclusive: range.minExclusive,
        maxExclusive: range.maxExclusive,
        cursor: pageParam,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next_cursor,
  });
  const faces = useMemo(
    () => query.data?.pages.flatMap((page) => page.items) ?? [],
    [query.data],
  );

  function applyExpression(event: FormEvent) {
    event.preventDefault();
    try {
      const parsed = parseConfidenceRange(expression);
      setRange(parsed);
      setMinimum(String(parsed.min));
      setMaximum(String(parsed.max));
      setRangeError(null);
    } catch (error) {
      setRangeError(error instanceof Error ? error.message : "Invalid range");
    }
  }

  function applyNumericRange(event: FormEvent) {
    event.preventDefault();
    const min = Number(minimum);
    const max = Number(maximum);
    if (
      !Number.isFinite(min) ||
      !Number.isFinite(max) ||
      min < 0 ||
      max > 1 ||
      min > max
    ) {
      setRangeError("Enter a confidence range between 0 and 1");
      return;
    }
    const next = { min, max, minExclusive: false, maxExclusive: false };
    setRange(next);
    setExpression(`${min} - ${max}`);
    setRangeError(null);
  }

  return (
    <div data-testid="face-debug">
      <Panel label="Debug tools" title="Face confidence inspector">
        <div className="space-y-5">
          <div className="flex gap-3 text-sm text-muted-foreground">
            <ScanFace
              className="mt-0.5 size-5 shrink-0 text-primary"
              aria-hidden="true"
            />
            <p>
              Inspect detector output from active videos. Results use the stored
              detection score and are always ordered from lowest to highest.
            </p>
          </div>

          <RangeRail range={range} />

          <form
            onSubmit={applyNumericRange}
            className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end"
          >
            <label
              htmlFor="minimum-confidence"
              className="grid gap-1.5 text-sm font-medium"
            >
              Minimum
              <Input
                id="minimum-confidence"
                type="number"
                min="0"
                max="1"
                step="0.01"
                value={minimum}
                onChange={(event) => setMinimum(event.target.value)}
              />
            </label>
            <label
              htmlFor="maximum-confidence"
              className="grid gap-1.5 text-sm font-medium"
            >
              Maximum
              <Input
                id="maximum-confidence"
                type="number"
                min="0"
                max="1"
                step="0.01"
                value={maximum}
                onChange={(event) => setMaximum(event.target.value)}
              />
            </label>
            <Button type="submit" variant="outline">
              Apply values
            </Button>
          </form>

          <form onSubmit={applyExpression} className="space-y-1.5">
            <label
              htmlFor="confidence-expression"
              className="text-sm font-medium"
            >
              Confidence range expression
            </label>
            <div className="flex gap-2">
              <Input
                id="confidence-expression"
                value={expression}
                onChange={(event) => setExpression(event.target.value)}
                placeholder="0.50 - 0.70, >=0.90, or <0.60"
                aria-describedby="confidence-expression-help confidence-expression-error"
              />
              <Button type="submit">Apply range</Button>
            </div>
            <p id="confidence-expression-help" className="text-meta">
              Examples: 0.50 - 0.70, &gt;=0.90, or &lt;0.60
            </p>
            {rangeError && (
              <p
                id="confidence-expression-error"
                role="alert"
                className="text-sm text-destructive"
              >
                {rangeError}
              </p>
            )}
          </form>

          <div className="flex items-baseline justify-between border-t border-border pt-4">
            <h2 className="font-display text-lg font-bold">Detected faces</h2>
            <span className="text-meta">
              {faces.length.toLocaleString()} loaded
            </span>
          </div>

          {query.isLoading ? (
            <p className="py-10 text-center text-sm text-muted-foreground">
              Loading faces…
            </p>
          ) : query.isError ? (
            <p
              role="alert"
              className="py-10 text-center text-sm text-destructive"
            >
              Could not load faces. Check the range and try again.
            </p>
          ) : faces.length === 0 ? (
            <p className="rounded-lg border border-dashed border-border py-10 text-center text-sm text-muted-foreground">
              No faces in this confidence range.
            </p>
          ) : (
            <div
              data-testid="face-debug-grid"
              className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4"
            >
              {faces.map((face) => (
                <article
                  key={face.id}
                  className="overflow-hidden rounded-lg border border-border bg-card shadow-sm"
                >
                  <img
                    src={artifactUrl("crops", face.crop_sha) ?? ""}
                    alt={`Detected face ${face.id}`}
                    loading="lazy"
                    className="aspect-square w-full bg-muted object-cover"
                  />
                  <div className="space-y-0.5 border-t border-border px-2.5 py-2">
                    <p className="font-display text-sm font-bold tabular-nums">
                      {face.det_score.toFixed(6)}
                    </p>
                    <p className="text-meta">Face #{face.id}</p>
                  </div>
                </article>
              ))}
            </div>
          )}

          {query.hasNextPage && (
            <Button
              type="button"
              variant="outline"
              className="w-full"
              disabled={query.isFetchingNextPage}
              onClick={() => void query.fetchNextPage()}
            >
              {query.isFetchingNextPage ? "Loading more…" : "Load more faces"}
            </Button>
          )}
        </div>
      </Panel>
    </div>
  );
}
