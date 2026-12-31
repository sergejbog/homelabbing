# n8n: workflow automation on the Pi

`https://n8n.pi.sniperoo.app`, tailnet only, behind the Pi's Traefik
(route file `services/traefik/dynamic/n8n.yaml`). Komodo stack `n8n`
deploys this folder. The data is the old instance's, from the backup of
2026-10-24 01:10 UTC, moved to a new encryption key before n8n first
started on it.

## Containers

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `n8n` | `n8nio/n8n:2.50.6` | 65526 | `proxy`, `egress`, `db`, `runners` | `/srv/n8n/home` (as `/home/node`) |
| `n8n-runners` | `n8nio/runners:2.50.6` | 65524 | `runners` (internal) | none (tmpfs) |
| `n8n-db` | `postgres:17.12-alpine` | 65525 | `db` (internal) | `/srv/n8n/postgres` |

Images are pinned by multi-arch digest; all three containers are
`read_only` with `cap_drop: ALL`, on uids unused on the host.

- `/srv/n8n/home/.n8n`: `config` (holds the encryption key, mode 0600),
  `nodes` (community nodes) and the event log.
- `/srv/n8n/home/.cache`: the editor's static files, copied from the image
  at every start.
- **Code nodes** run in `n8n-runners` (external mode). The launcher starts
  a JavaScript or Python runner when a task arrives, and an idle runner
  exits after 15 s. The runners have no internet and never see the
  encryption key or the database.
- **Time zone:** `GENERIC_TIMEZONE=Etc/UTC`, as on the old instance, so
  schedule triggers fire at the same times as before. A workflow can set
  its own time zone in its settings.

## Secrets: Infisical, Homelab → prod → `/n8n`

