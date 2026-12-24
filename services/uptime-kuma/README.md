# Uptime Kuma: uptime monitoring on the Pi

`https://uptime-kuma.pi.sniperoo.app`, tailnet only, behind the Pi's
Traefik (route file `services/traefik/dynamic/uptime-kuma.yaml`). Komodo
stack `uptime-kuma` deploys this folder. It watches the Pi's own services
now, and the niche-sites websites once they exist. Alerts go to ntfy
(topic `alerts-uptime`).

The monitors are files in [`monitors/`](monitors/), one per monitor.
AutoKuma, a second container in the stack, creates, updates and deletes
them in Uptime Kuma to match. Adding a service is adding a file.

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `uptime-kuma` | `louislam/uptime-kuma:2.5.13-slim-rootless` | 65522 | `proxy`, `egress`, `kuma` | `/srv/uptime-kuma/data` (SQLite `kuma.db`) |
| `autokuma` | `ghcr.io/bigboot/autokuma:2.1.0-rc.2` | 65521 | `kuma` | `/srv/uptime-kuma/autokuma` (its id map) |

- Images are pinned by multi-arch digest; both containers are `read_only`
  with `cap_drop: ALL`.
- **Slim:** no embedded MariaDB (SQLite is enough here) and no Chromium,
  so no "Browser Engine" monitors.
