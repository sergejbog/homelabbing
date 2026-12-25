#!/bin/bash
# Installs the host settings in this folder on the Pi. Run it as root, again
# after every change here:
#
#   sudo bash install.sh
#
# It restarts only the USB drive watcher, which leaves mounted drives alone, and
# reloads NetworkManager's settings without dropping the connection.
# The staged start and the swap size apply at the next boot. See README.md,
# also for how to undo it.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "error: run as root (sudo)" >&2; exit 1; }
cd "$(dirname "$(readlink -f "$0")")"

install -m 0755 pi-staged-start.py /usr/local/sbin/pi-staged-start
install -m 0644 pi-staged-start.service /etc/systemd/system/pi-staged-start.service
install -m 0755 pi-usb-drives.py /usr/local/sbin/pi-usb-drives
install -m 0644 pi-usb-drives.service /etc/systemd/system/pi-usb-drives.service
install -D -m 0644 docker-staged-start.conf /etc/systemd/system/docker.service.d/20-pi-staged-start.conf
install -D -m 0644 journald-persistent.conf /etc/systemd/journald.conf.d/50-persistent.conf
install -D -m 0644 swap-size.conf /etc/rpi/swap.conf.d/10-zram-size.conf
install -D -m 0644 dns.conf /etc/NetworkManager/conf.d/50-dns.conf

systemctl daemon-reload
systemctl enable pi-staged-start.service pi-usb-drives.service
systemctl restart pi-usb-drives.service
nmcli general reload
echo "installed; the order at the next boot:"
/usr/local/sbin/pi-staged-start plan
