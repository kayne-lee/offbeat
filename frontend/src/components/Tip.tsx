/** Hover label, positioned in the chart's own pixel space. */
export function Tip({ x, y, width, children }: { x: number; y: number; width: number; children: string }) {
  // keep it on screen near the edges
  const shift = x < 70 ? "0%" : x > width - 70 ? "-100%" : "-50%";
  return (
    <div className="tip mono" style={{ left: x, top: y, transform: `translate(${shift}, calc(-100% - 12px))` }}>
      {children}
    </div>
  );
}
