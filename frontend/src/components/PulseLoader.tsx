/** Animated heart-rate ECG pulse loader matching Offbeat's heartbeat mark. */
export function PulseLoader({ label, compact = false }: { label?: string; compact?: boolean }) {
  return (
    <div className={`pulse-loader${compact ? " is-compact" : ""}`} role="status" aria-live="polite">
      <svg className="pulse-svg" viewBox="0 0 180 40" aria-hidden="true">
        <path
          className="pulse-track"
          d="M4 22 H46 L54 22 L60 15 L66 22 H74 L81 6 L90 34 L98 11 L104 22 H114 L120 17 L126 22 H176"
        />
        <path
          className="pulse-line"
          pathLength={100}
          d="M4 22 H46 L54 22 L60 15 L66 22 H74 L81 6 L90 34 L98 11 L104 22 H114 L120 17 L126 22 H176"
        />
      </svg>
      {label && <span className="pulse-label mono">{label}</span>}
    </div>
  );
}
