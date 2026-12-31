# OpenBao

Keeps the passwords and keys of the other stacks, at
`https://openbao.pi.sniperoo.app` (tailnet only). [OpenBao](https://openbao.org/)
is the open-source fork of HashiCorp Vault.

It replaces Infisical, whose three containers took about 500 MB of memory and
315 MB of swap on a 4 GB Pi, for secrets that are only read during a deploy.
OpenBao took about 65 MB in a test on my PC.

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `openbao` | `openbao/openbao:2.7.4` | 65501 | `proxy`, `infisical_api` | `/srv/openbao/data` (Raft) |

## How it is set up

- **One secret per stack,** in `homelab`, named after the stack. Its keys are the
  names the compose file uses. Old versions of a value are kept.
- **Logins:**
  - `owner` signs in with a password and can do everything.
  - `pi-komodo` is Komodo's. It can read `homelab/` and nothing else.
  - `backup` can take a snapshot and read no secret.
- **The two machine logins work only from `infisical_api`,** the internal network
  with Komodo Periphery. OpenBao checks the address itself, so a stolen login is
  useless through Traefik or from another container. The network's name is left
  over from Infisical.
- **It unseals itself** with `/srv/openbao/secrets/unseal.key`, so it comes back
  after a reboot. Someone with root on the Pi can therefore read everything, the
  same as with Infisical's key before.

## Keys to keep in Vaultwarden

| Key | What for |
|---|---|
| Unseal key | Without it, the data and every backup are unreadable |
| Recovery key | Sets a new password for `owner` if you lose it: `openbao-host.sh reset-password` |

## First deploy

1. On the Pi (a copy from Windows can get line endings that break it):

   ```sh
   curl -fsSLO https://raw.githubusercontent.com/sergejbog/homelabbing/main/services/openbao/setup/openbao-host.sh
   sudo bash openbao-host.sh prep       # folders and the unseal key
   sudo bash openbao-host.sh show-key   # save it in Vaultwarden
   ```

2. In Komodo, run the resource sync, then deploy `openbao` and `traefik`.
3. On the Pi, `sudo bash openbao-host.sh init`. It asks for a new password for
   `owner`, makes the machine logins, and shows the recovery key once.
4. Sign in at `https://openbao.pi.sniperoo.app` as `owner`.
5. Deploy `uptime-kuma` and `glance`.

`init` can be run again if it was interrupted.

## Moving a stack from Infisical

1. In OpenBao, open `homelab` and make a secret named after the stack, with the
   same keys and values as in Infisical.
2. Add the stack to `OPENBAO_STACKS` in
   [`fetch-secrets-pre-deploy.sh`](../../scripts/fetch-secrets-pre-deploy.sh).
   The commands in `main.toml` stay the same.
3. Merge, then deploy the stack in Komodo. The log says "Fetching secrets from
   OpenBao".

To go back, remove it from the list and deploy again. Leave the values in
Infisical until every stack has moved.

- **Infisical also gave every stack the secrets of its root folder.** OpenBao
  doesn't: a stack that uses one needs it in its own secret.
- **A stack that uses `.env`** can't have a single quote or a line break in a
  value. The deploy stops and says so. Use `--files` for those.

## Changing a secret

Edit it in OpenBao, then deploy the stack. If the stack reads it from a file,
restart it too.

## Restoring

The nightly job writes `dumps/openbao/openbao.snap`
([backups](../backup/README.md)).

1. Put `/srv/openbao/secrets/unseal.key` back first, from the backup or from
   Vaultwarden (`show-key` prints how).
2. Start OpenBao with an empty `/srv/openbao/data` (owned 65501) and run
   `docker exec openbao bao operator init -recovery-shares=1 -recovery-threshold=1`.
   Its token is only for the next step.
3. Copy the snapshot in and restore it. It asks for that token without showing
   it:

   ```sh
   sudo install -o 65501 -g 65501 -m 0600 openbao.snap /srv/openbao/data/restore.snap
   docker exec -it openbao sh -c 'read -rs BAO_TOKEN; export BAO_TOKEN; bao operator raft snapshot restore -force /openbao/data/restore.snap'
   sudo rm /srv/openbao/data/restore.snap
   docker restart openbao
   ```

4. The old password of `owner` works again. Run
   `sudo bash openbao-host.sh machines` to make new machine logins.

## Upgrading

Read the [release notes](https://openbao.org/community/release-notes/) first,
and check that last night's snapshot exists. Change the image here and in
`services/backup/pi.yaml` together.
