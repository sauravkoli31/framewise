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
export function Toast({
  message,
  onUndo,
  onDismiss,
  timeoutMs = 6000,
}: {
  message: string;
  onUndo?: () => void;
  onDismiss: () => void;
  timeoutMs?: number;
}) {
  // Keep the latest callbacks in refs so the toast-creating effect's closure is
  // always current without those functions being in its deps array. Updated in
  // an effect (not during render) per the react-hooks/refs rule; effects run
  // before any user interaction can invoke them.
  const onUndoRef = useRef(onUndo);
  const onDismissRef = useRef(onDismiss);
  useEffect(() => {
    onUndoRef.current = onUndo;
    onDismissRef.current = onDismiss;
  });

  // Stable boolean — used as a dep so the action button appears/disappears when
  // the caller starts/stops passing onUndo, without making the function identity
  // a dep (which would dismiss+recreate on every render).
  const hasUndo = !!onUndo;

  useEffect(() => {
    let active = true;
    const id = toast(message, {
      id: message, // stable id prevents dismiss+recreate on re-render
      duration: timeoutMs,
      action: hasUndo
        ? { label: "Undo", onClick: () => onUndoRef.current?.() }
        : undefined,
      onDismiss: () => {
        if (active) onDismissRef.current();
      },
      onAutoClose: () => {
        if (active) onDismissRef.current();
      },
    });
    return () => {
      active = false;
      toast.dismiss(id);
    };
    // Re-fire when the message, duration, or presence of an undo action changes.
    // onUndo/onDismiss identity is intentionally excluded — latest refs are used.
  }, [message, timeoutMs, hasUndo]);

  return null;
}
