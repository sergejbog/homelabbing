# glance: the Pi's dashboard

`https://glance.pi.sniperoo.app`, tailnet only, behind the Pi's Traefik
(route file `services/traefik/dynamic/glance.yaml`). Komodo stack `glance`
deploys this folder; config changes go live on the next deploy of the stack.

## Secrets: Infisical, Homelab → prod → `/glance`

The stack's `pre_deploy` writes them to `.env` (`scripts/fetch-secrets-pre-deploy.sh
glance`), compose passes them to the container, and `post_deploy` deletes
the file. A change in Infisical goes live on the next **Deploy** of the stack
(a restart is not enough).

| Key | Value |
|---|---|
| `GLANCE_SECRET_KEY` | session signing key: 64 random bytes, base64 |
| `GLANCE_ADMIN_PASSWORD_HASH` | bcrypt hash of the password of user `admin` |
| `GLANCE_EMAIL_SECOND`, `GLANCE_EMAIL_THIRD`, `GLANCE_EMAIL_FOURTH` | titles of the Gmail bookmarks |

They end up as container env vars, visible in `docker inspect` and in
Komodo's container view. Keep that in mind before adding a key that unlocks
something else (use a read-only one).

`DOMAIN_NAME` is set in the compose file (`pi.sniperoo.app`); it is not a
secret.

## Gotcha: variables in comments

Glance fills in `${...}` on every line of an included file, comments too. An
unset variable stops Glance from starting. To turn a widget off, comment out
its `$include:` line in `home.yml`, and keep widgets that need extra
variables in their own file.

## Widgets that are off

Commented out in `home.yml`. To turn one on, add its keys to Infisical
`/glance`, uncomment the include, and deploy.

- `widgets/uptime-kuma.yml`: reads the status page `homepage` from
  `http://uptime-kuma:3001`. No keys, but the status page has to be made
  and kept up to date by hand in Uptime Kuma (AutoKuma can't place
  monitors on one by name). `widgets/monitor.yml` already checks every Pi
  service itself.
- `widgets/grafana.yml`: an iframe of a Grafana public dashboard. Key:
  `GRAFANA_PUBLIC_DASHBOARD_ID`: share a dashboard publicly in the Pi's
  Grafana (`services/grafana`) and use the id from its link.
- `widgets/komodo.yml`: keys `KOMODO_API_KEY` and `KOMODO_API_SECRET`. The
  API calls go to `http://komodo-core:9120` over the `proxy` network; the
  links point at `https://komodo.pi.sniperoo.app`. Use a service user with
  read access only:
  1. Komodo → Settings → Users → **New Service User**, e.g. `glance`.
  2. Give it **Read** on stacks and servers (Settings → User Groups: a
     group with `Read` on all Stacks and Servers, the user added to it).
  3. On the user's page, **Create Api Key**; put the key and secret in
     Infisical Homelab → prod → `/glance`.
  4. Uncomment the include in `home.yml` (a PR), then deploy `glance`.
