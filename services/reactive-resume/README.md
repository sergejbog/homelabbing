# Reactive Resume: resume builder on the Pi

`https://resume.pi.sniperoo.app`, tailnet only, behind the Pi's Traefik
(route file `services/traefik/dynamic/reactive-resume.yaml`). Komodo stack
`reactive-resume` deploys this folder. The data is the old v5 instance's,
from the backup of 2026-10-24 01:10 UTC, migrated to v6 before the first
deploy.

## Containers

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `reactive-resume` | `amruthpillai/reactive-resume:v6.1.2` | 65520 | `proxy`, `egress`, `db` | `/srv/reactive-resume/data` (as `/app/data`) |
| `reactive-resume-db` | `postgres:18.7-alpine` | 65519 | `db` (internal) | `/srv/reactive-resume/postgres` |

- Images are pinned by multi-arch digest. Both containers are `read_only`
  with `cap_drop: ALL`, on uids unused on the host.
- `/app/data` holds the uploads: the profile picture, saved PDFs and
  resume screenshots.
- PDFs render in the browser (since v5.1), so there is no printer or
  Chromium container any more.
- **RAM:** about 225 MiB for the app and 50 MiB for the database (measured
  in the rehearsal).
- **Egress** is for the optional AI features (an AI provider's API, web
  access for job postings) and fonts. The database has none.
- **Signups are off** (`FLAG_DISABLE_SIGNUPS`). There is one account, the
  owner's.
- **No SMTP:** no verification or password-reset emails. Keep the password
  in Vaultwarden. A lost password means setting a new hash in the database
  by hand.

## Secrets: Infisical, Homelab → prod → `/reactive-resume`

The stack's `pre_deploy` writes them to `.env`
(`scripts/fetch-secrets-pre-deploy.sh reactive-resume`), and compose
interpolation hands each container only what it needs. The database never
sees `AUTH_SECRET` or `ENCRYPTION_SECRET`. `post_deploy` deletes the file.

| Key | Value | Used by |
|---|---|---|
| `AUTH_SECRET` | 32 random bytes, hex (64 chars) | app: signs sessions, API keys and MCP/OAuth tokens; encrypts 2FA secrets |
| `ENCRYPTION_SECRET` | 32 random bytes, hex (64 chars), not equal to `AUTH_SECRET` | app: encrypts the AI and web-access keys saved in Settings |
| `POSTGRES_PASSWORD` | 24 random bytes, hex (48 chars) | app (in `DATABASE_URL`), `reactive-resume-db` |

Generate each value in PowerShell 7 (change the byte count), paste it into
Infisical, then clear the clipboard:

```powershell
[Convert]::ToHexString([Security.Cryptography.RandomNumberGenerator]::GetBytes(32)).ToLower() | Set-Clipboard
```

- **Keep a copy of `AUTH_SECRET` and `ENCRYPTION_SECRET` in Vaultwarden,
  and never change them.** A new `AUTH_SECRET` signs everyone out, revokes
  every API key and MCP connection, and makes 2FA secrets unreadable. A new
  `ENCRYPTION_SECRET` makes saved AI keys unreadable.
- **`POSTGRES_PASSWORD` is set when the database is created** (by
  `pi-reactive-resume.sh restore`). Changing it later in Infisical breaks
  the app's login to the database. To rotate it, run `ALTER USER resume
  PASSWORD '...'` in `reactive-resume-db` first, then update Infisical and
  deploy.
- The values are container env vars, visible in `docker inspect` and in
  Komodo's container view.

## The restore (once, before the first deploy)

The runner `pi-reactive-resume.sh` (in `D:\pi-sd-image\pi-reactive-resume\`
on the PC, copied to `/home/serbog/pi-reactive-resume` on the Pi):

1. It loads the Oct 24 dump (snapshot `e5302acf`) from the read-only old
   repository into a new Postgres 18 in `/srv/reactive-resume/postgres`,
   as the `resume` role, with the password from Infisical.
2. It deletes what the burned database could be used for: the sessions,
   the API key (job-ops) and pending verifications. It first checks that
   nothing in the backup was encrypted with the old `AUTH_SECRET`: no 2FA,
   no passkeys and no OAuth tokens. So the new secret loses nothing.
3. It copies the uploads (snapshot `44eca65f`) into
   `/srv/reactive-resume/data`.
4. It boots v6.1.2 once on an internal network, which migrates the v5
   database (3 migrations applied) to v6 (69). It checks the health
   endpoint and the counts, and dry-runs the legacy-style conversion. That
   found 0 rows to convert, so nothing is converted.

`pi-reactive-resume.sh rehearse` does the same into a scratch folder with
throwaway keys. It then signs up a throwaway user and reads every resume
back through the v6 API, and removes it all. It passed on 2026-12-04: all
6 resumes read back with their sections.

**The account's password hash comes from the burned database.** It is a
bcrypt hash, so a weak password could be cracked offline. Change the
password right after the first login.

## After the first deploy

1. Log in with the old account (username or email, and the old password).
   Then right away:
   - change the password (in Settings), and save it in Vaultwarden;
   - turn on two-factor authentication.
2. Open each resume and check that it looks right.
   - `main-cv` and `CV Feb 2026` were public. Their public links
     (`/<username>/<slug>`) now work only on the tailnet. Send PDFs to
     recruiters.
   - Exposing public resume pages is phase 9 of the rebuild guide
     (Tailscale Funnel or a Cloudflare Tunnel, for the public paths only).
3. Settings → Developer: the old API key was deleted.
   - Claude Code connects to `https://resume.pi.sniperoo.app/mcp` with
     OAuth: a browser sign-in, no key stored.
   - Clients without OAuth need a new key, read-only where possible.
   - The job-ops key is gone, and v6 changed parts of the v5 API that
     job-ops used. Retest job-ops before giving it a new key.

## AI features (optional)

Settings → AI → *Add a connection* stores a personal provider key (for
example Anthropic). Requests go from this server to the provider, which is
why the app has egress. The key is encrypted with `ENCRYPTION_SECRET`. A
server-wide `AI_PROVIDER`/`AI_MODEL`/`AI_API_KEY` would hide the personal
settings, so it isn't set.

## Backups

The `backup-pi` stack's `dump-reactive-resume` job dumps the database every
night with `pg_dump`, as the read-only `backup` role. restic then uploads
the dump and `/srv/reactive-resume/data`, without the live database folder
(`services/backup/excludes/pi.txt`).

One-time setup after the first deploy:

```sh
sudo bash /home/serbog/backup-setup/setup/backup-host.sh pg-reader reactive-resume reactive-resume-db resume 65519
```

Then run `dump-reactive-resume` once from Komodo (stack `backup-pi`, or the
procedure `backup-pi-dumps`).

## Upgrades

- Bump the tag and digest (`docker buildx imagetools inspect
  amruthpillai/reactive-resume:<version>` prints the digest). The app
  migrates the database at start; the nightly dump has the previous state.
- Read the changelog first (`https://docs.rxresu.me/changelog`): several
  releases ship migrations that a downgrade can't undo.
- A Postgres major upgrade needs `pg_upgrade` or a dump and restore. Also
  change the `dump-reactive-resume` image in `services/backup/pi.yaml`.
