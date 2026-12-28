FROM mirror.gcr.io/library/debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      chromium xvfb openbox x11vnc fonts-noto-cjk fonts-noto-color-emoji \
      fcitx5 fcitx5-chinese-addons fcitx5-frontend-gtk3 fcitx5-module-xorg \
      dbus-x11 x11-utils wmctrl python3-tk python3 ca-certificates tini && rm -rf /var/lib/apt/lists/*
RUN groupadd -g 1000 browser && useradd -m -u 1000 -g 1000 browser \
 && install -d -m 0700 -o browser -g browser /app/api/user-data-dir /home/browser/.config /home/browser/.config/fcitx5 /home/browser/run
ENV HOME=/home/browser XDG_RUNTIME_DIR=/home/browser/run LANG=C.UTF-8 DISPLAY=:99 \
    GTK_IM_MODULE=fcitx QT_IM_MODULE=fcitx XMODIFIERS=@im=fcitx
COPY --chown=1000:1000 profile /home/browser/.config/fcitx5/profile
COPY openbox.xml /etc/xdg/openbox/merchant.xml
COPY --chmod=0755 desktop /usr/local/bin/desktop
COPY policy.json /etc/chromium/policies/managed/merchant.json
USER 1000:1000
ENTRYPOINT ["/usr/bin/tini","--","/usr/local/bin/desktop"]
