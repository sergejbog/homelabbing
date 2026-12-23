# SparkyFitness: calorie tracker on the Pi

`https://fitness.pi.sniperoo.app`, tailnet only, behind the Pi's Traefik
(route file `services/traefik/dynamic/sparkyfitness.yaml`). Komodo stack
`sparkyfitness` deploys this folder. Upstream:
[CodeWithCJ/SparkyFitness](https://github.com/CodeWithCJ/SparkyFitness)
(source-available, non-commercial use only).

## Containers

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `sparkyfitness` (nginx) | `codewithcj/sparkyfitness:v1.13.2` | 65510 | `proxy`, `app`, `sparkyfitness_mcp` | none |
| `sparkyfitness-server` | `codewithcj/sparkyfitness_server:v1.13.2` | 65509 | `app`, `egress`, `db` | `/srv/sparkyfitness/uploads` |
| `sparkyfitness-db` | `postgres:18.7-alpine` | 65508 | `db` (internal) | `/srv/sparkyfitness/postgres` |

- Images are pinned by multi-arch digest. All three are `read_only` with
  `cap_drop: ALL`, on uids unused on the host.
- **RAM:** about 340 MiB for the server, 60 MiB for the database and
  15 MiB for nginx (measured on the Pi). See "Memory" below.
- **Egress** is for the food databases (Open Food Facts, USDA).
- **Two accounts,** each with its own diary, goals and API keys. Postgres
  checks the owner of every row. Foods and meals marked as shared are
  visible to both; only their owner can change them.
- **No SMTP:** no password-reset emails. Keep the passwords in Vaultwarden.

## Secrets: Infisical, Homelab → prod → `/sparkyfitness`

The stack's `pre_deploy` writes them to files
(`scripts/fetch-secrets-pre-deploy.sh sparkyfitness --files ...`), and each
container mounts only its own.

| Key | Value | Used by |
|---|---|---|
| `SPARKY_FITNESS_DB_PASSWORD` | 32 random bytes, hex | `sparkyfitness-db`, the server |
| `SPARKY_FITNESS_API_ENCRYPTION_KEY` | 32 random bytes, hex (exactly 64 chars) | the server: encrypts the food databases' keys |
| `BETTER_AUTH_SECRET` | 32 random bytes, hex | the server: signs sessions, encrypts 2FA keys |

This puts all three in the clipboard, ready for Infisical's "Paste Secrets"
(PowerShell 7). Clear the clipboard afterwards.

```powershell
'SPARKY_FITNESS_DB_PASSWORD','SPARKY_FITNESS_API_ENCRYPTION_KEY','BETTER_AUTH_SECRET' | % { "$_=" + [Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLower() } | Set-Clipboard
```

- **Never change `SPARKY_FITNESS_API_ENCRYPTION_KEY` or
  `BETTER_AUTH_SECRET`.** Saved provider keys and 2FA would become
  unreadable. Keep a copy in Vaultwarden.
- **`SPARKY_FITNESS_DB_PASSWORD` is set when the database is created.** To
  change it, run `ALTER USER sparky PASSWORD '...'` in `sparkyfitness-db`
  first, then update Infisical and deploy.

## First deploy

1. **Infisical:** the folder and the three keys above.
2. **On the Pi:**

   ```sh
   sudo install -d -o root -g root -m 0700 /srv/sparkyfitness
   sudo install -d -o 65509 -g 65509 -m 0700 /srv/sparkyfitness/uploads
   sudo install -d -o 65508 -g 65508 -m 0700 /srv/sparkyfitness/postgres
   ```
3. **Merge, then Execute the `pi` sync.** Deploy `sparkyfitness`, then
   `traefik`, `glance` and `uptime-kuma`.
4. **Accounts:** open the site and register. **The first account becomes
   the admin.** Then the second person registers.
5. **Close sign-up:** set `SPARKY_FITNESS_DISABLE_SIGNUP` to `"true"` in
   `docker-compose.yaml` and deploy again.
6. **Backups:** with a current copy of `services/backup/setup/backup-host.sh`
   on the Pi:

   ```sh
   sudo bash backup-host.sh prep sparkyfitness:65508
   sudo bash backup-host.sh pg-reader sparkyfitness sparkyfitness-db sparky 65508 --bypass-rls
   ```

## Backups

`dump-sparkyfitness` (nightly, `services/backup/pi.yaml`) dumps the database
as a read-only role. Photos are backed up as files. The dump role needs
`--bypass-rls`: with row-level security `pg_dump` stops with an error
instead of leaving rows out.

The app's own backup (Admin → Backup) is off. If someone runs it, the
archive lands in memory and is gone at the next restart.

## Memory

The Pi has 4 GB. With this stack running, about 1.2 GB was still available
(2026-12-23), but swap was full: Raspberry Pi OS limits it to 2 GB. It is
compressed memory (zram), and those 2 GB took up only 267 MB, so the limit
can go up if another stack needs room (`MaxSizeMiB` in
`/etc/rpi/swap.conf.d/`, after a reboot).

## MCP

`https://fitness.pi.sniperoo.app/mcp`, tailnet only. Two ways to connect:

- **Claude Code on the PC:** signs in through the browser. For that, "Remote
  MCP OAuth" is on in SparkyFitness (Admin → Login Management).
- **An API key** (Settings → Developer & Integrations), sent as
  `Authorization: Bearer <key>`. Each person has their own, and it can be
  read-only.

Claude on the web and on the phone can't reach the tailnet: they use
`services/sparkyfitness-mcp`.

## Foods from Vikunja

The n8n workflow "Vikunja – Calorie tracker sync" copies the Shopping list's
products and recipes here every 5 minutes, with an API key of the owner. They
have the external id `vikunja-<task>`. Change them in Vikunja, not here.

## Upgrades

Read the release notes, change the tag and digest of both `codewithcj`
images together, and deploy. Migrations run at start and can't be undone,
so run `dump-sparkyfitness` first.
