#!/bin/bash
# Run only inside a fresh Debian 13 generic amd64 build guest.
set -euo pipefail
trap 'echo "MERCHANT_BUILD_FAILED line $LINENO" >/dev/ttyS0; systemctl poweroff --no-block' ERR
test "$(dpkg --print-architecture)" = amd64
grep -q '^VERSION_ID="13"$' /etc/os-release
test ! -e /home/merchant
test ! -e /usr/sbin/policy-rc.d
export DEBIAN_FRONTEND=noninteractive
printf '#!/bin/sh\nexit 101\n' >/usr/sbin/policy-rc.d
chmod 0755 /usr/sbin/policy-rc.d
mkdir /run/merchant-src
mount -o ro,nosuid,nodev,noexec /dev/disk/by-label/cidata /run/merchant-src
cd /run/merchant-src
echo '41145cd1d7b45a1e6138cb5dd57af3ceadd500693c011638c9befc8be8cede84  chrome.deb' | sha256sum --check -
printf 'deb https://deb.debian.org/debian trixie main\ndeb https://deb.debian.org/debian-security trixie-security main\n' >/run/build.list
apt=(apt-get -o Dir::Etc::sourcelist=/run/build.list -o Dir::Etc::sourceparts=-
     -o Acquire::https::Proxy=http://10.0.2.100:3128 -o Acquire::Retries=3
     -o Acquire::https::Timeout=30 -o APT::Update::Error-Mode=any)
"${apt[@]}" update
"${apt[@]}" -y --no-install-recommends install \
    xfce4 xfce4-terminal lightdm lightdm-gtk-greeter xserver-xorg xserver-xorg-video-qxl \
    dbus-x11 dbus-bin whiptail gnome-keyring libpam-gnome-keyring libsecret-1-0 libnotify-bin seahorse \
    fonts-noto-cjk fcitx5 fcitx5-chinese-addons fcitx5-frontend-gtk3 fcitx5-module-xorg \
    ./chrome.deb
test "$(dpkg-query -W -f='${Version}' google-chrome-stable)" = 159.0.8154.112-1
useradd --create-home --shell /bin/bash merchant
chmod 0700 /home/merchant
install -d -m 0755 /etc/lightdm/lightdm.conf.d
cat >/etc/lightdm/lightdm.conf.d/90-merchant.conf <<'EOF'
[Seat:*]
autologin-user=merchant
autologin-user-timeout=0
autologin-session=xfce
user-session=xfce
allow-guest=false
xserver-command=X -nolisten tcp
EOF
install -d -o merchant -g merchant -m0700 /home/merchant/Desktop
install -o merchant -g merchant -m0755 /usr/local/share/applications/merchant-chrome.desktop /home/merchant/Desktop/
systemctl mask ssh.service ssh.socket avahi-daemon.service avahi-daemon.socket cups.socket rpcbind.socket
systemctl enable lightdm
systemctl set-default graphical.target
touch /etc/cloud/cloud-init.disabled
rm /usr/sbin/policy-rc.d
apt-get clean
cd /
umount /run/merchant-src
echo MERCHANT_BUILD_OK >/dev/ttyS0
systemctl poweroff --no-block
