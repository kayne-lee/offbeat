# `offbeat` (npx launcher)

Thin zero-dependency npm launcher for [Offbeat](https://github.com/kayne-lee/offbeat) — use your WHOOP 5.0 / MG strap on your Mac over Bluetooth with no account, no subscription, and no cloud.

```bash
npx offbeat web --demo
npx offbeat doctor
npx offbeat sync
```

Offbeat's Bluetooth link (`bleak`) and pure-Python scoring engine run on Python 3.10+. This launcher finds an installed `offbeat` binary, `uvx`, or `pipx` and delegates synchronously with inherited stdio so macOS Bluetooth permissions attach cleanly to your terminal app.
