#!/bin/bash
# A local-only menu bar host. Never modify or re-sign the installed store app.
set -euo pipefail
cd "$(dirname "$0")/.."
cargo build --locked --release --manifest-path ../../cli/8i/Cargo.toml
app="$PWD/dist/8i Companion.app"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Helpers"
sed -e 's/@VERSION@/1.0.0/' -e 's/@BUILD@/1/' -e 's/fyi.8i.mac/local.eighti.companion/' \
    -e 's|<string>8i</string>|<string>8i Companion</string>|g' -e '/CFBundleIconFile/d' Info.plist > "$app/Contents/Info.plist"
plutil -insert LSUIElement -bool true "$app/Contents/Info.plist"
swiftc -O Companion/main.swift -o "$app/Contents/MacOS/8i Companion"
cp ../../cli/8i/target/release/eighti "$app/Contents/Helpers/eighti"
codesign --force --options runtime --identifier local.eighti.companion.worker --sign - "$app/Contents/Helpers/eighti"
codesign --force --options runtime --sign - "$app"
codesign --verify --deep --strict "$app"
