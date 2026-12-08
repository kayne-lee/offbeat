export function PairingGuide({ errorKind }: { errorKind?: string | null }) {
  const isPair = errorKind === "not_paired";
  return (
    <div className="pairing-guide" role="note" aria-label="Strap pairing instructions">
      <p className="pairing-title">
        {isPair ? "How to pair your strap with this Mac" : "Can't reach the strap yet"}
      </p>
      <ol className="pairing-steps">
        <li>
          <strong>Free it from your phone.</strong> Turn off Bluetooth on your phone, or quit the WHOOP app (and NOOP).
          Deleting the app alone isn't enough—the strap only talks to one device at a time.
        </li>
        <li>
          <strong>Put it in pairing mode.</strong> Take the strap off, wait for the green lights underneath to go out, and
          place it on its charger until it flashes <strong>blue</strong>. Tap the top a few times if it doesn't flash.
        </li>
        <li>
          <strong>Retry while it flashes blue.</strong> macOS pairs in the background (accept the prompt if one appears).
          If System Settings → Bluetooth lists the strap but won't connect, choose <em>Forget This Device</em> and try again.
        </li>
      </ol>
    </div>
  );
}
