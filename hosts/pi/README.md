# Host settings of the Pi

Settings of the Raspberry Pi itself, outside any stack. Komodo doesn't touch
this folder: `install.sh` copies the files into place, by hand.

| File | Goes to | What it does |
|---|---|---|
| `pi-staged-start.py` | `/usr/local/sbin/pi-staged-start` | starts the containers a few at a time |
| `pi-staged-start.service` | `/etc/systemd/system/` | runs it whenever Docker has started |
| `pi-usb-drives.py` | `/usr/local/sbin/pi-usb-drives` | mounts the USB drives again after a disconnect |
| `pi-usb-drives.service` | `/etc/systemd/system/` | runs it all the time |
| `pi-health.py` | `/usr/local/sbin/pi-health` | checks the backups, the USB disks and the containers |
| `pi-health.service`, `pi-health.timer` | `/etc/systemd/system/` | run it every hour |
| `docker-staged-start.conf` | `/etc/systemd/system/docker.service.d/20-pi-staged-start.conf` | tells Docker not to start them itself |
| `journald-persistent.conf` | `/etc/systemd/journald.conf.d/50-persistent.conf` | keeps the system log on the SD card (at most 200 MB) |
| `dns.conf` | `/etc/NetworkManager/conf.d/50-dns.conf` | the Pi's own DNS servers, so that it never depends on its own Pi-hole |
| `swap-size.conf` | `/etc/rpi/swap.conf.d/10-zram-size.conf` | 3 GB of compressed swap instead of 2 GB |

## Install

From this folder on the PC, in PowerShell:

```powershell
scp.exe -r . pi:/home/serbog/hosts-pi
ssh.exe -t pi sudo bash /home/serbog/hosts-pi/install.sh
```

It restarts only `pi-usb-drives`, which leaves mounted drives alone, and
installs `smartmontools` when it is missing. The staged
start, the swap size and the DNS servers apply at the next boot. Don't reload
NetworkManager for the last one: it overwrites Tailscale's `/etc/resolv.conf`,
and Tailscale names stop working. If that happens:
`sudo tailscale set --accept-dns=false && sudo tailscale set --accept-dns=true`.

## USB drives

When a USB drive loses its connection for a moment, Linux gives it a new device
and the old mounts stay behind, dead. `pi-usb-drives` looks every 5 seconds and
repairs that:

- **Gone:** it clears the drive's mounts, also when a container still has a file
  open on them. The folders are then empty and belong to root.
- **Back:** it waits until the drive has stayed connected for 15 seconds, then
  mounts everything again. Every drop in the last 10 minutes doubles the wait,
  up to 5 minutes, so a drive with a loose cable isn't mounted over and over.
- **Containers** see it without a restart if their volume has `rslave`
  (`filebrowser` and `bookorbit` do).

It takes the drives from `/etc/fstab`: every `UUID=` line with `ntfs-3g`, and
the bind mounts of folders on it. A new line there needs only
`sudo systemctl daemon-reload`.

It can't save what was being written at that moment, and a drive that drops out
during a write can lose more than that one file. Replace the cable.

```bash
sudo pi-usb-drives status              # the drives and their mounts, changes nothing
journalctl -u pi-usb-drives            # every disconnect, with times
```

**Undo:** `sudo systemctl disable --now pi-usb-drives.service`. The mounts stay.

## Health

node-exporter sees load, memory, space, heat and network. It doesn't see that a
disk is wearing out, that a backup was missed or that a container is unhealthy.
`pi-health` looks at those every hour and writes
`/var/lib/pi-health/health.json`, which everybody on the Pi may read:

- **Backup dumps:** how old the newest file of every service is. A stopped
  stack is skipped by the backup on purpose, so an old one is only a "watch".
- **Backup upload:** when restic last finished an upload. Its cache keeps a
  record of every snapshot. The weekly check of the storage leaves no trace
  here; when it fails, Komodo's alert says so.
- **USB disks:** their own report (SMART): replaced, unreadable and lost
  sectors, errors on the cable, temperature, hours. It doesn't wake a disk that
  sleeps.
- **Containers:** unhealthy or restarting ones.

The SD card gives no such report. Its errors are only in the kernel log, which
members of the group `adm` can read without root:
`journalctl -k --since -7d | grep mmcblk0`.

```bash
sudo pi-health                         # check now, changes nothing but the file
cat /var/lib/pi-health/health.json     # the last result
```

It is not an alarm: nothing is sent. **Undo:**
`sudo systemctl disable --now pi-health.timer`.

## Staged start

Docker starts every `unless-stopped` container at the same moment. With 35 of
them on 4 GB of RAM and an SD card, a boot can overload the Pi, and the
hardware watchdog resets it when systemd hangs for a minute.

With this installed, Docker starts none of them at boot. The service then
starts four stacks at a time. Inside a stack it goes one container at a time:
start, wait until healthy (at most 3 minutes), next. Before every start it
waits until the CPU and the SD card are at least half idle and 500 MB of
memory is available (at most 1 minute).

- **Order:** Pi-hole, Traefik, Infisical, Vaultwarden, Home Assistant, ntfy, Vikunja and
  SparkyFitness first, then the rest by name. Inside a stack it follows
  `depends_on`. To change it, edit `FIRST` and `LAST` in the script and install
  again.
- **Uptime Kuma and then Komodo come last**, when everything else is up. Komodo
  sends an alert for every stack it sees coming up; when it started earlier, one
  reboot sent 17 of them to ntfy. If you need Komodo sooner:
  `sudo docker start komodo-mongo komodo-core komodo-periphery`.
- **New stacks** need nothing. Keep `restart: unless-stopped`: Docker still
  restarts a container that crashes.
- **Stopped by hand stays stopped**, the same as without this.
- **A container that can't start** is tried three times. The others don't wait
  for it. The service then shows as failed in `systemctl --failed`.

```bash
sudo pi-staged-start plan              # the order, changes nothing
journalctl -b -u pi-staged-start       # what happened at this boot, with times
```

**Undo:** `sudo systemctl disable pi-staged-start.service`. From the next boot
Docker starts everything itself again.

**Docker upgrades:**

- `dockerd --restart=false` is an old option that Docker calls deprecated.
  Before every start, `pi-staged-start check` tests that Docker still accepts
  it. If not, Docker starts everything itself, as before.
- `docker-staged-start.conf` repeats the `ExecStart` line of Docker's own
  `docker.service`. If an upgrade changes that line, change it here too.

**Not covered:** if the Docker process itself is killed (not restarted), Docker
marks all containers as stopped by hand and none come back. Docker does that
without this setup too. Start them with `docker start <names>`.
