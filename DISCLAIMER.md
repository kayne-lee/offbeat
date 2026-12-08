# Disclaimer

**Independent and unofficial.** freestrap is not affiliated with, endorsed by, or sponsored by WHOOP, Inc.
"WHOOP" is a trademark of its owner and is used here only to say which hardware this software works with.

**Not a medical device.** The numbers freestrap shows are estimates computed on your Mac. They are not WHOOP's
official scores and are not medical advice.

**Interoperability only.** freestrap talks to a strap you own and reads data your body generated. It does not
bypass any login, paywall or DRM, does not contact WHOOP's servers, and contains no WHOOP code, firmware, app
binaries or assets. The protocol facts it relies on come from the MIT-licensed
[wearable5.0](https://github.com/LeonardSEO/wearable5.0) project (see `src/freestrap/whoop5/VENDORED.md`).

**Your device, your risk.** freestrap only sends read and acknowledge commands; every command the protocol
schema marks as destructive (trim, reboot, firmware, read pointer, lock, ...) is refused in code
(`ALLOWED_COMMANDS` in `src/freestrap/ble.py`). Acknowledging a history chunk tells the strap it may delete it,
so freestrap saves each chunk to disk before acknowledging it. Back up your database.

Good-faith takedown or correction requests: open an issue.
