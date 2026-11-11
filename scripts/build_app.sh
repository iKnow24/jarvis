#!/bin/bash
# Build build/Jarvis.app with the Command Line Tools' swiftc (no Xcode needed), ad-hoc signed.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
APP="$REPO/build/Jarvis.app"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

swiftc -O -swift-version 5 -parse-as-library -target arm64-apple-macos14.0 \
  -framework SwiftUI -framework AppKit -framework Carbon -framework Contacts \
  -framework Speech -framework AVFoundation \
  "$REPO"/app/Sources/*.swift -o "$APP/Contents/MacOS/Jarvis"

sed "s|__REPO__|$REPO|" "$REPO/app/Info.plist" > "$APP/Contents/Info.plist"
codesign --force --sign - "$APP" >/dev/null
echo "Built $APP"
