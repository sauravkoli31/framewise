import { useEffect, useRef, useState } from "react";
import { useJobsSummary } from "../hooks/queries/jobs";
import { fetchActivity } from "./api/client";
import type { ActivitySnapshot, JobRow, LogLine } from "./api/models";

const LOG_CAP = 500;

export interface ActivityState {
  totals: ActivitySnapshot["totals"];
  running: JobRow[];
  recent: JobRow[];
  logs: LogLine[]; // accumulated, newest last, capped
  connected: boolean;
}

const EMPTY: ActivityState = {
  totals: { queued: 0, running: 0, done: 0, failed: 0 },
  running: [],
  recent: [],
  logs: [],
  connected: false,
};

/**
 * Gated activity feed.
 *
 * `useJobsSummary()` (3s poll) is the gate: active = running + queued > 0.
 * - While active, open an `EventSource` to `/api/activity/stream` and apply
 *   each pushed (raw `ActivitySnapshot`) frame; `connected` is true.
 * - While idle, the stream is closed; we fetch a single `/api/activity`
 *   one-shot so the page still shows the last state; `connected` is false.
 *
 * Return shape is unchanged (`{ totals, running, recent, logs, connected }`).
 */
export function useActivityStream(): ActivityState {
  const summary = useJobsSummary();
  const totals = summary.data?.totals;
  // Don't act on the gate until the summary has resolved, so we never flash an
  // idle one-shot before we know whether processing is actually active.
  const ready = !!totals;
  const active = ready && totals.running + totals.queued > 0;

  const [state, setState] = useState<ActivityState>(EMPTY);
  const lastId = useRef(0);

  useEffect(() => {
    if (!ready) return;

    let es: EventSource | null = null;
    let cancelled = false;

    function apply(snap: ActivitySnapshot, connected: boolean) {
      lastId.current = Math.max(lastId.current, snap.last_log_id);
      setState((prev) => ({
        totals: snap.totals,
        running: snap.running,
        recent: snap.recent,
        connected,
        logs: snap.logs.length
          ? [...prev.logs, ...snap.logs].slice(-LOG_CAP)
          : prev.logs,
      }));
    }

    // A rejected one-shot fetch (network drop, non-2xx, malformed JSON) just
    // means we stay in the last-known state and report disconnected; it must
    // never surface as an unhandled promise rejection from an idle/reconnect
    // poll.
    function onFetchError() {
      if (!cancelled) setState((prev) => ({ ...prev, connected: false }));
    }

    if (!active) {
      // Idle: ensure the stream is closed and capture the last state once.
      setState((prev) => ({ ...prev, connected: false }));
      void fetchActivity(lastId.current)
        .then((s) => !cancelled && apply(s, false))
        .catch(onFetchError);
      return () => {
        cancelled = true;
      };
    }

    if (typeof EventSource !== "undefined") {
      es = new EventSource("/api/activity/stream");
      es.onmessage = (e) => {
        if (!cancelled) apply(JSON.parse(e.data) as ActivitySnapshot, true);
      };
      es.onerror = () => {
        es?.close();
        es = null;
        if (!cancelled) {
          setState((prev) => ({ ...prev, connected: false }));
          void fetchActivity(lastId.current)
            .then((s) => !cancelled && apply(s, false))
            .catch(onFetchError);
        }
      };
    } else {
      void fetchActivity(lastId.current)
        .then((s) => !cancelled && apply(s, false))
        .catch(onFetchError);
    }

    return () => {
      cancelled = true;
      // Detach handlers before closing: `close()` stops future delivery, but
      // an event already in flight at the moment of unmount could still
      // invoke a stale handler afterward (e.g. in a test environment whose
      // globals are about to be torn down). Nulling them out first is a
      // no-op in normal browser usage and just adds a belt-and-suspenders
      // guard against that.
      if (es) {
        es.onmessage = null;
        es.onerror = null;
        es.close();
      }
    };
  }, [active, ready]);

  return state;
}
