import { useEffect, useRef } from "react";
import { toast } from "sonner";

/**
 * Sonner bridge that keeps the same props as the old bespoke Toast so no
 * caller needs changing.
 *
 * Effect-dep strategy: we key the sonner toast on `message` (via `id:
 * message`) so re-renders caused by Review.tsx rebuilding its inline
 * `onUndo`/`onDismiss` closures each render merely call `toast()` with the
 * same id — sonner updates in place instead of dismisse+recreate. The latest
 * closure refs are held in refs so the effect only re-fires (creates a new
 * toast) when the actual message string changes.
 */
export function Toast({ message, onUndo, onDismiss, timeoutMs = 6000 }: {
  message: string; onUndo?: () => void; onDismiss: () => void; timeoutMs?: number;
}) {
  // Keep the latest callbacks in refs so the effect closure is always current
  // without those functions being in the deps array.
  const onUndoRef = useRef(onUndo);
  const onDismissRef = useRef(onDismiss);
  onUndoRef.current = onUndo;
  onDismissRef.current = onDismiss;

  useEffect(() => {
    const id = toast(message, {
      id: message, // stable id prevents dismiss+recreate on re-render
      duration: timeoutMs,
      action: onUndoRef.current
        ? { label: "Undo", onClick: () => onUndoRef.current?.() }
        : undefined,
      onDismiss: () => onDismissRef.current(),
      onAutoClose: () => onDismissRef.current(),
    });
    return () => { toast.dismiss(id); };
  // Re-fire only when the message or duration changes (new toast event).
  // onUndo/onDismiss are intentionally excluded — they're read via refs so
  // their identity churn in Review.tsx doesn't dismiss+recreate the toast.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [message, timeoutMs]);

  return null;
}
