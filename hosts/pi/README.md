# Host settings of the Pi

Settings of the Raspberry Pi itself, outside any stack. Komodo doesn't touch
this folder: `install.sh` copies the files into place, by hand.

| File | Goes to | What it does |
|---|---|---|
| `pi-staged-start.py` | `/usr/local/sbin/pi-staged-start` | starts the containers a few at a time |
| `pi-staged-start.service` | `/etc/systemd/system/` | runs it whenever Docker has started |
| `docker-staged-start.conf` | `/etc/systemd/system/docker.service.d/20-pi-staged-start.conf` | tells Docker not to start them itself |
| `journald-persistent.conf` | `/etc/systemd/journald.conf.d/50-persistent.conf` | keeps the system log on the SD card (at most 200 MB) |
| `swap-size.conf` | `/etc/rpi/swap.conf.d/10-zram-size.conf` | 3 GB of compressed swap instead of 2 GB |

## Install

From this folder on the PC, in PowerShell:

```powershell
scp.exe -r . pi:/home/serbog/hosts-pi
ssh.exe -t pi sudo bash /home/serbog/hosts-pi/install.sh
```

It restarts nothing; the staged start and the swap size apply at the next boot.

## Staged start

Docker starts every `unless-stopped` container at the same moment. With 35 of
them on 4 GB of RAM and an SD card, a boot can overload the Pi, and the
hardware watchdog resets it when systemd hangs for a minute.

With this installed, Docker starts none of them at boot. The service then
starts four stacks at a time. Inside a stack it goes one container at a time:
start, wait until healthy (at most 3 minutes), next. Before every start it
waits until the CPU and the SD card are at least half idle and 500 MB of
memory is available (at most 1 minute).

- **Order:** Traefik, Infisical, Vaultwarden, Home Assistant, ntfy, Vikunja and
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
