#!/usr/bin/env bash
set -euo pipefail
container=$(docker run -d --network none -e OFFLINE_PANEL_DIAGNOSTICS=1 --cap-drop ALL --security-opt no-new-privileges \
  --shm-size 512m --security-opt seccomp=unconfined "$1")
cleanup() {
  if [[ $? != 0 ]]; then
    docker inspect --format '{{json .State}}' "$container" >&2 || true
    docker logs --tail 50 "$container" >&2 || true
  fi
  docker rm -f "$container" >/dev/null
}
trap cleanup EXIT
for _ in {1..60}; do
  if docker exec "$container" desktop check 2>/dev/null; then
    docker exec "$container" sh -ec '
      test "$(id -u):$(id -g)" = 1000:1000
      test -d /app/api/user-data-dir/Default
      test -w "$HOME/.config"
      fc-match :lang=zh-cn | grep -i noto
      chromium --version
    '
    if [[ "$1" == ghcr.io/8iops/merchant-selkies@* ]]; then
      # The browser socket can outlive the desktop session.
      sleep 65
      docker exec "$container" desktop check
      docker exec -i "$container" python3 - < operations/product/check-selkies.py
    fi
    docker exec -i "$container" python3 - < operations/product/check-desktop-input.py
    docker exec "$container" desktop check
    docker stop --time 30 "$container" >/dev/null
    test "$(docker inspect -f '{{.State.ExitCode}}' "$container")" = "0"
    exit 0
  fi
  [[ $(docker inspect -f '{{.State.Running}}' "$container") == true ]] || break
  sleep 1
done
exit 1
