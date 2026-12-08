import { useReveal, useSummarize } from "../hooks";

export function SummaryCard({ mlAvailable, days, hasAnyData }: {
  mlAvailable: boolean;
  days: number;
  hasAnyData: boolean;
}) {
  const ref = useReveal<HTMLElement>();
  const { state, generate } = useSummarize();
  const sumDays = Math.min(days, 30);
  const running = !!state?.running;
  const available = state ? state.ml_available : mlAvailable;

  return (
    <article ref={ref} className="card wide reveal summary-card">
      <div className="summary-head">
        <div>
          <div className="label">Written summary (local AI)</div>
          <p className="summary-sub">
            {available
              ? `Runs locally on your Mac with ${state?.model ?? "Qwen/Qwen2.5-1.5B-Instruct"}. Nothing leaves your machine.`
              : "Generate short coaching notes from your recent trends using a local Hugging Face model."}
          </p>
        </div>
        {available && (
          <button
            type="button"
            className="btn-primary"
            disabled={running || !hasAnyData}
            onClick={() => generate(sumDays)}
          >
            {running ? "Generating…" : `Summarize last ${sumDays} days`}
          </button>
        )}
      </div>

      {!available && (
        <div className="ml-setup" role="note">
          <p>
            The <span className="mono">ml</span> extra isn't installed in this environment. Install it once to enable local summaries:
          </p>
          <pre className="cmd-box mono">uv sync --extra ml</pre>
        </div>
      )}

      {running && (
        <div className="summary-progress mono" role="status" aria-live="polite">
          <span className="sync-dot" aria-hidden="true" />
          <span>{state?.message ?? "Running local model…"}</span>
        </div>
      )}

      {state?.error && !running && (
        <div className="inline-error" role="alert">{state.error}</div>
      )}

      {state?.text && !running && (
        <div className="summary-output" role="region" aria-label="Generated summary">
          <pre className="summary-text">{state.text}</pre>
          <div className="summary-meta mono">
            {state.days} days analyzed · {state.model}
          </div>
        </div>
      )}
    </article>
  );
}
