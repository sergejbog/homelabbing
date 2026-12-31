# laptop-sensors: my laptop's temperatures and health

`https://laptop.pi.sniperoo.app`, tailnet only, and the "Laptop" widget in
Glance. Temperatures, power, load, memory, fans, disks and battery once a
minute, plus health checks (SSD wear, free space, battery wear, crashes) and
the last warnings.

```
laptop: logger -> POST /push (Traefik, only the laptop's tailnet IP) -> laptop-sensors
browser: Glance widget, pop-up or the page itself -> Traefik -> laptop-sensors
```

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `laptop-sensors` | `python:3.13-alpine` | 65500 | `proxy` | none, in memory only |

- **The laptop sends, the Pi never asks.** The tailnet policy lets my devices
  reach the Pi, but nothing reaches the laptop. This way it stays closed.
- **No secret.** Traefik lets only the laptop's tailnet IP through to `/push`
  (`services/traefik/dynamic/laptop-sensors.yaml`). Other containers on the
  `proxy` network could send made-up readings too; the page shows them as plain
  text, never as HTML.
- **Nothing on disk.** It holds the last 31 days, about 15 MB. After a restart
  it answers the laptop's next message with "I have nothing", and the laptop
  sends that month again. The laptop's own log is the original, so there is
  nothing to back up.
- **While the laptop sleeps** the page and the widget keep the last readings
  and say how old they are.
- **The logger is not in this repository.** It is a PowerShell script on the
  laptop, `EditorThermals` in my user folder. It also sends the warnings to
  ntfy. `app/dashboard.html` is the same file as the laptop's own copy: change
  both.

| Path | What it gives |
|---|---|
| `/` | the page |
| `/live` | the latest reading, with its age in seconds |
| `/checks` | the health checks |
| `/log.csv?hours=24` | one row a minute |
| `/alerts`, `/summary` | the last warnings, the last daily summary |
| `/health` | this service, for Uptime Kuma. A sleeping laptop is no alarm |

Glance may read `/live` and `/checks` from the browser and show the page in a
frame. No other site can.

## Tests

```sh
python -m unittest discover -s services/laptop-sensors/tests
```

## First deploy

Run the resource sync, then deploy `laptop-sensors`, `traefik`, `uptime-kuma`
and `glance`. On the laptop, `pi-url.txt` next to the logger holds
`https://laptop.pi.sniperoo.app`.
