# Homelab

Everything that runs on my home server, a Raspberry Pi 5 with 4 GB of RAM: 22 Docker Compose stacks with 39 containers. The files in this repo are what runs. [Komodo](https://komo.do/) deploys them, and changes go through pull requests.

The services are only reachable over my private [Tailscale](https://tailscale.com/) network. No router port is open. The only exceptions are two small gateways for Claude, described under [Security](#security), and Pi-hole's DNS port, which is open to my home network.

## What runs here

| Stack | What it does |
|---|---|
| [`traefik`](services/traefik) | Reverse proxy, with one wildcard certificate for all services |
| [`infisical`](services/infisical) | Stores the secrets of the other stacks |
| [`openbao`](services/openbao) | Takes that over, one stack at a time, because it needs far less memory |
| [`vaultwarden`](services/vaultwarden) | Password manager |
| [`pihole`](services/pihole) | Blocks ads and trackers for every device at home |
| [`home-assistant`](services/home-assistant) | Smart home |
| [`n8n`](services/n8n) | Workflow automation |
| [`vikunja`](services/vikunja) | Tasks and projects, with a few additions of my own to its web page |
| [`sparkyfitness`](services/sparkyfitness) | Calorie and fitness tracker |
| [`bookorbit`](services/bookorbit) | Book and comic library |
| [`koreader-updates`](services/koreader-updates) | Delivers plugins to my Kindle |
| [`filebrowser`](services/filebrowser) | Cloud drive on a USB disk |
| [`reactive-resume`](services/reactive-resume) | Resume builder |
| [`glance`](services/glance) | Dashboard, with controls for the smart home |
| [`grafana`](services/grafana) | Logs, metrics and traces: Grafana, Loki, Mimir, Tempo and an OpenTelemetry collector |
| [`clip-maker`](services/clip-maker) | The short clips that a program on my PC makes: watch, publish, and its switch |
| [`laptop-sensors`](services/laptop-sensors) | Temperatures and health of my laptop, which sends them itself |
| [`site-stats`](services/site-stats) | Collects the search and visitor numbers of my websites for Grafana |
| [`uptime-kuma`](services/uptime-kuma) | Uptime checks, defined as files |
| [`ntfy`](services/ntfy) | Push notifications for all alerts |
| [`vikunja-mcp`](services/vikunja-mcp) | Lets Claude reach Vikunja from the web and the phone |
| [`sparkyfitness-mcp`](services/sparkyfitness-mcp) | The same for SparkyFitness |

A 23rd stack, [`backup`](services/backup), holds the nightly backup jobs. Most folders have a README with the setup, the reasons behind it and the first deploy.

## How it fits together

```mermaid
flowchart LR
    devices["My devices"] -->|Tailscale| traefik["Traefik"]
    claude["Claude"] -->|Tailscale Funnel| gateways["MCP gateways"]
    traefik --> services["Services"]
    gateways --> services
    git["This repo"] --> komodo["Komodo"]
    infisical["Infisical and OpenBao"] -->|secrets| komodo
    komodo -->|deploys| services
    services -->|logs| grafana["Grafana stack"]
    services -->|nightly backup| b2["Backblaze B2"]
```

- **Routing:** each service has one route file in [`services/traefik/dynamic`](services/traefik/dynamic). Traefik reaches the containers over an internal Docker network, `proxy`, that has no internet access.
- **Deploying:** [`main.toml`](main.toml) lists every stack, scheduled job and alert for Komodo.
- **The Pi itself:** [`hosts/pi`](hosts/pi) has the settings outside Docker: swap, the system log, its DNS servers, remounting USB drives, and a staged start that brings the containers up a few at a time after a reboot.

## Security

- **Private by default.** Traefik listens only on the Pi's Tailscale address. The two MCP gateways are public because Claude's apps connect from Anthropic's servers. Each one allows a single path, only from Anthropic's addresses, and still needs a personal API key.
- **Locked-down containers.** Images are pinned by digest. Containers have a memory limit, no Linux capabilities and no way to gain new privileges. Two have some: the upload job for the backups, to read every file, and Pi-hole's start script, which drops them before the DNS server runs. Except for Home Assistant and Pi-hole, they also have a read-only filesystem. Nearly all run as their own non-root user.
- **No Docker socket** in any of these stacks, because access to it means root on the server.
- **Separate networks.** Postgres and Redis sit on internal networks, reachable only by their own app and the backup job.
- **No automatic deploys.** Git webhooks are off, so a push to this repo changes nothing on the Pi until I deploy it.
- **Backups that can't be deleted from the server.** See [Backups](#backups).

## Making a change

1. Open a pull request and merge it.
2. If `main.toml` changed, run the `pi` resource sync in Komodo: review the changes, then **Execute**.
3. Deploy the stack in Komodo. A new or changed route needs a deploy of `traefik`.

### Adding a service

1. Add `services/<name>/` with a compose file and a README.
2. Add a route file in `services/traefik/dynamic/` ([how](services/traefik/README.md#adding-a-route)).
3. Add the stack to `main.toml`. If it has secrets, see [below](#secrets).
4. Add a monitor in `services/uptime-kuma/monitors/` and an entry in Glance's `monitor.yml` ([how](services/uptime-kuma/README.md#adding-a-service)).
5. If it has a database, add a dump job to the backups ([how](services/backup/README.md#changing-the-backup-logic)).
6. After the merge, sync and deploy the new stack, `traefik`, `uptime-kuma` and `glance`.

## Secrets

This repo is public, so no secret belongs in it. Most are in [Infisical](https://infisical.com/), in a folder named after the stack, and are fetched right before a deploy. A few that are needed before Infisical runs, such as its own keys, are root-only files on the Pi.

I'm moving them to [OpenBao](services/openbao), one stack at a time. So far that is `koreader-updates`. For the deploys nothing else changes: the same script knows which stack reads from where.

[`fetch-secrets-pre-deploy.sh`](scripts/fetch-secrets-pre-deploy.sh) fetches them in one of two ways:

| | As files (preferred) | As a `.env` |
|---|---|---|
| Used by | `n8n`, `sparkyfitness`, `site-stats` | the other stacks with secrets |
| Command | `fetch-secrets-pre-deploy.sh <stack> --files KEY...` | `fetch-secrets-pre-deploy.sh <stack>` |
| Where they go | `/etc/komodo/secrets/<stack>/KEY`, mounted with `secrets:` | `.env` next to the compose file, deleted after the deploy |
| Visible in `docker inspect` | no | yes |

Things to know:

- **Files need an image that can read them** (`*_FILE` variables).
- **After changing a value that is read from a file,** deploy and then restart the stack. Compose doesn't notice that only the content changed.
- **When moving a stack to files,** run the resource sync before the deploy. Otherwise Docker mounts empty folders in their place.
- **Every stack with secrets needs these two lines in `main.toml`.** Komodo logs the output of `docker compose config` on every deploy, and without them the log contains the values:

  ```toml
  compose_cmd_wrapper = "[[COMPOSE_COMMAND]] --no-interpolate --no-env-resolution"
  compose_cmd_wrapper_include = ["config"]
  ```

## Backups

Komodo runs them every night: consistent database dumps at 03:30, then an encrypted [restic](https://restic.net/) upload to Backblaze B2 at 04:00. A check on Sundays reads back 10% of the data.

The Pi's key can't delete anything, and B2 keeps every upload for at least 30 days, even if someone takes over the server. Old backups are cleaned up from my PC, never from the Pi.

[`services/backup`](services/backup) explains the design and how to restore each service.

## Monitoring and alerts

- **Uptime Kuma** checks the services. The checks are files in this repo.
- **Grafana** has the logs of every container and the Pi's CPU, memory, disk, temperature and network. It also shows how my websites do in Google, Bing and with visitors.
- **Komodo** reports failed backups and stacks that go down.
- **ntfy** sends the alerts from Uptime Kuma and Komodo to my phone.
- **healthchecks.io** emails me if the Pi itself goes silent, since ntfy runs on it too.

## Rebuilding the Pi

The order matters, because each step needs the one before it:

1. Raspberry Pi OS, Docker and Tailscale, then the settings in [`hosts/pi`](hosts/pi).
2. The data from the last [backup](services/backup/README.md#restoring).
3. Traefik and Infisical, started by hand. Every stack with secrets depends on Infisical.
4. Komodo, also by hand, connected to this repo.
5. The resource sync, then the remaining stacks from Komodo.

This is only the outline. Komodo's own compose file and the scripts for the first setup are not in this repo.

## What else is in this repo

This homelab used to run on more servers. The files from that time are still here for reference. They are not deployed or maintained:

- the folders in `services/` that aren't in the table above, `services/komodo` included
- [`ansible/`](ansible), which set up those servers
- in [`scripts/`](scripts), everything except `fetch-secrets-pre-deploy.sh` and `cleanup-secrets-post-deploy.sh`

## License

[MIT](LICENSE): use anything here as you like, just keep the license notice. These parts come from or build on other projects and keep their licenses:

| Files | From | License |
|---|---|---|
| `services/grafana/dashboards/node-exporter-full.json` | [rfmoz/grafana-dashboards](https://github.com/rfmoz/grafana-dashboards) | Apache-2.0 |
| `services/node-exporter/node_exporter` | [prometheus/node_exporter](https://github.com/prometheus/node_exporter) | Apache-2.0 |
| `services/komodo/` | [moghtech/komodo](https://github.com/moghtech/komodo) | GPL-3.0 |
| `services/koreader-updates/config/patches/` | changes to the [BookOrbit](https://github.com/bookorbit/bookorbit) plugin | AGPL-3.0 |
| `services/job-ops` (a link to another repo) | [job-ops](https://github.com/sergejbog/job-ops) | see that repo |

The services themselves have their own licenses too.
