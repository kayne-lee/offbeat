import { useEffect, useId, useRef, useState, type DragEvent, type FormEvent } from "react";
import { api, type ImportResult, type Info, type RecoveryModelInfo, type StravaStatus } from "../api";
import { addDays, fmtBytes, fmtDate, isNum, isoDate } from "../format";
import { useElapsed, useSummaryJob } from "../hooks";
import { IS_STATIC_DEMO } from "../staticDemo";
import { RANGES } from "./Trends";
import { Panel } from "./Panel";

const rangeName = (n: number) => (n === 365 ? "1 year" : `${n} days`);

/** Drag-and-drop (or pick) the my_whoop_data_*.zip WHOOP emailed, and upload it to this Mac's server. */
export function ImportDrop({ demo, maxUpload, onImported, compact }: {
  demo: boolean;
  maxUpload: number | undefined;
  onImported: (r: ImportResult) => void;
  compact?: boolean;
}) {
  const hintId = useId();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);

  const send = async (file: File | undefined) => {
    if (!file) return;
    setError(null);
    setResult(null);
    if (!file.name.toLowerCase().endsWith(".zip")) {
      setError(`${file.name} isn't a .zip. Choose the my_whoop_data_….zip file WHOOP emailed you.`);
      return;
    }
    if (maxUpload && file.size > maxUpload) {
      setError(`${file.name} is ${fmtBytes(file.size)}; a WHOOP export is much smaller (limit ${fmtBytes(maxUpload)}).`);
      return;
    }
    setBusy(`Importing ${file.name}…`);
    try {
      const r = await api.uploadExport(file);
      setResult(r);
      onImported(r);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
      if (input.current) input.current.value = "";
    }
  };

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    setOver(false);
    send(e.dataTransfer.files[0]);
  };

  const c = result?.counts ?? {};
  return (
    <div className="import">
      <label className={`dropzone${over ? " is-over" : ""}${busy ? " is-busy" : ""}${compact ? " compact" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver(false); }}
        onDrop={onDrop}>
        <input ref={input} type="file" accept=".zip,application/zip" className="visually-hidden"
          onChange={(e) => send(e.target.files?.[0])} disabled={!!busy} aria-describedby={hintId} />
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 15V4m0 0-4 4m4-4 4 4M5 14v4a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-4" /></svg>
        <span className="drop-title">{busy ?? "Drop my_whoop_data_….zip here"}</span>
        <span className="drop-sub" id={hintId}>
          {busy ? "This takes a few seconds." : <>or <u>choose the file</u>. It stays on this Mac.</>}
        </span>
      </label>
      {error && <p className="error-text small" role="alert">{error}</p>}
      {result && (
        <div className="notice notice-ok" role="status">
          <strong>{result.saved ? "Imported." : "Demo mode: checked the export, saved nothing."}</strong>
          <p className="small">
            {(c.cycles ?? 0).toLocaleString()} days
            {result.first && result.last ? ` (${fmtDate(result.first, { month: "short", day: "numeric", year: "numeric" })} - ${fmtDate(result.last, { month: "short", day: "numeric", year: "numeric" })})` : ""}
            , {(c.sleeps ?? 0).toLocaleString()} sleeps, {(c.workouts ?? 0).toLocaleString()} workouts,{" "}
            {(c.journal ?? 0).toLocaleString()} journal answers.
            {result.saved && " Nights the strap has no record of now show WHOOP's own scores, and they count toward your recovery baseline."}
          </p>
        </div>
      )}
      {demo && !result && <p className="muted small">Demo mode: an export you drop here is checked but not saved.</p>}
    </div>
  );
}

function ExportPanel({ demo }: { demo: boolean }) {
  const today = isoDate(new Date());
  const [start, setStart] = useState(addDays(today, -29));
  const [end, setEnd] = useState(today);
  const bad = !start || !end || start > end;
  const days = bad ? 0 : Math.round((new Date(end).getTime() - new Date(start).getTime()) / 86400000) + 1;
  const tooLong = days > 400;
  const preset = (n: number) => { setEnd(today); setStart(addDays(today, -(n - 1))); };
  const active = end === today ? RANGES.find((n) => addDays(today, -(n - 1)) === start) : undefined;
  return (
    <Panel title="Export" className="tool">
      <div className="tool-body">
        <p className="tool-lede">The same <span className="mono">daily.csv</span> and <span className="mono">seconds.csv</span> as
          <span className="mono"> offbeat export</span>, for pandas, a spreadsheet or Hugging Face datasets.</p>
        <div className="segmented small-seg" role="group" aria-label="Quick ranges">
          {RANGES.map((n) => (
            <button key={n} type="button" aria-pressed={active === n} onClick={() => preset(n)}>{rangeName(n)}</button>
          ))}
        </div>
        <div className="date-row">
          <label className="field">
            <span className="label">From</span>
            <input type="date" value={start} max={end || today} onChange={(e) => setStart(e.target.value)} />
          </label>
          <label className="field">
            <span className="label">To</span>
            <input type="date" value={end} min={start} max={today} onChange={(e) => setEnd(e.target.value)} />
          </label>
        </div>
        {(bad || tooLong) && <p className="error-text small" role="alert">{bad ? "Pick a start date before the end date." : "Pick at most 400 days."}</p>}
        <div className="actions">
          <a className={`btn btn-dark${IS_STATIC_DEMO || bad || tooLong ? " is-disabled" : ""}`} aria-disabled={IS_STATIC_DEMO || bad || tooLong}
            href={IS_STATIC_DEMO || bad || tooLong ? undefined : api.exportUrl("daily", start, end)}
            download={IS_STATIC_DEMO || bad || tooLong ? undefined : true}>
            Download daily.csv
          </a>
          <a className={`btn btn-ghost${IS_STATIC_DEMO || bad || tooLong ? " is-disabled" : ""}`} aria-disabled={IS_STATIC_DEMO || bad || tooLong}
            href={IS_STATIC_DEMO || bad || tooLong ? undefined : api.exportUrl("seconds", start, end)}
            download={IS_STATIC_DEMO || bad || tooLong ? undefined : true}>
            Download seconds.csv
          </a>
        </div>
        <p className="muted small">
          {IS_STATIC_DEMO ? (
            <>CSV export runs locally via <span className="mono">offbeat web</span> or <span className="mono">offbeat export</span>.</>
          ) : (
            <>
              {days > 0 && !tooLong ? `${days} ${days === 1 ? "day" : "days"}. ` : ""}
              seconds.csv has a row per second the strap recorded (about 86,000 a day), so long ranges are large.
              {demo && " Demo mode: files are made-up data and named offbeat-demo-…"}
            </>
          )}
        </p>
      </div>
    </Panel>
  );
}

function SummaryPanel({ demo }: { demo: boolean }) {
  const { job, error, start } = useSummaryJob();
  const [days, setDays] = useState(14);
  const elapsed = useElapsed(job?.started_at, !!job?.running);
  const opts = [7, 14, 30];
  return (
    <Panel title="Written summary" className="tool">
      <div className="tool-body">
        <p className="tool-lede">A few plain sentences about your recent nights from a small Hugging Face model that runs on
          this Mac. Nothing is uploaded.</p>
        {job && !job.available ? (
          <div className="notice">
            <strong>Needs the ml extra.</strong>
            <p className="small">Stop the dashboard, install the extra, then start it again:</p>
            <pre className="cmd">pip install 'offbeat[ml]'{"\n"}offbeat web</pre>
            <p className="small muted">It installs PyTorch and Transformers (a few GB). The model downloads the first time you use it.</p>
          </div>
        ) : (
          <>
            <div className="row-wrap">
              <div className="segmented small-seg" role="radiogroup" aria-label="Days to summarize">
                {opts.map((n) => (
                  <button key={n} type="button" role="radio" aria-checked={days === n} onClick={() => setDays(n)}
                    disabled={!!job?.running}>{n} days</button>
                ))}
              </div>
              <button type="button" className="btn btn-dark" onClick={() => start(days)} disabled={!job || job.running}>
                {job?.running ? "Writing…" : job?.text ? "Write again" : "Write summary"}
              </button>
            </div>
            {job?.running && (
              <div className="sync-progress" aria-live="polite">
                <div className="sync-line"><span>{job.message ?? "Working"}…</span><span className="mono muted">{elapsed}s</span></div>
                <div className="bar-track indeterminate" role="progressbar" aria-label="Summary progress"><div className="bar-fill" /></div>
                <p className="muted small">Runs in the background; the rest of the dashboard keeps working.</p>
              </div>
            )}
            {(error || job?.error) && <p className="error-text small" role="alert">{error ?? job?.error}</p>}
            {job?.text && !job.running && (
              <div className="summary-text">
                {demo && <span className="source-tag mono">from demo data</span>}
                {job.text.split("\n").filter(Boolean).map((l, i) => <p key={i}>{l.replace(/^[-*•]\s*/, "")}</p>)}
                <p className="muted small mono">{job.model} · last {job.days} days</p>
              </div>
            )}
          </>
        )}
        <p className="muted small">Written by a language model from the numbers above. Not medical advice.</p>
      </div>
    </Panel>
  );
}

function StravaPanel({ demo, onChanged }: { demo: boolean; onChanged: () => void }) {
  const [status, setStatus] = useState<StravaStatus | null>(null);
  const [clientId, setClientId] = useState("");
  const [clientSecret, setClientSecret] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const load = () => {
    api.stravaStatus().then(
      (s) => {
        setStatus(s);
        if (s.client_id && !clientId) setClientId(s.client_id);
      },
      (e: Error) => setError(e.message),
    );
  };

  useEffect(() => { load(); }, [demo]);

  async function handleConnect(ev: FormEvent) {
    ev.preventDefault();
    if (!clientId.trim() || !clientSecret.trim()) return;
    setBusy("Connecting…");
    setError(null);
    setNote(null);
    try {
      const res = await api.stravaStartAuth(clientId.trim(), clientSecret.trim());
      if (res.error) throw new Error(res.error);
      window.location.assign(res.authorize_url);
    } catch (e) {
      setError((e as Error).message);
      setBusy(null);
    }
  }

  async function handlePullLabels() {
    setBusy("Syncing labels…");
    setError(null);
    setNote(null);
    try {
      const res = await api.stravaPullLabels(30);
      if (res.error) throw new Error(res.error);
      setNote(`Matched ${res.matched} workout(s) from ${res.strava_activities} Strava activities.`);
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function handleDisconnect() {
    setBusy("Disconnecting…");
    setError(null);
    setNote(null);
    try {
      const res = await api.stravaDisconnect();
      if (res.error) throw new Error(res.error);
      setStatus(res);
      setClientSecret("");
      setNote("Disconnected and removed local tokens.");
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  return (
    <Panel title="Strava (opt-in)" className="tool">
      <div className="tool-body">
        <p className="tool-lede">
          Upload strap workouts as TCX or pull activity labels using your own Strava API app. Tokens stay in local
          SQLite; nothing uploads automatically.
        </p>
        {demo ? (
          <p className="muted small">Strava integration is disabled in demo mode.</p>
        ) : status?.connected ? (
          <>
            <dl className="kv-list">
              <div><dt className="label">Account</dt><dd>{status.athlete_name ?? `Athlete #${status.athlete_id ?? "-"}`}</dd></div>
              <div><dt className="label">Client ID</dt><dd className="mono">{status.client_id ?? "-"}</dd></div>
              <div><dt className="label">Uploaded</dt><dd className="mono">{status.uploaded_count} workout{status.uploaded_count === 1 ? "" : "s"}</dd></div>
            </dl>
            <div className="actions">
              <button type="button" className="btn btn-dark" disabled={!!busy} onClick={handlePullLabels}>
                {busy === "Syncing labels…" ? busy : "Pull labels (30d)"}
              </button>
              <button type="button" className="btn btn-ghost" disabled={!!busy} onClick={handleDisconnect}>
                {busy === "Disconnecting…" ? busy : "Disconnect"}
              </button>
            </div>
          </>
        ) : (
          <form onSubmit={handleConnect} className="tool-body" style={{ padding: 0, gap: 10 }}>
            <div className="date-row">
              <label className="field">
                <span className="label">Client ID</span>
                <input type="text" value={clientId} onChange={(e) => setClientId(e.target.value)}
                  placeholder="From strava.com/settings/api" required disabled={!!busy} />
              </label>
              <label className="field">
                <span className="label">Client Secret</span>
                <input type="password" value={clientSecret} onChange={(e) => setClientSecret(e.target.value)}
                  placeholder="Stored locally only" required disabled={!!busy} />
              </label>
            </div>
            <div className="actions">
              <button type="submit" className="btn btn-dark" disabled={!!busy || !clientId.trim() || !clientSecret.trim()}>
                {busy ?? "Connect Strava"}
              </button>
            </div>
            <p className="muted small">
              Set Authorization Callback Domain to <span className="mono">127.0.0.1</span> in your Strava API app.
            </p>
          </form>
        )}
        {note && <p className="small" role="status">{note}</p>}
        {error && <p className="error-text small" role="alert">{error}</p>}
      </div>
    </Panel>
  );
}