The stack's `pre_deploy` (`scripts/fetch-secrets-pre-deploy.sh n8n --files
...`) writes each one to a file in `/etc/komodo/secrets/n8n`, which only
root can open. Each container mounts only the files it needs in
`/run/secrets` and reads them through `*_FILE` variables. A new key must
also be added to the `pre_deploy` command in `main.toml`.

| Key | Value | Used by |
|---|---|---|
| `N8N_ENCRYPTION_KEY` | 32 random bytes, hex | `n8n` (encrypts credentials) |
| `DB_POSTGRESDB_PASSWORD` | 24 random bytes, hex | `n8n`, `n8n-db` |
| `N8N_RUNNERS_AUTH_TOKEN` | 32 random bytes, hex | `n8n`, `n8n-runners` |

Generate each value in PowerShell 7 (change the byte count), paste it into
Infisical, then clear the clipboard:

```powershell
[Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLower() | Set-Clipboard
```

- **Keep a copy of `N8N_ENCRYPTION_KEY` in Vaultwarden.** Without it the
  credentials in a backup can't be decrypted. Never change it in
  Infisical: n8n compares it with `~/.n8n/config` and refuses to start on
  a mismatch. Rotating it means re-encrypting every credential, the way
  the restore did.
- **`DB_POSTGRESDB_PASSWORD` is set when the database is created** (by
  `pi-n8n.sh restore`). Changing it later in Infisical breaks n8n's login
  to the database. To rotate it, run `ALTER USER n8n PASSWORD '...'` in
  `n8n-db` first, then update Infisical and deploy.
- `N8N_RUNNERS_AUTH_TOKEN` can change at any time. Deploy afterwards, then
  restart the stack: compose doesn't restart a container when only the
  content of a secret file changes.

## The restore (once, before the first deploy)

The old `N8N_ENCRYPTION_KEY` is burned: the attacker read the volume that
held it, and the database with it. Keeping it would leave every credential
saved from now on readable to whoever has the old key and gets a copy of
the database. n8n can't change its instance key itself (its "data
encryption keys" rotation keeps the instance key), so the runner
`pi-n8n.sh` on the Pi does it before n8n first starts:

1. It loads the Oct 24 dump (snapshot `fe79df5a`) from the read-only old
   repository into a new Postgres in `/srv/n8n/postgres`, as the `n8n`
   role. The database password is the one in Infisical.
2. It removes the execution history, the session, webhook and
   binary-data signing secrets (stored in plain text in the burned
   database), the API keys, the MCP server's OAuth grants, the
   source-control SSH key, and the webhook registrations (publishing a
   workflow registers them again). This has to happen before n8n
   migrates the database: a later migration adds a trigger that refuses
   deletes in `deployment_key`.
3. It runs the n8n CLI from this stack's image, on an internal network,
   with its working files on tmpfs, to:
   - migrate the database with the new key loaded, so no migration runs
     with the old one;
   - export the 32 credentials decrypted with the old key (read from
     snapshot `d1a6c4e8` straight into tmpfs);
   - import them with the new key from Infisical (same ids, so workflows
     keep their credential links);
   - read them back with the new key and compare them;
   - unpublish every workflow.
4. On the first deploy, n8n generates new signing secrets, wrapped with
   the new key.

`pi-n8n.sh rehearse` does all of this into a scratch folder with throwaway
keys, then boots 2.50.6 on the result with no network, and removes it all.

**The credential values themselves are still burned.** They are the old
API keys, tokens and passwords, now encrypted with a new key. Rotate each
one at its provider before you publish a workflow that uses it.

## After the first deploy

1. Log in with the old owner account, then right away:
   - change the password (Settings → Personal);
   - turn on two-factor authentication.
2. Settings → n8n API: create a new API key if a client needs one (the old
   keys were deleted). The `n8n-mcp` MCP server in Claude Code's config
   still points at the old instance; give it the new URL and key.
3. Settings → Community nodes: `n8n-nodes-qdrant` and `n8n-nodes-ticktick`
   are reinstalled from npm on start (`N8N_REINSTALL_MISSING_PACKAGES`).
   Check that both show up.
4. For each workflow you want back:
   - rotate its credentials at their providers and paste the new values
     (OAuth2 credentials: reconnect; the redirect URL is now
     `https://n8n.pi.sniperoo.app/rest/oauth2-credential/callback`);
   - run it once by hand, then publish it.
5. The restored community-edition license expired on 2026-11-01 (n8n
   renews it online at start). If Settings → Usage and plan shows the
   free registered features as locked, register the community edition
   again there.
6. Before an upgrade to n8n 3.x, open Settings → Migration Report (shown on
   2.x only) and fix what it lists.

## Webhooks

`WEBHOOK_URL` is the tailnet address, so production webhooks answer only
on the tailnet. The old instance had 5 webhooks in 4 workflows. Exposing
them publicly is phase 9 of the rebuild guide (Tailscale Funnel or a
Cloudflare Tunnel for `/webhook/` only), workflow by workflow.

## Backups

The `backup-pi` stack's `dump-n8n` job takes a `pg_dump` of the database
every night as the read-only `backup` role, without the data of past runs
(the `execution_data` table: 2.6 GB of a 2.65 GB dump). Workflows,
credentials and settings are in it. restic then uploads the dump and
`/srv/n8n/home`, without the live database folder, the editor cache,
npm's cache and the event log (`services/backup/excludes/pi.txt`).

## Upgrades

- Bump the `n8n` and `n8n-runners` tags and digests together (`docker
  buildx imagetools inspect n8nio/n8n:<version>` prints the digest). n8n
  migrates the database itself at start; the backups have the previous
  state.
- n8n 3.x has breaking changes (removed nodes, the `binaryData` folder
  renamed to `storage`, a new CSP, encryption-key rotation on by default).
  Run the Migration Report on 2.x first.
- A Postgres major upgrade (17 → 18) needs `pg_upgrade` or a dump and
  restore; also change the `dump-n8n` image in `services/backup/pi.yaml`.
