# Backups

Komodo schedules the backups, containers do the work, and the storage
refuses deletes. Every server backs up its `/srv` with restic into its own
folder of one Backblaze B2 bucket.

## How a night runs

Three Komodo procedures per server (Europe/Skopje time):

1. **`backup-<server>-dumps`, 03:30.** Each dump job (in `<server>.yaml`)
   uses the image and uid of the service it dumps and writes a consistent
   copy to `/srv/backup/dumps/<service>/`. On the Pi, most critical first:
   - `dump-vaultwarden`: `vaultwarden backup`, a `VACUUM INTO` copy, to
     `db.sqlite3`. Next to it, `BackupCoreDatabase` dumps Komodo's own
     database into `/srv/komodo/backups` (Komodo keeps the last 14);
   - `dump-infisical`, then `dump-bookorbit`, then `dump-n8n`: `pg_dump -Fc` to `db.dump`,
     checked with `pg_restore --list`. They log in as `backup`, a role
     that can read every table and change nothing (`pg_read_all_data`),
     made by `backup-host.sh pg-reader`. n8n's dump leaves out the data of
     past runs (`execution_data`), which is almost all of that database;
   - `dump-uptime-kuma`: a `VACUUM INTO` copy of its SQLite database to
     `kuma.db`, checked with `PRAGMA integrity_check`;
   - `dump-grafana`: the same for Grafana's database, to `grafana.db`.
     Its logs, metrics and traces are not backed up;
   - `dump-vikunja`: the same for Vikunja's database, to `vikunja.db`;
   - `dump-reactive-resume` and `dump-sparkyfitness`: `pg_dump` again.
     SparkyFitness has a `backup` role that also sees through row-level
     security (`pg-reader ... --bypass-rls`);
   - `dump-openbao`: OpenBao's own snapshot, to `openbao.snap`. Its login
     can take a snapshot and read no secret.

   The Action `backup-<server>-run-dumps` (a script in `main.toml`) runs the
   dump jobs one at a time, because every run clones the repo again:
   - **A dump that fails doesn't stop the others.** At the end the Action
     fails with the names of the failed ones, and that sends the alert.
   - **A Postgres or OpenBao whose stack is stopped or down is skipped**, without an
     alert. Its last good dump stays and is uploaded again, and the dumps
     continue by themselves once the stack runs. Changes made between that
     dump and the stop are not in it: to keep those, run the procedure once
     before stopping the stack. The SQLite dumps read the files, so they
     also work while the app is stopped.
   - Any other state (unhealthy, restarting, unknown) is not skipped.
2. **`backup-<server>`, 04:00: the upload.** `restic-backup` reads `/srv`
   read-only (minus `excludes/<server>.txt`: the live database files,
   caches, and data kept elsewhere) and uploads to `<bucket>/<server>/`.
   It is its own procedure so that a failed dump doesn't stop it: the
   failed dump's last good copy goes up with everything else.
3. **`backup-<server>-check`, Sundays at 05:00:** `restic check
   --read-data-subset=10%`.

If anything in a procedure fails, the procedure fails and Komodo raises a
failure alert. The `ntfy` alerter in `main.toml` sends it to the topic
`alerts-komodo` on `https://ntfy.pi.sniperoo.app`.

## Why it is safe against a compromised server

- **The server's B2 key can't delete.** `backup-<server>` has only
  `listBuckets listFiles readFiles writeFiles` on its own prefix. restic's
  S3 backend only *hides* files on delete, which `writeFiles` allows, so
  normal operation works. A key without `deleteFiles` cannot remove a
  version.
- **Object Lock (governance, 30 days)** keeps every uploaded version for 30
  days, even against a key that could delete. Only a key with
  `bypassGovernance` could, and none exists: the master key is regenerated
  and discarded after setup.
- **Hidden versions are kept 30 more days** (a lifecycle rule), so a "hide
  everything" attack leaves at least 30 days to notice and unhide.
- **Forget and prune never run on a server.** They run from the admin PC,
  with `--keep-within-*` policies only, so bogus new snapshots from a
  compromised server cannot push the real ones out of the policy.
- **Pinned code.** `RunStackService` re-clones the repo before every run, so
  the stack is pinned with `commit` in `main.toml`. A push to `main` can't
  change what runs at night until a reviewed PR bumps that sha.
- **Each server has its own key and restic password**, in root-only files in
  `/srv/backup/secrets/`. They are not in Komodo, Infisical, git or
  `docker inspect`. Copies are in Vaultwarden.
- The restic container runs as root with only `DAC_READ_SEARCH`, a
  read-only root filesystem and `/srv` mounted read-only. The dump jobs
  never see the B2 key or the restic password, nor a database owner's
  password: the Postgres ones use the read-only `backup` role, whose
  password is generated on the server (`/srv/backup/dump-secrets/`).

Retention (applied from the PC): 7 daily, 4 weekly, 6 monthly.

## Changing the backup logic

1. Change files here in a PR. A new dump job also goes into the list of the
   `backup-<server>-run-dumps` Action in `main.toml`.
2. Bump `commit` of the `backup-<server>` stacks in `main.toml` to a commit
   that contains the change. **Merge with "Create a merge commit"**, not
   squash or rebase: those rewrite the sha, and the pin would point at a
   commit `main` doesn't contain.
