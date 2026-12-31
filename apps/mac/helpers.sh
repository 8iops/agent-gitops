#!/bin/bash
# Get the parts that 8i.app carries: eighti (cli/8i), Sparkle and CodexBar (a submodule).
# They land in .build/helpers. bundle.sh puts them into the app and signs them.
set -euo pipefail
cd "$(dirname "$0")"
out=$PWD/.build/helpers
mkdir -p "$out"

# From its own folder, because rustup looks for rust-toolchain.toml there.
(cd ../../cli/8i && cargo build --locked --release)
cp ../../cli/8i/target/release/eighti "$out/eighti"

# The App Store build carries neither CodexBar nor an updater: the store updates it.
[ "${EIGHTI_VARIANT:-}" != STORE ] || exit 0

# Sparkle (MIT) updates the app. Its release holds the framework and the tools of release.sh.
sparkle=2.11.2 sum=5bf1bedbee125ed4de7fa2499969976ba5bd8e2a5bd0c2e3a6ad8757178ac528
if [ "$(cat "$out/Sparkle.made" 2>/dev/null)" != "$sum" ]; then
  curl --proto '=https' --tlsv1.2 -fsSL --retry 3 -o "$out/Sparkle.tar.xz" \
    "https://github.com/sparkle-project/Sparkle/releases/download/$sparkle/Sparkle-$sparkle.tar.xz"
  echo "$sum  $out/Sparkle.tar.xz" | shasum -a 256 --check --quiet
  rm -rf "$out/Sparkle.framework" "$out/sparkle"
  mkdir "$out/sparkle"
  tar -xJf "$out/Sparkle.tar.xz" -C "$out/sparkle" ./Sparkle.framework ./LICENSE ./bin
  mv "$out/sparkle/Sparkle.framework" "$out/"
  rm "$out/Sparkle.tar.xz"
  echo "$sum" > "$out/Sparkle.made"
fi

[ -f CodexBar/Package.swift ] || git submodule update --init --depth 1 CodexBar
revision=$(git -C CodexBar rev-parse HEAD)
# A change of this script also needs a new build.
made="$revision $(shasum helpers.sh)"
[ "$(cat "$out/CodexBar.made" 2>/dev/null)" != "$made" ] || exit 0

# Build a copy, so that the submodule stays exactly as its author released it.
copy=$PWD/.build/CodexBar
[ -d "$copy" ] || git clone --quiet --no-checkout CodexBar "$copy"
git -C "$copy" fetch --quiet ../../CodexBar HEAD
git -C "$copy" checkout --quiet --force "$revision"
# 8i updates as a whole: CodexBar's own updater would replace a part of the signed app.
# It also gets an own identifier, because its author's belongs to the author's team.
sed -i '' '/\.define("ENABLE_SPARKLE"),/d' "$copy/Package.swift"
sed -i '' 's/^BUNDLE_ID="com\.steipete\.codexbar"$/BUNDLE_ID="fyi.8i.mac.codexbar"/' "$copy/Scripts/package_app.sh"
# The launch check puts its test data where WebKit looks for it: under the identifier.
sed -i '' 's|/WebKit/com\.steipete\.codexbar/|/WebKit/fyi.8i.mac.codexbar/|' "$copy/Scripts/verify_packaged_app_launch.sh"
# Without the updater CodexBar takes a branch that its author does not build: it lacks an actor mark.
app_source=$copy/Sources/CodexBar/CodexbarApp.swift
perl -0pi -e 's/(#else\n)(private func makeUpdaterController\(\))/$1\@MainActor\n$2/' "$app_source"
if ! perl -0ne 'exit !/#else\n\@MainActor\nprivate func makeUpdaterController\(\)/' "$app_source"; then
  echo "CodexBar changed: check makeUpdaterController"; exit 1
fi
if grep -q ENABLE_SPARKLE "$copy/Package.swift" || ! grep -q '^BUNDLE_ID="fyi.8i.mac.codexbar"$' "$copy/Scripts/package_app.sh"; then
  echo "CodexBar changed: check its updater and identifier"; exit 1
fi
CODEXBAR_SIGNING=adhoc APP_TEAM_ID=4CAQWRA29P ARCHES=arm64 "$copy/Scripts/package_app.sh" release
rm -rf "$out/CodexBar.app"
ditto "$copy/CodexBar.app" "$out/CodexBar.app"
# macOS does not offer the widgets of an app inside another app.
rm -rf "$out/CodexBar.app/Contents/PlugIns"
echo "$made" > "$out/CodexBar.made"
