#!/bin/bash
# Installs the host settings in this folder on the Pi. Run it as root, again
# after every change here:
#
#   sudo bash install.sh
#
# It restarts only the USB drive watcher, which leaves mounted drives alone.
# The staged start, the swap size and the DNS servers apply at the next boot. See README.md,
# also for how to undo it.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "error: run as root (sudo)" >&2; exit 1; }
cd "$(dirname "$(readlink -f "$0")")"

install -m 0755 pi-staged-start.py /usr/local/sbin/pi-staged-start
install -m 0644 pi-staged-start.service /etc/systemd/system/pi-staged-start.service
install -m 0755 pi-usb-drives.py /usr/local/sbin/pi-usb-drives
install -m 0644 pi-usb-drives.service /etc/systemd/system/pi-usb-drives.service
install -m 0755 pi-health.py /usr/local/sbin/pi-health
install -m 0644 pi-health.service pi-health.timer /etc/systemd/system/
install -D -m 0644 docker-staged-start.conf /etc/systemd/system/docker.service.d/20-pi-staged-start.conf
install -D -m 0644 journald-persistent.conf /etc/systemd/journald.conf.d/50-persistent.conf
install -D -m 0644 swap-size.conf /etc/rpi/swap.conf.d/10-zram-size.conf
install -D -m 0644 dns.conf /etc/NetworkManager/conf.d/50-dns.conf

# smartctl reads the USB disks' health report. Its own background service isn't needed.
if ! command -v smartctl >/dev/null; then
  apt-get install -y --no-install-recommends smartmontools
  systemctl disable --now smartmontools.service || true
fi

systemctl daemon-reload
systemctl enable pi-staged-start.service pi-usb-drives.service
systemctl restart pi-usb-drives.service
systemctl enable --now pi-health.timer
echo "installed; the order at the next boot:"
/usr/local/sbin/pi-staged-start plan
echo "health now:"
systemctl start pi-health.service && cat /var/lib/pi-health/health.json
