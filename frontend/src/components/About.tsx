import type { ReactNode } from "react";
import { useReveal } from "../hooks";

function Item({ q, children }: { q: string; children: ReactNode }) {
  const ref = useReveal<HTMLDetailsElement>();
  return (
    <details ref={ref} className="reveal">
      <summary>{q}<i className="pm" aria-hidden="true" /></summary>
      <p>{children}</p>
    </details>
  );
}

export function About({ db }: { db: string | null }) {
  return (
    <section id="about" className="wrap section about">
      <h2>How the numbers work</h2>
      <div className="faq">
        <Item q="Are these WHOOP's scores?">
          No. WHOOP computes its official scores on its servers. Offbeat works them out on this Mac from the strap's
          raw per-second records, using formulas the wearable5.0 project fitted against WHOOP's numbers for one
          wearer. Expect them to be close, not identical.
        </Item>
        <Item q="How is recovery calculated?">
          Last night's HRV against your own baseline, plus sleep performance and resting heart rate. The baseline
          starts from a population average and moves toward your own as nights accumulate, so recovery needs about a
          week of nights to settle.
        </Item>
        <Item q="What is HRV here?">
          RMSSD of the strap's beat-to-beat intervals in five-minute windows across your main sleep, with artifacts
          filtered out. The nightly value is the median window.
        </Item>
        <Item q="Why does strain read low after lifting?">
          Strain here counts weighted minutes with heart rate above 94 bpm. Weight training raises heart rate less
          than cardio does, so those days read lower than they felt.
        </Item>
        <Item q="What happens to my WHOOP export?">
          Drop it on <a href="#data">Import WHOOP export</a> (or run <span className="mono">uv run offbeat import
          my_whoop_data.zip</span>) and its history goes into the same database. Nights the strap didn't record show WHOOP's own scores, marked “WHOOP export”. Those
          nights also count toward your recovery baseline, so recovery from the strap is meaningful from the first
          night. WHOOP's resting heart rate reads about 4–5 bpm higher than the strap's, so expect a small step in
          that chart where one source hands over to the other.
        </Item>
        <Item q="Where is my data?">
          In a SQLite database on this Mac: <span className="mono">{db ?? "~/Library/Application Support/offbeat/offbeat.db"}</span>.
          This page is served from your own machine and makes no requests anywhere else.
        </Item>
      </div>
    </section>
  );
}

export function Footer() {
  return (
    <footer className="site-footer">
      <div className="wrap">
        <p className="footer-line">Your strap. Your Mac.<br />No subscription.</p>
        <p className="footer-small">
          Unofficial and not affiliated with WHOOP, Inc. Not a medical device. The scores are estimates.
        </p>
      </div>
    </footer>
  );
}

export function Toast({ title, body, link, onClose }: {
  title: string;
  body: string;
  link?: { href: string; text: string };
  onClose: () => void;
}) {
  return (
    <div className="toast" role="status" aria-live="polite">
      <div className="toast-head">
        <strong>{title}</strong>
        <button type="button" className="icon-btn" aria-label="Dismiss" onClick={onClose}>
          <svg viewBox="0 0 16 16" aria-hidden="true"><path d="m4 4 8 8M12 4l-8 8" /></svg>
        </button>
      </div>
      {body && <pre>{body}</pre>}
      {link && <a className="toast-link" href={link.href} onClick={onClose}>{link.text} →</a>}
    </div>
  );
}
