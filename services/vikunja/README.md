# Vikunja: tasks and projects on the Pi

`https://vikunja.pi.sniperoo.app`, tailnet only, behind the Pi's Traefik
(route file `services/traefik/dynamic/vikunja.yaml`). Komodo stack `vikunja`
deploys this folder. It is the self-hosted replacement for TickTick.

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `vikunja` | `vikunja/vikunja:2.9.1` | 65514 | `proxy` | `/srv/vikunja/db` (SQLite `vikunja.db`), `/srv/vikunja/files` (attachments) |
| `vikunja-fold` | `nginx:1.31.11-alpine-slim` | 65513 | `proxy`, `vikunja_mcp` | none |

- The image is pinned by multi-arch digest. The container is `read_only`
  with `cap_drop: ALL`. It uses about 40 MB when idle (measured on the PC).
- **SQLite, not Postgres:** one container less, and enough for a few people.
- **No internet access.** So no email, no webhooks to public addresses and
  no Todoist or Trello import. The TickTick import is a file upload and
  works.
- **Sign-up is off.** Accounts are made on the command line (below).
- **No container healthcheck,** so Komodo shows it as running, not healthy.
  Uptime Kuma checks it over HTTP (`docker-compose.yaml` says why).

## First deploy

1. On the Pi:

   ```sh
   sudo install -d -o root -g root -m 0700 /srv/vikunja
   sudo install -d -o 65514 -g 65514 -m 0700 /srv/vikunja/db /srv/vikunja/files
   sudo bash /home/serbog/backup-setup/setup/backup-host.sh prep vikunja:65514
   ```

2. Infisical, Homelab → prod → folder `/vikunja`: `VIKUNJA_SERVICE_SECRET`,
   from `openssl rand -hex 32`. It signs the logins and nothing else, so it
   needs no copy in Vaultwarden: a new value only signs everyone out. If it
   is missing, everyone is signed out at every restart.
3. Merge, then Execute the `pi` sync. Deploy `traefik` (new route file),
   then `vikunja`.
4. Make an account for each person. It asks for a password (8 to 72
   characters):

   ```sh
   sudo docker exec -it vikunja /app/vikunja/vikunja user create -u <username> -e <email>
   ```

   The email is only a label here, since nothing is ever sent.
5. Log in, then Settings → turn on two-factor authentication.
6. Pull `uptime-kuma` and `glance` (each has its own clone of the repo):
   the monitor and the Glance entry appear.
7. Run `dump-vikunja` once from Komodo (stack `backup-pi`, or the procedure
   `backup-pi-dumps`).

A forgotten password can't be reset by email. Set a new one with
`sudo docker exec -it vikunja /app/vikunja/vikunja user reset-password <username> --direct`.

## Moving from TickTick

In TickTick on the web: Settings → Account → Backup, which downloads a CSV.
In Vikunja: Settings → Import from other services → TickTick. Everything
lands under a project "Migrated from TickTick".

**Repeats are not imported**, so set them again on the repeating tasks. The
import can't be undone in one step, so check the result before adding new
tasks.

## Fold arrows and links in titles

`vikunja-fold` adds two things that Vikunja 2.9.1 can't do, from outside, so
Vikunja's own image stays the official one:

- **Fold arrows** for subtasks in the List view. The request is
  `go-vikunja/vikunja#4716`; pull request #4728 for it was still open on
  2026-12-22.
- **Links in task titles** (`go-vikunja/vikunja#488`). Write
  `Read this https://example.com` or `[Read this](https://example.com)`: the
  title shows as "Read this" with a button that opens the link. Clicking the
  title still opens the task. The saved title keeps the address, and that is
  what the task's own page and the phone app show.

How it works:

- Traefik sends page loads to `vikunja-fold` (nginx), which fetches the page
  from Vikunja and adds one script tag, `fold/fold.js`. The API, CalDAV and
  the phone app never pass through it. The MCP server does, see below.
