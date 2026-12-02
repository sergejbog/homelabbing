# home-assistant: smart home and the wall tablet

Home Assistant at `https://ha.pi.sniperoo.app`, on the Raspberry Pi, tailnet
only. Komodo stack `home-assistant` (see `main.toml`) deploys
`docker-compose.yaml`; the route is `services/traefik/dynamic/home-assistant.yaml`.

- **State lives on the Pi** in `/srv/home-assistant/config` (root 0700):
  integrations, devices, users, dashboards, tokens and history. None of it
  is in git. The stack itself has no secrets.
- **Image pinned by tag and digest.** To update, bump both in a PR (`docker
  buildx imagetools inspect ghcr.io/home-assistant/home-assistant:<version>`
  prints the digest), merge, then *Deploy* in Komodo. Prefer a `.1` or later
  patch release over a fresh `.0`.
- **Custom integrations and cards** come from HA's built-in Marketplace
  (Settings > Marketplace, since 2026.11; it replaced HACS). They run with the
  same rights as HA itself, on the home LAN: install only the ones in the
  table below, or others after reading their code.

## Network: bridge, not host mode

HA's docs suggest `network_mode: host`. Here it sits on two bridge networks
like every other Pi service: `proxy` (Traefik, no internet) and `egress`
(internet and the home LAN, through NAT).

That works because every device below is controlled by requests HA starts
itself: Xiaomi miIO/MIoT over UDP 54321, CozyLife over TCP 5555, and Google
and Bring! in the cloud. Host mode would add only:

- **auto-discovery** (mDNS, SSDP, DHCP, UDP broadcasts): devices are added
  by IP address or a cloud login instead;
- **inbound pushes from devices** and integrations that listen on the LAN
  (HomeKit Bridge, Chromecast, WiZ push, Zeroconf-only devices).

If a future device needs either, host mode means: no `networks`, HA listening
on `127.0.0.1` and the proxy bridge's gateway only (Settings > System >
Network > Listen addresses), a ufw rule from the proxy subnet to that
address on 8123, and the route file pointing at the gateway IP. Don't do it
just for discovery.

The container runs as root (the image's init needs it, and HA installs
integration requirements into its system Python) with **every capability
dropped**. The only thing that costs is DHCP discovery: each start logs one
`Cannot watch for dhcp packets: [Errno 1] Operation not permitted`. That
error is expected.

## First deploy

The runner is `D:\pi-sd-image\pi-home-assistant\pi-home-assistant.sh`
(copied to `/home/serbog/pi-home-assistant` on the Pi).

1. `sudo bash /home/serbog/pi-home-assistant/pi-home-assistant.sh prep`
   makes `/srv/home-assistant/config` and seeds `configuration.yaml`. The
   seed is HA's default plus two blocks:
   - `recorder`, which commits every 30 s to spare the SD card;
   - a one-time `http` block that trusts `X-Forwarded-For` from the proxy
     subnet. Since 2026.8 these settings live in the UI, but HA refuses
     proxied requests until they are set, so the first start imports them
     from YAML.
2. Merge the PR, *Execute Sync* on `pi`, deploy `traefik`, then deploy
   `home-assistant`.
3. Open `https://ha.pi.sniperoo.app` **straight away** and create the owner
   account. Until then, anyone who can reach the URL could claim it.
   Then go to Settings > System > Network and set *Home Assistant URL* to
   `https://ha.pi.sniperoo.app`, for both Internet and Local network.
4. `sudo bash .../pi-home-assistant.sh finish` checks the import and removes
   the `http` block. `status` reports the container, proxy settings, Traefik,
   certificate, egress to the internet and the LAN, and errors.

## Backups

The nightly `backup-pi` restic job takes `/srv/home-assistant/config` as
files. Excluded (`services/backup/excludes/pi.txt`):

- the recorder database `home-assistant_v2.db*`: history graphs and
  statistics, written every 30 s, so a raw copy could be torn. After a
  restore HA starts a fresh one;
- HA's own backup archives;
- the TTS cache.

Everything that matters is in `.storage` as JSON (integrations, devices,
entities, users, dashboards, to-do lists) and in the YAML files, so it is
backed up.

## Devices and services

| What | Integration | Kind | Notes |
| --- | --- | --- | --- |
| Xiaomi Smart Air Purifier 4 Lite (`zhimi.airp.rmb1` or `zhimi.airpurifier.rma1`) | **Xiaomi Miio** (built in) | local, UDP 54321 | Needs the device token. The setup can fetch it with your Xiaomi account (pick the region the Mi Home app uses). |
| Xiaomi Robot Vacuum X20 Max (`xiaomi.vacuum.d109gl`) | **Xiaomi Vacuum**, `roquerodrigo/ha-xiaomi-vacuum` (Marketplace > Add from link) | local, MIoT | Signs in once with a QR code from the Xiaomi Home app to get the IP and token. After that, control is local; the cloud is used only for the map and error texts. It offers fan speed Silent/Standard/Strong/Turbo, mop water Off/Level 1–3, mode Sweep/Mop/Sweep and mop/Sweep before mopping, rooms, zones, and the app's custom cleanings. Not supported by Xiaomi Miio or Dreame Vacuum. |
| 2 CozyLife Wi-Fi bulbs | community CozyLife integration (Marketplace) | local, TCP 5555 | Without host mode there's no UDP discovery: add the bulbs by IP address. Try `soulripper13/cozylife_local` first, with `yangqian/hass-cozylife` as the fallback. |
| Calendars (yours and your girlfriend's Google accounts) | **Google Calendar** (built in), one entry per account | cloud | Uses your own OAuth client: a Web application with redirect URI `https://my.home-assistant.io/redirect/oauth`. Set the consent screen to **In production**, or tokens expire every 7 days. Read/write, so events can be added from the tablet. |
| Tasks (each of you) | **Google Tasks** (built in), one entry per account | cloud | Uses the same OAuth client (turn on the Tasks API too). Each Google Tasks list becomes a to-do entity. |
| Groceries (shared) | **Bring!** (built in) | cloud | One Bring! list that you both share in the Bring! app. HA signs in with one Bring! account by email and password: create that account with a password, not with "Sign in with Google". |
| Phones | **Home Assistant Companion** app | via Tailscale | Both phones are on the tailnet. Server: `https://ha.pi.sniperoo.app`. |

**Before adding devices,** give each one a DHCP reservation on the router
(both bulbs, the purifier and the vacuum), so their IP addresses don't change.

**Users:** your account is the admin. Give your girlfriend her own
non-admin account, and the tablet a third one (also non-admin) so it can be
signed out on its own.

## Vacuum presets

Scripts that set the mode, fan speed and water level and then start the
robot, with buttons on the dashboards. They get written once the vacuum's
entity IDs exist. The first one is "Deep clean: Turbo, mop level 3, whole
house". A second route is the Xiaomi Home app's own custom cleanings, which
`xiaomi_vacuum.start_custom_cleaning` starts by name.
