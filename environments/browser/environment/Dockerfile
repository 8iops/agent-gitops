FROM mirror.gcr.io/library/node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      chromium xvfb openbox x11vnc novnc websockify xdotool wmctrl scrot x11-utils curl python3 ca-certificates \
      fonts-noto-cjk fonts-noto-color-emoji && rm -rf /var/lib/apt/lists/*
RUN PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1 npm install -g --no-fund --no-audit @playwright/mcp@0.0.88 && npm cache clean --force
COPY --chmod=0755 desktop browser /usr/local/bin/
# Providers replace the start command, so nothing may depend on it: desktop starts on first use.
# No USER here: a provider can step down from root but not back up. task.toml names user 1000.
RUN install -d -o node -g node /workspace && install -d -m 1777 /tmp/.X11-unix
ENV HOME=/home/node DISPLAY=:1 LANG=C.UTF-8
WORKDIR /workspace
CMD ["sleep", "infinity"]
