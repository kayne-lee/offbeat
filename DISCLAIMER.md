# Disclaimer

**Independent and unofficial.** Offbeat is not affiliated with, endorsed by, or sponsored by WHOOP, Inc.
"WHOOP" is a trademark of its owner and is used here only to say which hardware this software works with.

**Not a medical device.** The numbers Offbeat computes are estimates made on your Mac, not WHOOP's official
scores. Days filled from an imported WHOOP export show WHOOP's own scores as they appear in that export. None
of it is medical advice.

**Interoperability only.** Offbeat talks to a strap you own and reads data your body generated. It can also read
the data export WHOOP provides to you as a file. It does not
bypass any login, paywall or DRM, does not contact WHOOP's servers, and contains no WHOOP code, firmware, app
binaries or assets. The protocol facts it relies on come from the MIT-licensed
[wearable5.0](https://github.com/LeonardSEO/wearable5.0) project (see `src/offbeat/whoop5/VENDORED.md`).

**Your device, your risk.** Offbeat only sends read and acknowledge commands; every command the protocol
schema marks as destructive (trim, reboot, firmware, read pointer, lock, ...) is refused in code
(`ALLOWED_COMMANDS` in `src/offbeat/ble.py`). Acknowledging a history chunk tells the strap it may delete it,
so Offbeat saves each chunk to disk before acknowledging it. Back up your database.

Good-faith takedown, trademark, or correction requests: open an issue on
[github.com/kayne-lee/offbeat/issues](https://github.com/kayne-lee/offbeat/issues) or reach the maintainer directly via
their GitHub profile ([github.com/kayne-lee](https://github.com/kayne-lee)).