- **No ICMP ping:** without `NET_RAW`, `ping` fails ("operation not
  permitted"). Use HTTP or TCP monitors.
- The log line `Failed to start nscd` is expected (no root); it only means
  no DNS cache daemon.
- v3 is in beta; stay on 2.x until it is stable.
- **AutoKuma** has no Docker socket and no internet: its only network,
  `kuma`, is internal and shared with Uptime Kuma alone. It logs in as the
  admin, with the password and the TOTP secret from Infisical
  (`/uptime-kuma`), since Uptime Kuma has one user and no API keys for
  this. Those two together bypass 2FA, so they live only in Infisical,
  Vaultwarden and the running container's environment (root only).
- AutoKuma touches only what it created; monitors made by hand in the UI
  stay as they are. A manual monitor suits checks that need a secret, such
  as a push URL: this repo is public.

## Adding a service

For every new service on the Pi:

1. A monitor file in `monitors/` (below).
2. An entry in Glance's `services/glance/config/widgets/monitor.yml`, with
   the same check URL.

Both go in the same PR as the service. After the merge, deploy
`uptime-kuma` **and** `glance` (or just Pull them), not only the new
service: each stack has its own clone of the repo. Komodo updates the clone
in place, AutoKuma reads the folder every 5 s and creates the monitor, and
Glance reloads its config by itself.

## Monitor files

The file name, minus `.toml`, is the monitor's AutoKuma id; renaming a file
deletes the monitor and creates a new one, without its history. Fields are
Uptime Kuma's own, in snake_case, plus AutoKuma's `*_name` references,
which take AutoKuma ids (file names), not display names:

```toml
# What it checks and why this URL.
type = "http"                 # or keyword, port, dns, json-query, ...
name = "n8n"                  # display name
url = "http://n8n:5678/healthz/readiness"
parent_name = "pi"            # the group in pi.toml
notification_name_list = ["notify-ntfy"]
interval = 60
retry_interval = 60
max_retries = 2               # alert after the third failure in a row
```

- **Pi services:** check the container by name over the `proxy` network,
  on the path its own healthcheck uses. The `*.pi.sniperoo.app` names
  can't be checked from inside the Pi: they resolve to the tailnet IP, and
  Traefik refuses TLS without a matching name (`sniStrict`).
- **Public websites** (the niche sites): `type = "http"` on the real URL
  with `expiry_notification = true`, and no `parent_name`, or a group of
  their own. They go out through the `egress` network.
- `pi.toml` is the group. `notify-ntfy.toml` is the ntfy notification,
  marked default, so monitors made by hand get it ticked too. Its `config`
  must keep `applyExisting`, see the comment in the file.
- A deleted file's monitor goes, with its history, after an hour
  (`AUTOKUMA__DELETE_GRACE_PERIOD`); bring the file back before then and
  nothing happens.
- AutoKuma doesn't put monitors on status pages by name, so status pages
  stay manual.

Field names: AutoKuma's docs list them by type
(https://github.com/BigBoot/AutoKuma). A misspelled field is ignored
without a warning, so look at the new monitor in the UI once.

## Dead man's switch

If Uptime Kuma, the Pi, its power or the home internet is down, no ntfy
alert can go out. So the monitor "Dead man's switch" requests a ping URL at
healthchecks.io every minute, and healthchecks.io sends an email when the
pings stop.

- **healthchecks.io:** check "Uptime Kuma on the Pi", period 5 minutes,
  grace time 5 minutes. The email comes about 10 minutes after the last
  ping, so a normal reboot (under 3 minutes) stays quiet. A second email
  comes when the pings are back.
- **Uptime Kuma:** made by hand in the UI, because the ping URL is a secret
  and this repo is public: type HTTP(s), interval 60, retries 4, ntfy on,
  "Domain Name Expiry Notification" off. If ntfy reports this monitor down,
  the Pi is up but can't reach healthchecks.io.
- It doesn't notice when only ntfy is broken: Uptime Kuma keeps pinging, and
  its alert about ntfy goes to ntfy.
- For planned downtime, press **Pause** on the check at healthchecks.io
  **after** the Pi is off. Any ping ends the pause, so pausing earlier has no
  effect, and the check starts again by itself when the Pi is back.
- To test it, pause the monitor in Uptime Kuma, wait for the email, then
  resume it.

## First deploy

On a fresh Pi (after a restore from backup, the account, 2FA and AutoKuma's
database come back with `/srv`; skip steps 4–6 and 8).

1. On the Pi, make the data folders and the dump folder:

   ```sh
   sudo install -d -o root -g root -m 0700 /srv/uptime-kuma
   sudo install -d -o 65522 -g 65522 -m 0700 /srv/uptime-kuma/data
   sudo install -d -o 65521 -g 65521 -m 0700 /srv/uptime-kuma/autokuma
   sudo bash /home/serbog/backup-setup/setup/backup-host.sh prep uptime-kuma:65522
   ```

2. Infisical, Homelab → prod → folder `/uptime-kuma`: pick the admin
   username and password now and save them as `UPTIME_KUMA_USERNAME` and
   `UPTIME_KUMA_PASSWORD` (and in Vaultwarden).
3. Deploy the `traefik` stack (new route file), then `uptime-kuma`.
4. Open the URL **right away** and create the admin account with that
   username and password. Until you do, anyone who reaches the page can.
5. Settings → **Security** → two-factor authentication: before you scan
   the QR code, press **Show URI** and copy the `secret=` value from it.
   Save it in Infisical as `UPTIME_KUMA_MFA_SECRET` and in Vaultwarden.
6. Settings → **Reverse Proxy**: Trust Proxy **Yes** (Traefik sets
   `X-Forwarded-For`).
7. Deploy `uptime-kuma` again, so AutoKuma gets the secret. Within a
   minute the group "Pi services" appears with its monitors, and the
   notification "ntfy alerts-uptime".
8. Settings → Notifications → "ntfy alerts-uptime" → **Test**.

## Backups

The `backup-pi` stack's `dump-uptime-kuma` job copies the database every
night with `VACUUM INTO` (same image and uid, no network), and restic
uploads the copy plus the rest of `data/`. The live `kuma.db` and its
`-wal`/`-shm` files are excluded (`services/backup/excludes/pi.txt`).
Restoring: `services/backup/README.md`.

AutoKuma's database in `/srv/uptime-kuma/autokuma` is backed up as plain
files. It changes only when a monitor file does, so the nightly copy
matches the nightly dump. If it is lost or out of step, AutoKuma creates
every monitor again next to the old ones: delete the old copies in the UI
(the ones it doesn't update).

## Upgrades

- **Uptime Kuma:** bump the tag and digest here **and** in
  `dump-uptime-kuma` (`services/backup/pi.yaml`), then bump the
  `backup-pi` stack's `commit` in `main.toml`, as for every backup change.
  Uptime Kuma migrates its database at start; the nightly dump has the
  previous state. AutoKuma speaks its socket.io API, so check
  `docker logs autokuma` after the upgrade.
- **AutoKuma:** on 2.1.0-rc.2 because 2.0.0 can create duplicate monitors
  and fails on monitors with notifications. Move to 2.1.0 when it is
  released.

## Troubleshooting

`docker logs autokuma`:

- `the server is expecting a username/password, but none was provided`:
  the `/uptime-kuma` secrets are missing; check Infisical and redeploy.
- `The length of the shared secret MUST be at least 128 bits. 0 bits`:
  `UPTIME_KUMA_MFA_SECRET` is empty.
- `Updating notification: notify-ntfy` every 5 s: the notification's
  `config` in the file has a key more or less than Uptime Kuma stores.
  Compare it with what the UI saves and add the missing key.
- `No monitor named pi could be found` at the first start only: the group
  is created in the same pass; harmless.
- `The server rejected the login: authInvalidToken` once, right after a
  restart: Uptime Kuma refuses a TOTP code that was just used, and AutoKuma
  retries with the next one. Every time: the MFA secret is wrong.
