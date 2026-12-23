#!/bin/bash
# Test, build, then pair the built app with a fake service and hand it one task.
# Exits 0 only if the task waited for approval and the node program ended with the app.
set -euo pipefail
cd "$(dirname "$0")"
app=$PWD/dist/8i.app
if pgrep -x 8i > /dev/null; then echo "quit 8i first"; exit 1; fi

swift test
./build.sh

work=$(mktemp -d)
# The app marks itself as set up when it starts. Put that mark back afterwards.
before=$(defaults read fyi.8i.mac configured 2> /dev/null || true)
service='' running=''
finish() {
  [ -z "$running" ] || kill "$running" 2> /dev/null || true
  [ -z "$service" ] || kill "$service" 2> /dev/null || true
  if [ "$before" = 1 ]; then defaults write fyi.8i.mac configured -bool true
  else defaults delete fyi.8i.mac configured 2> /dev/null || true; fi
  rm -rf "$work"
}
trap finish EXIT
mkdir -p "$work/.local/bin"
printf '#!/bin/sh\necho "2.1.300 (Claude Code)"\n' > "$work/.local/bin/claude"
chmod +x "$work/.local/bin/claude"

python3 smoke.py & service=$!
sleep 1
HOME=$work EIGHTI_NODE_IDENTITY=http://127.0.0.1:18181/id EIGHTI_NODE_RUNTIME=http://127.0.0.1:18181/run \
  "$app/Contents/MacOS/8i" -folder "$work/8i" -name "Test Mac" -configured YES > "$work/app.log" 2>&1 & running=$!
result=0; wait "$service" || result=$?
service=''
kill "$running" 2> /dev/null || true; wait "$running" 2> /dev/null || true
running=''
sleep 3
cat "$work/app.log"
if pgrep -f "$app/Contents/Helpers/eighti node run" > /dev/null; then echo "the node program outlived the app"; exit 1; fi
if grep "page failed" "$work/app.log"; then exit 1; fi
for phase in pairing online; do
  grep -qx "page shows $phase" "$work/app.log" || { echo "the window never showed: $phase"; exit 1; }
done
[ "$result" = 0 ] && echo "check passed"
exit "$result"
