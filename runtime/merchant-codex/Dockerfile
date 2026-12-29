FROM mirror.gcr.io/library/debian:bookworm-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    ca-certificates python3 python3-tk systemd dbus-x11 gnome-keyring gcr xvfb xauth x11vnc \
    x11-utils openbox firefox-esr fonts-noto-cjk tini && rm -rf /var/lib/apt/lists/*
COPY agent-town/official-cli.json merchant-codex/install.py /opt/build/
RUN python3 -I /opt/build/install.py && /opt/codex-cli-0.174.0/bin/codex --version | grep -Fw 0.174.0
RUN groupadd -g 1000 owner && useradd -d /var/lib/re8ch-merchant-owner -u 1000 -g 1000 owner \
    && install -d -m 0700 -o owner -g owner /var/lib/re8ch-merchant-owner /run/user/1000 /display
COPY merchant-codex/owner.py merchant-codex/display.py merchant-codex/config.toml /opt/merchant-codex/
ENV HOME=/var/lib/re8ch-merchant-owner/home XDG_RUNTIME_DIR=/run/user/1000 DISPLAY=:99 XAUTHORITY=/display/Xauthority LANG=C.UTF-8
USER 1000:1000
ENTRYPOINT ["/usr/bin/tini","-g","--","python3","-I","/opt/merchant-codex/display.py"]
CMD ["check"]
