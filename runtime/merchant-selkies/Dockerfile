FROM lscr.io/linuxserver/webtop@sha256:b5774fd83d27c2929dfe029c616e3f922eea641fb9e95956827983416d7d348e
RUN sed -i "/^deb-src /d; /trixie-backports/d; s,http://,https://,g" /etc/apt/sources.list && \
    export DEBIAN_FRONTEND=noninteractive && \
    apt-get -o Dir::Etc::SourceList=/etc/apt/sources.list -o Dir::Etc::SourceParts=- update && \
    apt-get install -y --no-install-recommends x11vnc wmctrl tini \
        fcitx5 fcitx5-chinese-addons fcitx5-frontend-gtk3 fcitx5-module-xorg fonts-noto-cjk && \
    rm -rf /var/lib/apt/lists/*
# Bypass the base's privileged init. The desktop sockets stay private to the pod.
ENV HOME=/home/dockremap XDG_RUNTIME_DIR=/home/dockremap/run DISPLAY=:1 \
    XAUTHORITY=/home/dockremap/run/Xauthority DISABLE_DRI3=true \
    SELKIES_ADDR=127.0.0.1 SELKIES_ALLOWED_ORIGINS=http://127.0.0.1:3000 \
    SELKIES_ENABLE_CLIPBOARD=false SELKIES_FILE_TRANSFERS=none \
    SELKIES_MICROPHONE_ENABLED=false SELKIES_WEBCAM_ENABLED=false \
    GTK_IM_MODULE=fcitx QT_IM_MODULE=fcitx XMODIFIERS=@im=fcitx
RUN install -d -m0700 -o 1000 -g 1000 /app/api/user-data-dir "$HOME" "$XDG_RUNTIME_DIR" "$HOME/.config" "$HOME/.config/fcitx5"
COPY --chown=1000:1000 merchant-browser/profile /home/dockremap/.config/fcitx5/profile
COPY merchant-browser/policy.json /etc/chromium/policies/managed/merchant.json
COPY merchant-selkies/prepare.py /tmp/prepare.py
RUN python3 /tmp/prepare.py && rm /tmp/prepare.py
COPY --chmod=0755 merchant-selkies/chromium /usr/bin/chromium
RUN ln -sf /usr/bin/chromium /usr/local/bin/wrapped-chromium
COPY --chmod=0755 merchant-selkies/wm /usr/local/bin/merchant-wm
COPY --chmod=0755 merchant-browser/desktop /usr/local/bin/desktop
USER 1000:1000
ENTRYPOINT ["/usr/bin/tini","--","/usr/local/bin/desktop"]
CMD []
