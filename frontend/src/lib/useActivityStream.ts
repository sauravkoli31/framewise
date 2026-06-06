import { useEffect, useRef, useState } from "react";
import type { ActivitySnapshot, JobRow, LogLine } from "./api/models";
import { fetchActivity } from "./api/client";

const LOG_CAP = 500;

export interface ActivityState {
  totals: ActivitySnapshot["totals"];
  running: JobRow[];
  recent: JobRow[];
  logs: LogLine[];        // accumulated, newest last, capped
  connected: boolean;
}

const EMPTY: ActivityState = {
  totals: { queued: 0, running: 0, done: 0, failed: 0 },
  running: [], recent: [], logs: [], connected: false,
};

export function useActivityStream(): ActivityState {
  const [state, setState] = useState<ActivityState>(EMPTY);
  const lastId = useRef(0);

  useEffect(() => {
    let es: EventSource | null = null;
    let poll: ReturnType<typeof setInterval> | null = null;
    let cancelled = false;

    function apply(snap: ActivitySnapshot, connected: boolean) {
      lastId.current = Math.max(lastId.current, snap.last_log_id);
      setState((prev) => ({
        totals: snap.totals, running: snap.running, recent: snap.recent,
        connected,
        logs: snap.logs.length ? [...prev.logs, ...snap.logs].slice(-LOG_CAP) : prev.logs,
      }));
    }

    function startPolling() {
      if (poll) return;
      const tick = () => { void fetchActivity(lastId.current).then((s) => !cancelled && apply(s, false)); };
      tick();
      poll = setInterval(tick, 2000);
    }

    if (typeof EventSource !== "undefined") {
      es = new EventSource("/api/activity/stream");
      es.onmessage = (e) => { if (!cancelled) apply(JSON.parse(e.data) as ActivitySnapshot, true); };
      es.onerror = () => { es?.close(); es = null; if (!cancelled) startPolling(); };
    } else {
      startPolling();
    }

    return () => {
      cancelled = true;
      es?.close();
      if (poll) clearInterval(poll);
    };
  }, []);

  return state;
}
