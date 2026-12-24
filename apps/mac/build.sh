#!/bin/bash
# Build 8i.app and a disk image in apps/mac/dist.
#
# SIGN_IDENTITY  "Developer ID Application: ..." in the keychain. Without it the app
#                gets an ad hoc signature, which runs only on the Mac that allows it.
# NOTARY_PROFILE Name of a keychain profile made with `xcrun notarytool store-credentials`.
#                With it the app and the disk image are notarized and stapled.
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
# The window uses the design of the hosted Hive page, from the same files.
hive=../../runtime/8i/cmd/8i/hive
cp -R Page "$app/Contents/Resources/page"
mkdir "$app/Contents/Resources/page/hive"
cp "$hive"/{theme.js,style.css,marks.js,reply.js,comb.js,portraits.json,three.module.min.js,three.core.min.js,THREE-LICENSE} "$app/Contents/Resources/page/hive/"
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

notarize() { xcrun notarytool submit "$1" --keychain-profile "$NOTARY_PROFILE" --wait --timeout 20m; }
# The app gets its own ticket, so that a copy opens the first time without a network.
if [ -n "${NOTARY_PROFILE:-}" ]; then
  ditto -c -k --keepParent "$app" dist/app.zip
  notarize dist/app.zip
  rm dist/app.zip
  xcrun stapler staple "$app"
  xcrun stapler validate "$app"
fi

mkdir dist/image
cp -R "$app" dist/image/
ln -s /Applications dist/image/Applications
image="dist/8i-$version-arm64.dmg"
hdiutil create -quiet -volname 8i -srcfolder dist/image -format UDZO "$image"
rm -r dist/image
if [ "$identity" != - ]; then codesign --force $stamp --sign "$identity" "$image"; fi
if [ -n "${NOTARY_PROFILE:-}" ]; then
  notarize "$image"
  xcrun stapler staple "$image"
  xcrun stapler validate "$image"
  spctl --assess --type open --context context:primary-signature --verbose "$image"
fi
(cd dist && shasum -a 256 *.dmg > SHA256SUMS && cat SHA256SUMS)
