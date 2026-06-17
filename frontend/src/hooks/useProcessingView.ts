import { useCallback, useState } from "react";

export type ProcessingView = "list" | "grid";

const KEY = "framewise.processing.view";

function read(): ProcessingView {
  if (typeof window === "undefined") return "list";
  try {
    return window.localStorage.getItem(KEY) === "grid" ? "grid" : "list";
  } catch {
    return "list";
  }
}

/** View preference for the Processing page, persisted per browser. */
export function useProcessingView(): [
  ProcessingView,
  (v: ProcessingView) => void,
] {
  const [view, setViewState] = useState<ProcessingView>(read);
  const setView = useCallback((v: ProcessingView) => {
    setViewState(v);
    try {
      window.localStorage.setItem(KEY, v);
    } catch {
      /* ignore quota / disabled storage */
    }
  }, []);
  return [view, setView];
}
