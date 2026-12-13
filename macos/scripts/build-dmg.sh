#!/usr/bin/env bash
set -euo pipefail

# Build, ad-hoc sign, and package Offbeat.app into Offbeat-macOS.dmg (no Apple Developer account required).
# Usage: bash macos/scripts/build-dmg.sh [version]
# Env:   OFFBEAT_ARCH=universal|native|arm64|x86_64 (default: universal)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MACOS_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
DIST_DIR="$MACOS_DIR/dist"
APP_NAME="Offbeat"
BUNDLE_ID="dev.getoffbeat.Offbeat"
VERSION="${1:-${OFFBEAT_VERSION:-0.1.2}}"
VERSION="${VERSION#v}"
ARCH="${OFFBEAT_ARCH:-universal}"
ICON_PATH="$MACOS_DIR/Resources/AppIcon.icns"
APP_BUNDLE="$DIST_DIR/${APP_NAME}.app"
DMG_STAGING="$DIST_DIR/dmg-root"
DMG_PATH="$DIST_DIR/Offbeat-macOS.dmg"

ARCH_FLAGS=()
case "$ARCH" in
  universal)
    ARCH_FLAGS=(--arch arm64 --arch x86_64)
    ;;
  native)
    ARCH_FLAGS=()
    ;;
  arm64|x86_64)
    ARCH_FLAGS=(--arch "$ARCH")
    ;;
  *)
    echo "error: unsupported OFFBEAT_ARCH='$ARCH' (use universal, native, arm64, or x86_64)" >&2
    exit 1
    ;;
esac

echo "==> Building ${APP_NAME} v${VERSION} (release, arch=${ARCH})..."
cd "$MACOS_DIR"
swift build -c release "${ARCH_FLAGS[@]+"${ARCH_FLAGS[@]}"}"

BIN_DIR="$(swift build -c release "${ARCH_FLAGS[@]+"${ARCH_FLAGS[@]}"}" --show-bin-path)"
BIN_PATH="$BIN_DIR/${APP_NAME}"
if [[ ! -x "$BIN_PATH" ]]; then
  echo "error: release binary not found at $BIN_PATH" >&2
  exit 1
fi

if [[ ! -f "$ICON_PATH" ]]; then
  echo "==> Generating ${ICON_PATH}..."
  swift "$SCRIPT_DIR/generate-icon.swift" "$ICON_PATH"
fi

echo "==> Assembling ${APP_BUNDLE}..."
rm -rf "$APP_BUNDLE" "$DMG_STAGING" "$DMG_PATH"
mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"
cp "$BIN_PATH" "$APP_BUNDLE/Contents/MacOS/${APP_NAME}"
chmod +x "$APP_BUNDLE/Contents/MacOS/${APP_NAME}"
cp "$ICON_PATH" "$APP_BUNDLE/Contents/Resources/AppIcon.icns"

cat > "$APP_BUNDLE/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleDisplayName</key>
  <string>${APP_NAME}</string>
  <key>CFBundleExecutable</key>
  <string>${APP_NAME}</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>${BUNDLE_ID}</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>${APP_NAME}</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>${VERSION}</string>
  <key>CFBundleVersion</key>
  <string>${VERSION}</string>
  <key>LSApplicationCategoryType</key>
  <string>public.app-category.healthcare-fitness</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSHumanReadableCopyright</key>
  <string>Copyright © 2026 Kayne Lee</string>
  <key>NSBluetoothAlwaysUsageDescription</key>
  <string>Offbeat uses Bluetooth to connect to and sync biometric history from your WHOOP strap locally on this Mac.</string>
</dict>
</plist>
PLIST

echo "==> Ad-hoc code signing and verifying ${APP_BUNDLE}..."
codesign --force --deep --sign - "$APP_BUNDLE"
codesign --verify --deep --strict "$APP_BUNDLE"

echo "==> Packaging ${DMG_PATH}..."
mkdir -p "$DMG_STAGING"
cp -R "$APP_BUNDLE" "$DMG_STAGING/"
ln -s /Applications "$DMG_STAGING/Applications"

hdiutil create \
  -volname "${APP_NAME}" \
  -srcfolder "$DMG_STAGING" \
  -ov \
  -format UDZO \
  "$DMG_PATH"

rm -rf "$DMG_STAGING"
echo "==> Done: ${DMG_PATH}"
