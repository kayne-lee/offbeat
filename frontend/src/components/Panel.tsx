import type { ReactNode } from "react";

/** A web-native surface panel with a clean header row and body. */
export function Panel({ title, subtitle, left, right, className = "", children }: {
  title: ReactNode;
  subtitle?: ReactNode;
  left?: ReactNode;
  right?: ReactNode;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={`panel${className ? ` ${className}` : ""}`}>
      <div className="panel-head">
        {left}
        <div className="panel-heading">
          <span className="panel-title">{title}</span>
          {subtitle && <span className="panel-sub">{subtitle}</span>}
        </div>
        <span className="panel-spacer" />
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
