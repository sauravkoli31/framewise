import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { fetchProgress } from "../../lib/api/client";
import type { ProgressSnapshot } from "../../lib/api/models";
import { useJobsSummary } from "./jobs";

export const progressKeys = { snapshot: ["system", "progress"] as const };

/**
 * Gated progress feed for the Processing page.
 *
 * - A cheap one-shot `fetchProgress()` query supplies the initial / idle
 *   snapshot. It has NO `refetchInterval` — we never poll progress directly.
 * - `useJobsSummary()` (3s poll) is the "is anything processing" gate:
 *   active = running + queued > 0.
 * - While active, we open an `EventSource` to `/api/progress/stream` and feed
 *   each pushed (raw, un-enveloped `ProgressSnapshot`) frame into local state.
 * - When activity stops, we close the stream and refetch the one-shot ONCE to
 *   capture the final "all done" snapshot.
 *
 * `data = streamed ?? oneshot` so the page shows pushed frames while live and
 * the last fetched snapshot when idle. `active` is exposed so app-wide live
 * identity consumers share the same processing gate and EventSource.
 */
export function useProgressStream() {
  const summary = useJobsSummary();
  const totals = summary.data?.totals;
  const active = !!totals && totals.running + totals.queued > 0;

  const oneshot = useQuery({
    queryKey: progressKeys.snapshot,
    queryFn: fetchProgress,
  });
  const qc = useQueryClient();

  const [streamed, setStreamed] = useState<ProgressSnapshot | null>(null);
  const prevActive = useRef(active);

  useEffect(() => {
    // Idle → close any stream and, on the active→idle edge, refetch the
    // one-shot once so the page settles on the final snapshot.
    if (!active) {
      if (prevActive.current) {
        setStreamed(null);
        void qc.invalidateQueries({ queryKey: progressKeys.snapshot });
      }
      prevActive.current = active;
      return;
    }
    prevActive.current = active;

    if (typeof EventSource === "undefined") return;

    const es = new EventSource("/api/progress/stream");
    es.onmessage = (e) => {
      try {
        setStreamed(JSON.parse(e.data) as ProgressSnapshot);
      } catch {
        /* ignore malformed frame */
      }
    };

    return () => es.close();
  }, [active, qc]);

  return {
    active,
    data: streamed ?? oneshot.data,
    isLoading: oneshot.isLoading && !streamed,
  };
}
