# Uptime Kuma: uptime monitoring on the Pi

`https://uptime-kuma.pi.sniperoo.app`, tailnet only, behind the Pi's
Traefik (route file `services/traefik/dynamic/uptime-kuma.yaml`). Komodo
stack `uptime-kuma` deploys this folder. It watches the Pi's own services
now, and the niche-sites websites once they exist. Alerts go to ntfy.

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `uptime-kuma` | `louislam/uptime-kuma:2.5.13-slim-rootless` | 65522 | `proxy`, `egress` | `/srv/uptime-kuma/data` (SQLite `kuma.db`) |

- The image is pinned by multi-arch digest; the container is `read_only`
  with `cap_drop: ALL`.
- **Slim:** no embedded MariaDB (SQLite is enough here) and no Chromium,
  so no "Browser Engine" monitors.
- **No ICMP ping:** without `NET_RAW`, `ping` fails ("operation not
  permitted"). Use HTTP or TCP monitors.
- The log line `Failed to start nscd` is expected (no root); it only means
  no DNS cache daemon.
- v3 is in beta; stay on 2.x until it is stable.

## First deploy

1. On the Pi, make the data folder and the dump folder:

   ```sh
   sudo install -d -o root -g root -m 0700 /srv/uptime-kuma
   sudo install -d -o 65522 -g 65522 -m 0700 /srv/uptime-kuma/data
   sudo bash /home/serbog/backup-setup/setup/backup-host.sh prep uptime-kuma:65522
   ```

2. Deploy the `traefik` stack (new route file), then `uptime-kuma`.
3. Open the URL **right away** and create the admin account. Until you do,
   anyone who reaches the page can. Save the password in Vaultwarden.
4. Settings → **Security**: turn on two-factor authentication.
5. Settings → **Reverse Proxy**: Trust Proxy **Yes** (Traefik sets
   `X-Forwarded-For`).
6. Settings → **Notifications** → Setup Notification:
   - type **ntfy**, server URL `http://ntfy:8080`, topic `alerts-uptime`,
     priority 4, authentication **None** (anyone may publish to
     `alerts-*`, see `services/ntfy/README.md`);
   - tick **Default enabled** and **Apply on all existing monitors**;
   - Test.

## Monitors to add

Uptime Kuma checks the containers directly on the `proxy` network. The
`*.pi.sniperoo.app` names can't be checked from inside the Pi: they
resolve to the tailnet IP, and Traefik refuses TLS without a matching
name (`sniStrict`).

| Name | Type | URL |
|---|---|---|
| Traefik | HTTP | `http://traefik:8082/ping` |
| Vaultwarden | HTTP | `http://vaultwarden:8080/alive` |
| Infisical | HTTP | `http://infisical-backend:8080/api/status` |
| Komodo | HTTP | `http://komodo-core:9120` |
| n8n | HTTP | `http://n8n:5678/healthz` |
| Glance | HTTP | `http://glance:8080/api/healthz` |
| BookOrbit | HTTP | `http://bookorbit:3000` |
| Home Assistant | HTTP | `http://home-assistant:8123` |
| ntfy | HTTP keyword `"healthy":true` | `http://ntfy:8080/v1/health` |

For public websites (the niche sites), use HTTP(s) monitors on the real
URL and tick **Certificate Expiry Notification**. They go out through the
`egress` network.

**Glance:** a status page with the slug `homepage` makes Glance's existing
widget work: uncomment `$include: ./widgets/uptime-kuma.yml` in
`services/glance/config/home.yml`.

## Backups

The `backup-pi` stack's `dump-uptime-kuma` job copies the database every
night with `VACUUM INTO` (same image and uid, no network), and restic
uploads the copy plus the rest of `data/`. The live `kuma.db` and its
`-wal`/`-shm` files are excluded (`services/backup/excludes/pi.txt`).
Restoring: `services/backup/README.md`.

## Upgrades

Bump the tag and digest here **and** in `dump-uptime-kuma`
(`services/backup/pi.yaml`), then bump the `backup-pi` stack's `commit` in
`main.toml`, as for every backup change. Uptime Kuma migrates its database
at start; the nightly dump has the previous state.