function RecoveryModelRow({ model }: { model: RecoveryModelInfo | null }) {
  if (!model) return null;
  const personal = model.model === "personal";
  const hasMae = isNum(model.val_mae_personal) && isNum(model.val_mae_default);
  return (
    <div className="recovery-model-row">
      <div className="recovery-model-head">
        <span className={`conn${personal ? " is-ok" : ""}`}>
          <i aria-hidden="true" />
          <strong>Recovery model: {personal ? "Personal" : "Default formula"}</strong>
        </span>
        {personal && isNum(model.n_total) && (
          <span className="mono muted small">{model.n_total} nights</span>
        )}
      </div>
      <p className="muted small">
        {personal ? (
          hasMae
            ? `Held-out MAE ${model.val_mae_personal!.toFixed(1)} pts vs ${model.val_mae_default!.toFixed(1)} default.`
            : "Fitted to your imported WHOOP history."
        ) : (
          <>
            {model.reason ? `${model.reason}. ` : ""}
            Run <span className="mono">offbeat calibrate</span> after importing a WHOOP export to fit a personal model.
          </>
        )}
      </p>
    </div>
  );
}

function SettingsPanel({ info, recoveryModel, defaultDays, setDefaultDays, onSetup }: {
  info: Info | null;
  recoveryModel: RecoveryModelInfo | null;
  defaultDays: number;
  setDefaultDays: (n: number) => void;
  onSetup: () => void;
}) {
  return (
    <Panel title="Settings" className="tool">
      <div className="tool-body">
        <dl className="kv-list">
          <div><dt className="label">Database</dt><dd className="mono path">{info?.demo ? "Not used in demo mode" : info?.db ?? "-"}</dd></div>
          <div><dt className="label">Size</dt><dd className="mono">{info?.demo ? "-" : fmtBytes(info?.db_bytes)}</dd></div>
          <div><dt className="label">Version</dt><dd className="mono">offbeat {info?.version ?? "-"}{info?.demo ? " · demo" : ""}</dd></div>
          <div>
            <dt className="label">Recovery model</dt>
            <dd>
              {!recoveryModel ? "-" : recoveryModel.model === "personal"
                ? `Personal${isNum(recoveryModel.val_mae_personal) ? ` (MAE ${recoveryModel.val_mae_personal.toFixed(1)} pts)` : ""}`
                : "Default (run offbeat calibrate)"}
            </dd>
          </div>
          <div><dt className="label">Summary model</dt><dd>{info ? info.ml_available ? "Installed" : "Not installed (ml extra)" : "-"}</dd></div>
        </dl>
        <div className="field">
          <span className="label" id="default-range">Default range</span>
          <div className="segmented small-seg" role="radiogroup" aria-labelledby="default-range">
            {RANGES.map((n) => (
              <button key={n} type="button" role="radio" aria-checked={defaultDays === n} onClick={() => setDefaultDays(n)}>
                {rangeName(n)}
              </button>
            ))}
          </div>
          <span className="muted small">What Trends shows when the dashboard opens. Saved in this browser.</span>
        </div>
        <div className="actions">
          <button type="button" className="btn btn-ghost" onClick={onSetup}>Open the setup guide</button>
        </div>
        <p className="muted small">Change the database with <span className="mono">--db</span> or <span className="mono">OFFBEAT_DB</span> when starting <span className="mono">offbeat web</span>.</p>
      </div>
    </Panel>
  );
}

