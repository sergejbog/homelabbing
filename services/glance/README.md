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

## Home controls (lights, air purifier, vacuum presets)

The "Home" cards at the top of the left column: `config/widgets/home-controls.yml`
lists the entities, `assets/home-controls.js` is the widget, `assets/user.css`
styles it (one card each for lights, air purifier and vacuum).

A phone shows one column at a time and starts with the middle one: the left
dot at the bottom opens this one. The widget also fits the middle column: move
its `$include:` line in `home.yml`.

- **Sign-in, once per device.** The browser talks to Home Assistant
  (`https://ha.pi.sniperoo.app`) directly, as the person who signed in, and
  keeps its own refresh token in localStorage. There is no Home Assistant
  token in this repo, in Infisical or in the container. Any script running on
  the Glance site could read that token, so don't add widgets that load
  third-party JavaScript.
- **Glance inside a frame** (a Firefox new tab extension, for example): Home
  Assistant refuses to be framed, so *Sign in* opens a small window instead,
  and `assets/home-controls-signed-in.html` passes the result back. A frame can
  have its own storage, so it may need its own sign-in, apart from a normal
  Glance tab in the same browser.
- **To sign a device out:** Home Assistant → your profile → Security → Refresh
  tokens → delete the one for `https://glance.pi.sniperoo.app/`. A token
  unused for 90 days expires by itself.
- **Presets** are the Home Assistant scripts `script.vacuum_*`. The first tap
  shows what the preset does, the second one within 5 seconds starts it. A
  double click counts as one tap.
- **Light names** link to the light in Home Assistant, for colours.
- **Air purifier modes:** Sleep is the preset `Silent`, 1 to 3 are the fan
  levels (preset `Fan`), Manual is the preset `Favorite` with the favourite
  level set in Home Assistant. Picking one doesn't pause the automation, so it
  lasts until the automation next changes the level. They are off while the
  purifier is off.
- **Pause auto / Resume auto** pauses or resumes the Home Assistant automation
  "Air purifier: level by PM2.5", not the purifier. It stays paused until
  someone resumes it, and resuming sets the right level straight away.
- **After changing `home-controls.js`,** raise `?v=` in `glance.yml`: browsers
  may keep the old file for 2 hours.

## Laptop

The "Laptop" card below the Pi's: `config/widgets/laptop-sensors.yml`,
`assets/laptop-sensors.js`, styles in `assets/user.css`. It shows the live
readings of `services/laptop-sensors`. A click opens that service's page with
the charts and health checks in a pop-up; when Glance itself is inside a frame,
in a new tab.

- The browser reads `https://laptop.pi.sniperoo.app` directly. That service
  names Glance as the only site allowed to do so.
- The pop-up is a frame from another site, so it can't read the Home Assistant
  token that Glance keeps in localStorage.
- After changing `laptop-sensors.js`, raise its `?v=` in `glance.yml`.

## Clip maker

The "Clip maker" card: `config/widgets/clip-maker.yml`, `assets/clip-maker.js`,
styles in `assets/user.css`. It shows what the program on my PC does and has its
switch: Off, the normal hours, Nonstop, and other hours or one timer behind
"Timer…". Below that it shows what the Claude sessions do that work on this program,
each with a button to stop it (it asks once more). The browser talks to
`services/clip-maker` directly; that service names Glance as the only other site
allowed to press these. After changing
`clip-maker.js`, raise its `?v=` in `glance.yml`.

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
