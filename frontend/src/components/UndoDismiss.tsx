export type DismissedWorkout = { id: string; label: string; start: string | null; end: string | null; date?: string };

/** Shown right after a workout is dismissed, so a misclick can be taken back. */
export function UndoDismiss({ item, busy, onUndo, onClose }: {
  item: DismissedWorkout | null;
  busy?: boolean;
  onUndo: () => void;
  onClose: () => void;
}) {
  if (!item) return null;
  const when = [item.date, item.start && item.end ? `${item.start}-${item.end}` : null].filter(Boolean).join(" ");
  return (
    <div className="undo-bar" role="status">
      <span>
        Dismissed <strong>{item.label}</strong>{when ? <span className="mono"> · {when}</span> : null}
      </span>
      <span className="undo-actions">
        <button type="button" className="activity-pill is-primary" disabled={busy} onClick={onUndo}>Undo</button>
        <button type="button" className="undo-close" aria-label="Close" onClick={onClose}>×</button>
      </span>
    </div>
  );
}