- If `vikunja-fold` is down or returns an error, Traefik goes straight to
  Vikunja: the additions are gone, everything else works.
- Folded tasks are remembered per browser. Folded subtasks show up while they
  are selected, so a bulk edit never changes tasks you can't see.
- It works in the browser. The phone app doesn't load it.
- **After a Vikunja upgrade,** open a list with subtasks and a title with a
  link. If one is missing, Vikunja changed its HTML and `fold.js` needs a
  look. If one shows twice, Vikunja can do it now: remove that part.
- **Removing it:** delete the `vikunja-pages` router and the `vikunja-pages`
  and `vikunja-fold` services from `services/traefik/dynamic/vikunja.yaml`
  and deploy `traefik`. If the project rules below go too, also delete the
  `vikunja-mcp` router and the `vikunja-mcp` and `vikunja-rules` services
  there, and point `services/vikunja-mcp/dynamic/mcp.yaml` back to
  `vikunja`. Then delete the `vikunja-fold` service here and the `fold`
  folder, and deploy `vikunja`.
- A change to `fold.js` is live after a pull of this stack. A change to
  `nginx.conf` needs a restart of `vikunja-fold`.

## Project rules for Claude

Every Claude that uses the MCP server is told to read a project's description
before it adds or changes tasks there, and to follow the rules in it. That
covers Claude Code on the PC and, through `services/vikunja-mcp`, Claude on
the web and the phone.

- **The rules are in Vikunja:** the project's description. Change them there,
  no deploy needed. Shopping has the longest list, because an n8n job
  calculates its nutrition tables and needs a fixed format.
- **How:** Vikunja has no setting for this, so `vikunja-fold` (port 8081 in
  `fold/nginx.conf`) adds one sentence to the MCP server's instructions and
  to the descriptions of `tasks_create`, `tasks_bulk_create` and
  `tasks_update`. If `vikunja-fold` is down, Traefik goes straight to Vikunja
  and only the sentence is missing.
- **It is a request, not a lock:** Claude can still get it wrong.
- **After a Vikunja upgrade,** start a new Claude session and ask what the
  description of Vikunja's `tasks_create` tool says. If "First read the
  project" is missing, Vikunja changed its wording: adjust the `sub_filter`
  lines.

## Clients

- **Phone:** the Vikunja app (Android and iPhone). The phone must be on the
  tailnet; the server address is `https://vikunja.pi.sniperoo.app`. The new
  app with widgets and offline reminders is a beta (1.0.0-beta.2,
  2026-12-17), from `https://github.com/go-vikunja/app/releases`.
- **Windows:** the browser, or the desktop app from
  `https://dl.vikunja.io/desktop/`.
- **Reminders come from the phone app.** The server has no way to send them
  itself: that would need an SMTP server, or webhooks to ntfy.
- **MCP** (for Claude Code): `https://vikunja.pi.sniperoo.app/api/v2/mcp`.
  Settings → MCP makes the token and shows the setup command. There is no
  OAuth yet, so whoever has the token has that access: give it only the
  permissions it needs and an expiry date. Claude on the web and on the
  phone can't reach the tailnet: they use `services/vikunja-mcp`.
- **CalDAV:** `https://vikunja.pi.sniperoo.app/dav`, with a CalDAV token from
  the settings.

## Backups

The `backup-pi` stack's `dump-vikunja` job copies the database every night
with `VACUUM INTO`, and restic uploads that copy and the attachments. Never
copy `vikunja.db` by hand: most of the data sits in `vikunja.db-wal` next to
it, even when Vikunja is stopped. Restoring: `services/backup/README.md`.

## Upgrades

Bump the tag and digest (`docker buildx imagetools inspect
vikunja/vikunja:<version>` prints the digest). Vikunja migrates the database
at start; the nightly dump has the previous state. Read the changelog first:
`https://github.com/go-vikunja/vikunja/blob/main/CHANGELOG.md`.
