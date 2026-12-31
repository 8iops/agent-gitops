#!/bin/bash
# Make a release of the website build: check, sign, notarize, sign the update, upload a draft.
#
#   SIGN_IDENTITY=CERTIFICATE_SHA1 ./release.sh VERSION BUILD_NUMBER NOTES.md
#
# A person then publishes the draft on GitHub. That puts it on 8i.fyi/mac/ and offers it to
# every installed app, so publish only what you tried.
set -euo pipefail
cd "$(dirname "$0")"
[ $# = 3 ] || { sed -n '4p' "$0"; exit 1; }
version=$1 build=$2 notes=$(cd "$(dirname "$3")" && pwd)/$(basename "$3")
stop() { echo "$1"; exit 1; }
[[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ && $build =~ ^[0-9]+$ ]] || stop "the version is like 0.8.0 and the build a number"
[ -s "$notes" ] || stop "write the release notes first: $3"
[ -n "${SIGN_IDENTITY:-}" ] || stop "set SIGN_IDENTITY"
[ -z "${EIGHTI_VARIANT:-}" ] || stop "a release is the website build"
tag=8i-mac-v$version repo=8iops/agent-gitops

git fetch --quiet origin main
[ -z "$(git status --porcelain)" ] || stop "the checkout has changes"
[ "$(git rev-parse HEAD)" = "$(git rev-parse FETCH_HEAD)" ] || stop "check out the newest main"
if gh release view "$tag" --repo "$repo" > /dev/null 2>&1; then stop "$tag exists already"; fi
# Installed apps compare build numbers, so an equal or lower one would never reach them.
feed=$(curl -sS --retry 3 -w '\n%{http_code}' https://8i.fyi/mac/appcast.xml)
case ${feed##*$'\n'} in
  200) last=$(sed -n 's|.*<sparkle:version>\([0-9]*\)</sparkle:version>.*|\1|p' <<< "$feed" | sort -n | tail -1)
    [ "$build" -gt "${last:?the live feed has no build number}" ] || stop "the live build is $last" ;;
  404) ;;
  *) stop "cannot read the live feed" ;;
esac

# The build that check.sh tries is the one that is released.
VERSION=$version BUILD_NUMBER=$build NOTARY_PROFILE=${NOTARY_PROFILE:-8i-notary} ./check.sh

image=8i-$version-arm64.dmg tools=.build/helpers/sparkle/bin
mkdir dist/feed
cp "dist/$image" dist/feed/
cp "$notes" "dist/feed/${image%.dmg}.md"
"$tools/generate_appcast" --account fyi.8i.mac --maximum-deltas 0 --embed-release-notes \
  --download-url-prefix "https://github.com/$repo/releases/download/$tag/" --link https://8i.fyi/mac/ dist/feed
# The app refuses an update that its own key did not sign. Find that out here.
key=$(plutil -extract SUPublicEDKey raw dist/8i.app/Contents/Info.plist)
[ "$key" = "$("$tools/generate_keys" --account fyi.8i.mac -p)" ] || stop "the keychain holds another update key"
grep -q "sparkle:edSignature=" dist/feed/appcast.xml || stop "the feed is not signed"

gh release create "$tag" --repo "$repo" --draft --prerelease --target "$(git rev-parse HEAD)" \
  --title "8i for Mac $version" --notes-file "$notes" "dist/$image" dist/SHA256SUMS dist/feed/appcast.xml
echo "$tag ($build) waits as a draft: https://github.com/$repo/releases"
