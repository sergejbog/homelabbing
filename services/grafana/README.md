# Grafana: logs, metrics and traces on the Pi

`https://grafana.pi.sniperoo.app`, tailnet only, behind the Pi's Traefik
(route file `services/traefik/dynamic/grafana.yaml`). Komodo stack
`grafana` deploys this folder. It collects every container's logs and the
Pi's own numbers (CPU, memory, SD card, temperature, network), and it can
take traces and metrics from services that send OpenTelemetry.

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `grafana` | `grafana/grafana:13.4.0` | 65518 | `proxy`, `egress`, `monitoring` | `/srv/grafana/grafana` (SQLite `grafana.db`, plugins) |
| `loki` | `grafana/loki:3.7.11` | 65517 | `monitoring` | `/srv/grafana/loki`, 14 days |
| `mimir` | `grafana/mimir:3.2.7` | 65516 | `monitoring` | `/srv/grafana/mimir`, 30 days |
| `tempo` | `grafana/tempo:3.1.2` | 65515 | `monitoring` | `/srv/grafana/tempo`, 7 days |
| `otel-collector` | `otel/opentelemetry-collector-contrib:0.167.0` | 0, no capabilities | `monitoring`, `otlp` | `/srv/grafana/otel-collector` (read positions) |
| `node-exporter` | `prom/node-exporter:v1.13.1` | 65534 | host | none |

- Images are pinned by multi-arch digest. Every container is `read_only`
  with `cap_drop: ALL`.
- **Loki, Mimir and Tempo have no login.** They are only on `monitoring`,
  an internal network that Grafana and the collector share. Never put them
  on `proxy` or publish a port: anyone who reached Loki could read every
  container's logs.
- Grafana is the only door. It has one account, the admin (no sign-up, no
  other users), because the logs can hold anything a service prints.
- **The old Sniperoo dashboards are not here.** They need Sniperoo's
  database and logs, which stay off the Pi. This is a fresh Grafana.
- The built-in data sources nobody uses are switched off
  (`GF_PLUGINS_DISABLE_PLUGINS`): each one runs its own process, and
  together they doubled Grafana's memory. To use one, remove it from that
  list.
- Grafana has `egress` to install its log, trace and metric browser apps
  (Explore → Drilldown) and the SQLite plugin on the first start.

## Dashboards

The JSON files in `dashboards/`; a folder there is a folder in Grafana.

- **Node Exporter Full**: the Pi itself.
- **Websites → All websites**: every website side by side, by date and by
  age, and whether each one is on track.
- **Websites → One website**: pick one at the top. Google, visitors,
  crawlers, Bing and offers.
- **Clips → Clips**: short video clips by channel, platform, style and paid
  campaign. Choose them at the top; a click on a style shows only its clips.

These three read the SQLite file of the `site-stats` stack
(`services/site-stats`), mounted read-only, through the community plugin
`frser-sqlite-datasource`. To change one, edit it in Grafana, copy its JSON
(Export) over the file here and open a pull request.

"All websites" gives each website its own color, in the order of their
launch, for up to eight. More need another slot in each chart. "Clips" does
the same for channels and styles, in the order of their first clip.

## How data gets in

- **Container logs.** The collector reads Docker's log files
  (`/var/lib/docker/containers`, read-only) and sends them to Loki. A
  container's name comes from its logging option `tag: "{{.Name}}"`, which
  every Pi stack sets. A container started before that option shows up by
  its short id; deploying its stack once fixes that. In Grafana: Explore →
  Loki, `{service_name="vaultwarden"}`, or Drilldown → Logs.
- **The collector runs as root** because those log files are root-only.
  Without capabilities, root can read root's own files and nothing more.
  But that folder also holds each container's `config.v2.json`, which
  includes its environment, secrets too. That's why the collector has no
  shell, no internet and no published port. The Docker socket would
  give much more (root on the Pi), so it isn't used.
- **Pi metrics.** node-exporter runs on the host network, so it sees the
  Pi's real network traffic, and listens only on `10.91.0.1:9100`, the
  `monitoring` bridge's own address. A ufw rule lets the collector in
  (first deploy, step 1). The collector scrapes it every 60 s into Mimir.
  Dashboard: **Node Exporter Full** (grafana.com 1860, revision 46).
- **Traces and OpenTelemetry.** Nothing sends any yet. A service that
  should: add the external network `otlp` to it and send OTLP to
  `http://otel-collector:4318` (HTTP) or `otel-collector:4317` (gRPC).
  `otlp` reaches only the collector, not Loki, Mimir or Tempo. Tempo also
  turns traces into request-rate and latency metrics in Mimir.

