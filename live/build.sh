#!/bin/sh
# Run on a disposable Debian 13 amd64 builder with at least 20 GiB free.
set -eu
if [ "$(id -u)" -ne 0 ]; then printf 'Run as root on the disposable builder.\n' >&2; exit 1; fi
if [ "$(dpkg --print-architecture)" != amd64 ]; then printf 'An amd64 builder is required.\n' >&2; exit 1; fi
if ! command -v lb >/dev/null 2>&1; then printf 'Install live-build first.\n' >&2; exit 1; fi
source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
output=${1:?Pass a NEW build directory. Existing directories are refused.}
if [ -e "$output" ]; then printf 'Build directory already exists. Nothing changed.\n' >&2; exit 1; fi
mkdir -p -- "$output"
cd -- "$output"
areas=main
if [ "${WITH_FIRMWARE:-1}" = 1 ]; then areas='main non-free-firmware'; fi
lb config --mode debian --distribution trixie --architectures amd64 \
    --binary-images iso-hybrid --bootloaders 'syslinux grub-efi' --archive-areas "$areas" \
    --uefi-secure-boot enable \
    --debian-installer none --bootappend-live 'boot=live components username=support hostname=support-usb locales=en_US.UTF-8 console=tty0 console=ttyS0,115200'
mkdir -p config/bootloaders
cp -R /usr/share/live/build/bootloaders/. config/bootloaders/
# Syslinux counts tenths of seconds; GRUB counts seconds. Neither menu waits forever.
find config/bootloaders -type f -name '*.cfg' -exec sed -i -E \
    's/^[[:space:]]*timeout[[:space:]]+[0-9]+/timeout 50/; s/^[[:space:]]*set timeout=.*/set timeout=5/' {} +
# Debian's GRUB template omits timeout entirely, so replacement alone is insufficient.
printf '\nset timeout_style=menu\nset timeout=5\n' >> config/bootloaders/grub-pc/config.cfg
grep -Eq '^[[:space:]]*timeout[[:space:]]+50' config/bootloaders/isolinux/isolinux.cfg
grep -Eq '^set timeout=5$' config/bootloaders/grub-pc/config.cfg
mkdir -p config/package-lists config/includes.chroot/opt/support-usb/support_usb \
    config/includes.chroot/usr/share/applications config/includes.chroot/etc/skel/Desktop \
    config/includes.chroot/etc/systemd/system config/hooks/live
install -m 755 "$source_dir/live/live-media-retry.hook.chroot" config/hooks/live/99-recovery-media.hook.chroot
cat >config/package-lists/support.list.chroot <<'PACKAGES'
xfce4
lightdm
live-boot
live-config
live-config-systemd
network-manager
network-manager-applet
nm-connection-editor
openssh-server
openssh-client
python3
zenity
pkexec
polkitd
mate-polkit
sudo
firefox-esr
xfce4-terminal
iproute2
ethtool
rfkill
pciutils
usbutils
util-linux
ca-certificates
PACKAGES
if [ "${WITH_FIRMWARE:-1}" = 1 ]; then
    cat >>config/package-lists/support.list.chroot <<'PACKAGES'
firmware-iwlwifi
firmware-realtek
firmware-atheros
firmware-mediatek
firmware-brcm80211
PACKAGES
fi
cp -R "$source_dir/usb/." config/includes.chroot/opt/support-usb/
cp -R "$source_dir/provision/hermes" config/includes.chroot/opt/support-usb/hermes
for file in __init__.py transport.py process.py diagnostics.py guard.py recovery_report.py; do
    cp "$source_dir/support_usb/$file" config/includes.chroot/opt/support-usb/support_usb/
done
chmod 755 config/includes.chroot/opt/support-usb/Start-Linux.sh config/includes.chroot/opt/support-usb/Stop-Linux.sh
# The default SSH service stays disabled. The owner launcher creates an isolated instance.
ln -s /dev/null config/includes.chroot/etc/systemd/system/ssh.service
ln -s /dev/null config/includes.chroot/etc/systemd/system/ssh.socket
cat >config/includes.chroot/usr/share/applications/support-usb.desktop <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Start support session
Comment=Choose and authorize a temporary remote support session
Exec=/opt/support-usb/Start-Linux.sh
Icon=network-workgroup
Terminal=false
Categories=System;Network;
DESKTOP
cat >config/includes.chroot/usr/share/applications/support-usb-stop.desktop <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Stop support session
Exec=/opt/support-usb/Stop-Linux.sh
Icon=process-stop
Terminal=false
Categories=System;Network;
DESKTOP
cat >config/includes.chroot/usr/share/applications/support-usb-network.desktop <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Check network
Exec=python3 /opt/support-usb/Network-Check.py --desktop
Icon=network-wireless
Terminal=false
Categories=System;Network;
DESKTOP
cat >config/includes.chroot/usr/share/applications/support-usb-boot.desktop <<'DESKTOP'
[Desktop Entry]
Type=Application
Name=Check boot and storage
Exec=python3 /opt/support-usb/Boot-Check.py --desktop
Icon=drive-harddisk
Terminal=false
Categories=System;
DESKTOP
cp config/includes.chroot/usr/share/applications/support-usb*.desktop config/includes.chroot/etc/skel/Desktop/
chmod 755 config/includes.chroot/etc/skel/Desktop/*.desktop
lb build
# Fail packaging if live-build did not carry the custom timeout into the image tree.
grep -Eq '^set timeout=5$' binary/boot/grub/config.cfg
if [ "${WITH_FIRMWARE:-1}" = 1 ]; then
    # The USB Wi-Fi fallback needs its firmware before the computer can get online.
    test -s chroot/usr/lib/firmware/mediatek/mt7601u.bin
fi
# dpkg-query, not the shell, expands these field names.
# shellcheck disable=SC2016
chroot chroot /usr/bin/dpkg-query --show --showformat='${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\t${Architecture}\n' > package-manifest.tsv
sha256sum live-image-amd64.hybrid.iso >SHA256SUMS
printf 'Image built. Boot-test it before release. See docs/LIVE-IMAGE.md.\n'
