import type { ErrorKind } from "../api";

/** What to do when the strap can't be reached, matched to why. The raw error stays one click away. */
export function PairingHelp({ kind, message, again = "Check strap" }: {
  kind: ErrorKind | null | undefined;
  message: string | null;
  again?: string;
}) {
  if (!message) return null;
  const raw = (
    <details className="raw">
      <summary>Details</summary>
      <pre>{message}</pre>
    </details>
  );
  if (kind === "not_paired") {
    return (
      <div className="notice notice-warn" role="alert">
        <strong>This Mac isn't paired with the strap yet.</strong>
        <ol className="help-steps">
          <li><b>Free it from your phone.</b> Turn off Bluetooth on the phone, or quit the WHOOP app (and NOOP).</li>
          <li>
            <b>Put it in pairing mode.</b> Take the strap off, wait for the green lights underneath to go out, and put
            it on its charger. It's ready when it <span className="blue-flash" aria-hidden="true" />flashes blue. If it
            doesn't, tap the top of the strap a few times.
          </li>
          <li><b>While it flashes blue, press {again}.</b> macOS pairs in the background, without a prompt; Offbeat keeps trying for 45 seconds.</li>
        </ol>
        <p className="help-more">
          Never flashes blue? Unpair it in the WHOOP app once (Device Settings → Advanced). Listed in System Settings →
          Bluetooth but won't connect? Choose <b>Forget This Device</b> and repeat step 2.
        </p>
        {raw}
      </div>
    );
  }
  if (kind === "not_found") {
    return (
      <div className="notice notice-warn" role="alert">
        <strong>Couldn't find the strap.</strong>
        <ol className="help-steps">
          <li>It talks to one device at a time: turn off Bluetooth on your phone, or quit the WHOOP app and NOOP.</li>
          <li>Keep the strap close to this Mac, on your wrist or on its charger.</li>
          <li>Press {again} again.</li>
        </ol>
        {raw}
      </div>
    );
  }
  if (kind === "bluetooth") {
    return (
      <div className="notice notice-warn" role="alert">
        <strong>Bluetooth is off, or Offbeat isn't allowed to use it.</strong>
        <ol className="help-steps">
          <li>Turn Bluetooth on in Control Center.</li>
          <li>
            In System Settings → Privacy &amp; Security → Bluetooth, allow the app you started
            <span className="mono"> offbeat web</span> from (usually your terminal), then restart the dashboard.
          </li>
        </ol>
        {raw}
      </div>
    );
  }
  return (
    <div className="notice notice-error" role="alert">
      <strong>Something went wrong.</strong>
      <pre>{message}</pre>
    </div>
  );
}
