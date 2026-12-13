# Offbeat for macOS

Native SwiftUI menu bar & desktop app for [Offbeat](../README.md) (macOS 14+, Apple Silicon & Intel, zero third-party Swift dependencies).

It talks to your local `offbeat` CLI (`--json`) so all scoring, Bluetooth ACK safety, and SQLite storage stay in one place (`~/Library/Application Support/offbeat/offbeat.db`). If no CLI or database is found on first launch, it opens in **Demo Mode** with realistic synthetic 90-day data.

## Build & Run

Requires macOS 14+ and Xcode Command Line Tools (`xcode-select --install`).

```bash
cd macos
swift build
swift test
swift run Offbeat
```

## Keyboard Shortcuts

- `⌘1`–`⌘5`: Switch between Today, Trends, Life, Nights, and Strap & Data
- `⌘R`: Refresh data from SQLite
- `⌘⇧S`: Sync WHOOP strap now
- `⌘,`: Open Settings (CLI path, DB path, auto-sync interval, Launch at Login, Demo Mode)

## Package `.dmg` (Free, Open-Source)

```bash
bash macos/scripts/build-dmg.sh 0.1.2
```

This builds a universal (`arm64` + `x86_64`) release binary, bundles `Resources/AppIcon.icns`, assembles `macos/dist/Offbeat.app` (bundle ID `dev.getoffbeat.Offbeat`), ad-hoc signs and verifies it (`codesign --verify --deep --strict`), and packages `macos/dist/Offbeat-macOS.dmg`.

For a faster single-architecture local build, set `OFFBEAT_ARCH=native`:

```bash
OFFBEAT_ARCH=native bash macos/scripts/build-dmg.sh 0.1.2
```

### First-Launch Gatekeeper Note

Because `Offbeat.app` is ad-hoc signed rather than notarized with a paid Apple Developer account, macOS Gatekeeper may block the first launch when downloaded from GitHub Releases:

1. Drag **Offbeat.app** into **Applications**.
2. Open **System Settings → Privacy & Security**, scroll down, and click **Open Anyway** next to Offbeat.

Or clear the quarantine attribute in Terminal:

```bash
xattr -cr /Applications/Offbeat.app
```
