# clip-maker: the short clips my PC makes

`https://clip-maker.pi.sniperoo.app`, tailnet only, and the "Clip maker" widget
in Glance. A program on my PC cuts short clips. Here I watch them, read what
happened each day, choose which ones to publish and where, and set when the
program works.

```
PC: program -> POST /push, PUT /files (Traefik, only the PC's tailnet IP) -> clip-maker
browser: the page or Glance's widget -> Traefik -> clip-maker
```

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `clip-maker` | `python:3.13-alpine` | 65499 | `proxy` | Docker volume `clip-maker_data` |
| `clip-maker-init` | the same | 0, only `CHOWN` | none | gives the volume to 65499, then ends |

- **The PC asks, the Pi never does.** The tailnet policy lets nothing connect
  to the PC. Its program talks to `/push` every 10 seconds: it brings its status
  and the list of clips, and takes back the switch, the posts I asked for and the
  Claude sessions I stopped.
- **This service can't post.** The PC holds the keys and does the posting, with
  its own checks. A press waits here until the PC takes it, also over a
  restart. The PC tells what became of it.
- **Some clips go out by themselves,** when the PC says so. They carry "Goes out
  by itself" and a button "Don't post", which the PC gets like any other press.
- **The switch:** off, every day in some hours, or nonstop, plus one timer. Until
  the timer is over, only the timer counts. The PC keeps the switch too, and the
  last change wins, wherever it was made.
- **The Claude sessions** that work on the program in the background are in the
  status too: what each one does and its last steps. "Stop Claude" in Glance puts
  a note here, and the PC runs `claude stop <id>`. It stops only sessions that it
  listed itself. The conversation stays: `claude attach <id>` goes on with it. The
  program goes on making clips, because that is what the switch is for.
- **Who may press:** `/publish` only from this page, `/switch` and `/stop` also from Glance's.
  The service checks the `Origin` that the browser sends, so another website
  can't do it. There is no login: every device on my tailnet can press. A
  container on the `proxy` network could too, but only for clips on the list.
- **Nothing to back up.** The videos are copies of the newest 60 clips, about
  10 MB each. The PC brings a missing one again.
- The names of accounts and campaigns come from the PC and are not in this
  repository. The page shows everything from the PC as text, never as HTML.

| Path | What it gives |
|---|---|
| `/` | the page |
| `/state` | status, switch and Claude sessions. Glance may read it |
| `/all` | everything the page shows |
| `/files/<clip>.mp4`, `.jpg` | a video and its picture |
| `/health` | this service, for Uptime Kuma. A PC that is off is no alarm |

The brief of the day also goes to the ntfy topic `alerts-clips`, straight from
the PC. On the phone, add that topic in the ntfy app
([ntfy](../ntfy/README.md)).

## Tests

```sh
python -m unittest discover -s services/clip-maker/tests
```

## First deploy

Run the resource sync, then deploy `clip-maker`, `traefik`, `uptime-kuma` and
`glance`.
