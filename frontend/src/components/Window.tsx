import type { ReactNode } from "react";
import { useReveal } from "../hooks";

/** A macOS-style window: traffic lights, a title bar, and a body. */
export function Window({ title, left, right, className = "", children }: {
  title: ReactNode;
  left?: ReactNode;
  right?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  const ref = useReveal<HTMLDivElement>();
  return (
    <div ref={ref} className={`window reveal ${className}`}>
      <div className="titlebar">
        <span className="lights" aria-hidden="true"><i /><i /><i /></span>
        {left}
        <span className="title mono">{title}</span>
        <span className="titlebar-spacer" />
        {right}
      </div>
      {children}
    </div>
  );
}

export function Chevron({ dir }: { dir: "left" | "right" }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true">
      <path d={dir === "left" ? "M10 3 5 8l5 5" : "m6 3 5 5-5 5"} />
    </svg>
  );
}

export function Mark() {
  return (
    <svg className="mark" viewBox="0 0 24 24" aria-hidden="true">
      <rect width="24" height="24" rx="6" />
      <path d="M4 13h3.5l2-5 3 9 2-6 1.5 2H20" />
    </svg>
  );
}
