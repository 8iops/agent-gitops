#!/bin/bash
# Build 8i.app and a disk image in apps/mac/dist.
#
# SIGN_IDENTITY  "Developer ID Application: ..." in the keychain. Without it the app
#                gets an ad hoc signature, which runs only on the Mac that allows it.
# NOTARY_KEY, NOTARY_KEY_ID, NOTARY_ISSUER
#                App Store Connect API key file and ids. With them the disk image is
#                notarized and stapled.
set -euo pipefail
cd "$(dirname "$0")"
version=${VERSION:-0.1.0} build=${BUILD_NUMBER:-1} identity=${SIGN_IDENTITY:--}
rm -rf dist && mkdir -p dist/icon.iconset
app=dist/8i.app

cargo build --locked --release --manifest-path ../../cli/8i/Cargo.toml
swift build -c release
mkdir -p "$app/Contents/MacOS" "$app/Contents/Helpers" "$app/Contents/Resources"
cp "$(swift build -c release --show-bin-path)/EightI" "$app/Contents/MacOS/8i"
cp ../../cli/8i/target/release/eighti "$app/Contents/Helpers/eighti"
sed -e "s/@VERSION@/$version/" -e "s/@BUILD@/$build/" Info.plist > "$app/Contents/Info.plist"
for size in 16 32 128 256 512; do
  sips -z $size $size icon.png --out "dist/icon.iconset/icon_${size}x${size}.png" >/dev/null
  sips -z $((size * 2)) $((size * 2)) icon.png --out "dist/icon.iconset/icon_${size}x${size}@2x.png" >/dev/null
done
iconutil -c icns dist/icon.iconset -o "$app/Contents/Resources/icon.icns"
rm -r dist/icon.iconset

# Inner code first: the outer signature seals it.
stamp=--timestamp
[ "$identity" = - ] && stamp=--timestamp=none
codesign --force --options runtime $stamp --identifier fyi.8i.mac.node --sign "$identity" "$app/Contents/Helpers/eighti"
codesign --force --options runtime $stamp --sign "$identity" "$app"
codesign --verify --strict --deep "$app"

mkdir dist/image
cp -R "$app" dist/image/
ln -s /Applications dist/image/Applications
image="dist/8i-$version-arm64.dmg"
hdiutil create -quiet -volname 8i -srcfolder dist/image -format UDZO "$image"
rm -r dist/image
if [ "$identity" != - ]; then codesign --force $stamp --sign "$identity" "$image"; fi
if [ -n "${NOTARY_KEY:-}" ]; then
  xcrun notarytool submit "$image" --key "$NOTARY_KEY" --key-id "$NOTARY_KEY_ID" --issuer "$NOTARY_ISSUER" --wait --timeout 20m
  xcrun stapler staple "$image"
  xcrun stapler validate "$image"
  spctl --assess --type open --context context:primary-signature --verbose "$image"
fi
(cd dist && shasum -a 256 *.dmg > SHA256SUMS && cat SHA256SUMS)
