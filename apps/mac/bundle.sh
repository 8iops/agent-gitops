#!/bin/bash
# The last build phase of 8i.xcodeproj: add the page and the helpers, and sign the helpers.
# Xcode then signs the app around them.
set -euo pipefail
cd "$SRCROOT"
contents=$TARGET_BUILD_DIR/$CONTENTS_FOLDER_PATH helpers=$SRCROOT/.build/helpers
store=$([ "${EIGHTI_VARIANT:-}" = STORE ] && echo yes || true)
if [ ! -x "$helpers/eighti" ] || { [ -z "$store" ] && [ ! -d "$helpers/CodexBar.app" ]; }; then
  echo "error: run apps/mac/helpers.sh first"; exit 1
fi

# The window uses the design of the hosted Hive page, from the same files.
hive=../../runtime/8i/cmd/8i/hive page=$contents/Resources/page
rm -rf "$page" "$contents/Helpers"
mkdir -p "$contents/Resources" "$contents/Helpers"
cp -R Page "$page"
mkdir "$page/hive"
cp "$hive"/{theme.js,style.css,marks.js,reply.js,comb.js,portraits.json,three.module.min.js,three.core.min.js,THREE-LICENSE} "$page/hive/"
cp "$helpers/eighti" "$contents/Helpers/eighti"
# The App Store build has no CodexBar: in the sandbox it could not read any usage.
rm -f "$contents/Resources/CodexBar-LICENSE"
[ -z "$store" ] || sed -i '' '/data-do="usage"/d' "$page/index.html"
if [ -z "$store" ]; then
  ditto "$helpers/CodexBar.app" "$contents/Helpers/CodexBar.app"
  cp CodexBar/LICENSE "$contents/Resources/CodexBar-LICENSE"
fi
cp PrivacyInfo.xcprivacy "$contents/Resources/PrivacyInfo.xcprivacy"
cp Notices/ask-my-chatgpt.txt "$contents/Resources/ask-my-chatgpt-LICENSE"

[ "${CODE_SIGNING_ALLOWED:-YES}" = YES ] || exit 0
identity=${EXPANDED_CODE_SIGN_IDENTITY:--}
stamp=--timestamp
[ "$identity" != - ] || stamp=--timestamp=none
sign() { codesign --force --options runtime $stamp --sign "$identity" "$@"; }
if [ -n "$store" ]; then
  sign --identifier fyi.8i.mac.node --entitlements StoreNode.entitlements "$contents/Helpers/eighti"
else
  sign --identifier fyi.8i.mac.node "$contents/Helpers/eighti"
fi

[ -z "$store" ] || exit 0
# Inner code first: each outer signature seals it.
bar=$contents/Helpers/CodexBar.app
source CodexBar/Scripts/sparkle_signing_paths.sh
targets=$(codexbar_sparkle_signing_targets "$bar/Contents/Frameworks/Sparkle.framework")
while IFS= read -r target; do sign "$target"; done <<< "$targets"
for item in CodexBarCLI CodexBarClaudeWatchdog CodexBar_CodexBarCore.bundle; do sign "$bar/Contents/Helpers/$item"; done
sign --entitlements CodexBar.entitlements "$bar"