## Memory and the SD card

Measured on the PC under Pi limits (4 CPUs), with the server dashboard
open: Grafana about 270 MB, the collector 85, Loki 75, Mimir 60, Tempo 45,
node-exporter 13. The SQLite plugin adds about 40 to Grafana. Mimir grows over the first hours as its in-memory head
fills; `mem_limit` and `GOMEMLIMIT` cap each one.

Everything lands on the SD card. To keep writes low: metrics every 60 s,
Loki chunks kept open up to 2 hours, and no self-monitoring of the stack.
Check after a week: `sudo du -sh /srv/grafana/*`.

## First deploy

1. On the Pi, also make `/srv/site-stats` (`services/site-stats/README.md`), then:

   ```sh
   sudo install -d -o root -g root -m 0700 /srv/grafana
   sudo install -d -o 65518 -g 65518 -m 0700 /srv/grafana/grafana
   sudo install -d -o 65517 -g 65517 -m 0700 /srv/grafana/loki
   sudo install -d -o 65516 -g 65516 -m 0700 /srv/grafana/mimir
   sudo install -d -o 65515 -g 65515 -m 0700 /srv/grafana/tempo
   sudo install -d -o root -g root -m 0700 /srv/grafana/otel-collector
   sudo ufw allow in on br-monitoring to 10.91.0.1 port 9100 proto tcp comment 'grafana: node-exporter'
   sudo bash /home/serbog/backup-setup/setup/backup-host.sh prep grafana:65518
   ```

2. Infisical, Homelab → prod → folder `/grafana`, and Vaultwarden:
   - `GRAFANA_ADMIN_PASSWORD`: the password of the `admin` login.
   - `GRAFANA_SECRET_KEY`: `openssl rand -hex 32`. It encrypts the
     data source passwords saved in `grafana.db`. **Never change it**:
     the saved passwords would become unreadable.

   Without either one, Grafana refuses to start, so it can never come up
   with the default `admin`/`admin`.
3. Merge, then Execute the `pi` sync. Deploy `traefik` (new route file),
   then `grafana`.
4. Pull `uptime-kuma` and `glance` (each has its own clone of the repo):
   the monitor and the Glance entry appear.
5. Log in as `admin`. Dashboards → **Node Exporter Full**.
6. Whenever convenient, deploy the other Pi stacks once, so that their
   logs get names instead of ids (above). It recreates their containers:
   a few seconds of downtime each.

The admin password is read on the first start only; later, change it in
the UI (and in Infisical and Vaultwarden, to keep them in step).

## Backups

The `backup-pi` stack's `dump-grafana` job copies `grafana.db` every night
with `VACUUM INTO`. That covers the admin account, dashboards made in the
UI, alert rules and settings. Dashboards and data sources in this folder
come from git. Logs, metrics and traces are **not** backed up
(`services/backup/excludes/pi.txt`): they only describe the past, and they
are the bulk of it. Restoring: `services/backup/README.md`.

## Upgrades

- Bump the tag and digest here. Grafana migrates `grafana.db` at start;
  the nightly dump has the previous state.
- Loki, Mimir and Tempo keep their data across minor versions. Read the
  release notes before a major one: Mimir 3 and Tempo 3 dropped settings
  that 2.x configs used (see the comments in `config/`).
- The SQLite plugin's version is in `GF_PLUGINS_PREINSTALL`.
- node-exporter: also check that the dashboard's panels still find their
  metrics.

## Troubleshooting

- **The dashboards for websites and clips say the plugin is missing:**
  Grafana couldn't download it (`docker logs grafana`, "plugin"). Restarting
  it tries again.
- **Node Exporter Full is empty, `up{job="node"}` is 0:** the ufw rule is
  missing (`sudo ufw status | grep 9100`), or node-exporter isn't running
  (`docker logs node-exporter`).
- **Logs show ids instead of names:** that stack hasn't been deployed
  since the `tag` option was added.
- **No logs at all:** `docker logs otel-collector`. `permission denied` on
  `/var/lib/docker/containers` means it doesn't run as uid 0.
- **Loki: "error getting ingester clients: empty ring"** once at start is
  harmless.
- **Mimir: "-blocks-storage.backend=filesystem is for development"** is a
  warning for clusters. One Pi with one copy is what this is.