3. Execute the `pi` resource sync in Komodo.

## Adding a server

1. Periphery on the server, connected to Core.
2. `services/backup/<server>.yaml` with its dump jobs (or none), and
   `excludes/<server>.txt`.
3. In `main.toml`, copy the `backup-pi` stack and its three procedures,
   with the new name, `SERVER=<server>` and `file_paths`, and the Action
   with that server's list of dumps.
4. On the server, as root: copy `setup/backup-host.sh` there, then run
   `prep` with that server's dump folders and their uids, and
   `pg-reader <dump> <container> <superuser> <gid>` for each Postgres
   (add `--bypass-rls` if it uses row-level security, like SparkyFitness).
   Run each dump job once by hand (`docker compose -p backup-<server>
   -f docker-compose.yaml -f <server>.yaml --profile jobs run --rm <job>`
   with `SERVER=<server>`).
5. On the PC, in your own PowerShell window: generate a new B2 master key,
   then run `setup/b2-setup.ps1 -Bucket <bucket> -Server <server>`. It makes
   the key, places the secrets, asks you to save them in Vaultwarden and
   runs `init`. Regenerate the master key afterwards and don't save it.
6. Run the procedure once from Komodo, then
   `sudo bash backup-host.sh status` on the server.

## Seeing and revoking keys

The B2 web UI doesn't list the keys `b2-setup.ps1` makes. In your own
PowerShell window, with a newly generated master key:

```powershell
pwsh -File setup/b2-keys.ps1                    # list them
pwsh -File setup/b2-keys.ps1 -Delete backup-pi  # revoke one
```

If a server is compromised, delete its key first: what it already
uploaded stays under Object Lock either way. Then rebuild the server and
run `b2-setup.ps1` for it again; it keeps the existing restic password.
Generate a new master key afterwards and don't save it.

## Restoring

From any machine with restic, the repository URL, the server's restic
password and a key that can read the bucket (the admin key or the server's
own):

```sh
export RESTIC_REPOSITORY=s3:https://s3.<region>.backblazeb2.com/<bucket>/<server>
export AWS_ACCESS_KEY_ID=<key id> AWS_SECRET_ACCESS_KEY=<key>   # read from Vaultwarden
restic snapshots
restic restore latest --target /tmp/restore --include /srv/backup/dumps
```

- Infisical: `pg_restore` `dumps/infisical/db.dump` into an empty
  database. It also needs `/srv/infisical/secrets` (the `encryption_key`).
- OpenBao: see [its README](../openbao/README.md#restoring). It also needs
  `/srv/openbao/secrets/unseal.key` (in the snapshot, and in Vaultwarden).
- BookOrbit: `pg_restore` `dumps/bookorbit/db.dump` into an empty
  database, with `/srv/bookorbit/data` from the snapshot. The books are
  not backed up (replaceable, and too big): they come from their own
  disk, at the same paths, or the library rescans what is left.
- n8n: `pg_restore --no-owner` `dumps/n8n/db.dump` into an empty database
  owned by `n8n`, with `/srv/n8n/home` from the snapshot. Its
  `.n8n/config` holds the encryption key; it must match
  `N8N_ENCRYPTION_KEY` in Infisical `/n8n` (also in Vaultwarden), or n8n
  refuses to start. Past runs are listed, but without their data.
- Vaultwarden: stop it, put `dumps/vaultwarden/db.sqlite3` in place as
  `data/db.sqlite3` with the rest of `data/`, and start it.
- Uptime Kuma: stop it, put `dumps/uptime-kuma/kuma.db` in place as
  `data/kuma.db` (owned 65522, no `-wal`/`-shm` files next to it) with
  the rest of `data/`, and start it.
- Grafana: stop it, put `dumps/grafana/grafana.db` in place as
  `/srv/grafana/grafana/grafana.db` (owned 65518), and start it with the
  same `GRAFANA_SECRET_KEY` (Infisical `/grafana`, also in Vaultwarden),
  or it can't read the data source passwords saved in the UI. Logs,
  metrics and traces start empty.
- Vikunja: stop it, delete `vikunja.db-wal` and `vikunja.db-shm` in
  `/srv/vikunja/db`, put `dumps/vikunja/vikunja.db` there as `vikunja.db`
  and restore `/srv/vikunja/files` (all owned 65514), then start it.
- SparkyFitness: restore `dumps/sparkyfitness/db.dump` into a new
  `sparkyfitness-db` as the role `sparky`, and `/srv/sparkyfitness/uploads`
  (owned 65509). Use the same keys (Infisical `/sparkyfitness`), then rerun
  `pg-reader` with `--bypass-rls`.
- site-stats: stop it, put `/srv/site-stats/site-stats.db` back from the
  snapshot (owned 65503), and start it.
- ntfy is not backed up: recreate the owner's account
  (`services/ntfy/README.md`).
- After restoring a Postgres database, rerun `pg-reader` for it: a dump
  does not carry roles, so the `backup` role is gone.
- Komodo: `km database restore` from the `/srv/komodo/backups` folder.

If files were hidden (deleted) by an attacker, unhide them first: in the
B2 web UI, show hidden files and unhide them, which removes the hide
markers. restic only sees the current versions.
