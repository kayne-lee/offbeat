import { useLayoutEffect, useRef, useState } from "react";

const EDGE_PAD = 4;

/** Hover label, positioned in the chart's own pixel space and clamped so it never clips. */
export function Tip({ x, y, width, children }: { x: number; y: number; width: number; children: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [tipW, setTipW] = useState(0);

  useLayoutEffect(() => {
    const w = ref.current?.offsetWidth ?? 0;
    if (w !== tipW) setTipW(w);
  }, [children, tipW]);

  const left = tipW > 0
    ? Math.max(EDGE_PAD, Math.min(x - tipW / 2, Math.max(EDGE_PAD, width - tipW - EDGE_PAD)))
    : x;
  const transform = tipW > 0 ? "translateY(calc(-100% - 12px))" : "translate(-50%, calc(-100% - 12px))";

  return (
    <div ref={ref} className="tip mono" style={{ left, top: y, transform }}>
      {children}
    </div>
  );
}