export function DataTools({ demo, info, recoveryModel, onImported, defaultDays, setDefaultDays, onSetup }: {
  demo: boolean;
  info: Info | null;
  recoveryModel: RecoveryModelInfo | null;
  onImported: () => void;
  defaultDays: number;
  setDefaultDays: (n: number) => void;
  onSetup: () => void;
}) {
  return (
    <section id="data" className="wrap section">
      <div className="section-head">
        <div>
          <h2>Your data</h2>
          <p className="lede">Bring in your WHOOP history, take everything out as CSV, or get a written summary.</p>
        </div>
      </div>
      <div className="tools-grid">
        <Panel title="Import WHOOP export" className="tool">
          <div className="tool-body">
            <p className="tool-lede">The export WHOOP emailed you: their recovery, HRV, sleep and strain for every day, plus
              sleeps, workouts and journal answers. Importing it again replaces rows rather than duplicating them.</p>
            <ImportDrop demo={demo} maxUpload={info?.max_upload} onImported={onImported} />
            <RecoveryModelRow model={recoveryModel} />
          </div>
        </Panel>
        <ExportPanel demo={demo} />
        <SummaryPanel demo={demo} />
        <StravaPanel demo={demo} onChanged={onImported} />
        <SettingsPanel info={info} recoveryModel={recoveryModel} defaultDays={defaultDays} setDefaultDays={setDefaultDays} onSetup={onSetup} />
      </div>
    </section>
  );
}
