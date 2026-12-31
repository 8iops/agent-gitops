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
rm -rf dist && mkdir dist
app=dist/8i.app
stamp=--timestamp
[ "$identity" = - ] && stamp=--timestamp=none

# EIGHTI_VARIANT=STORE makes the sandboxed App Store build.
variant=${EIGHTI_VARIANT:-}
entitlements=''
case $variant in
  '') ;;
  STORE) entitlements=Store.entitlements ;;
  *) echo "unknown EIGHTI_VARIANT: $variant"; exit 1 ;;
esac

./helpers.sh
# `clean`, because Xcode does not sign again when only the page changed.
xcodebuild -quiet -project 8i.xcodeproj -scheme 8i -configuration Release -derivedDataPath .build/xcode \
  MARKETING_VERSION="$version" CURRENT_PROJECT_VERSION="$build" \
  EIGHTI_VARIANT="$variant" CODE_SIGN_ENTITLEMENTS="$entitlements" \
  CODE_SIGN_STYLE=Manual CODE_SIGN_IDENTITY="$identity" OTHER_CODE_SIGN_FLAGS=$stamp clean build
ditto .build/xcode/Build/Products/Release/8i.app "$app"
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
