export function Toast({ message, onUndo, onDismiss }: {
  message: string; onUndo?: () => void; onDismiss: () => void;
}) {
  return (
    <div role="status"
      className="fixed bottom-4 left-1/2 -translate-x-1/2 z-50 flex items-center gap-3
                 bg-surface border border-white/15 rounded-lg px-4 py-2 text-sm shadow-lg">
      <span>{message}</span>
      {onUndo && (
        <button type="button" onClick={onUndo} className="text-accent font-medium">Undo</button>
      )}
      <button type="button" onClick={onDismiss} aria-label="Dismiss" className="opacity-50 hover:opacity-100">✕</button>
    </div>
  );
}
