# ntfy: push notifications on the Pi

`https://ntfy.pi.sniperoo.app`, tailnet only, behind the Pi's Traefik
(route file `services/traefik/dynamic/ntfy.yaml`). Komodo stack `ntfy`
deploys this folder. Komodo's alerts, Uptime Kuma and later n8n and the
niche-sites pipelines publish here; the owner's Android phone subscribes.

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `ntfy` | `binwiederhier/ntfy:v2.38.3` | 65523 | `proxy` (internal) | `/srv/ntfy/cache` (messages), `/srv/ntfy/lib` (`user.db`) |

The image is pinned by multi-arch digest; the container is `read_only`
with `cap_drop: ALL`. It has **no internet access**: the Android app holds
its own connection to this server over Tailscale, so nothing goes through
ntfy.sh. (An iPhone would need `upstream-base-url: https://ntfy.sh` in
`server.yml` and an egress network: iOS only wakes apps through Apple's
push, relayed by ntfy.sh.)

## Who may do what (`server.yml`)

- Everyone is denied by default (`auth-default-access: deny-all`).
- **Anyone who can reach ntfy may publish to `alerts-*`, but not read.**
  That is tailnet devices plus the containers on the `proxy` network.
  Komodo's ntfy alerter has no auth field, and a token in its URL would
  be committed to this public repo by the managed sync. The worst abuse
  is alert spam.
- The owner's `admin` account reads and writes every topic.

Topics, one per source:

| Topic | Publisher | URL it uses |
|---|---|---|
| `alerts-komodo` | Komodo alerter `ntfy` (`main.toml`): failed procedures (backups), stack and server alerts, pending syncs | `http://ntfy:8080/alerts-komodo` |
| `alerts-uptime` | Uptime Kuma | server `http://ntfy:8080` |
| `alerts-<name>` | anything new: n8n, scripts, niche-sites pipelines | `http://ntfy:8080/alerts-<name>` from a container on `proxy`, `https://ntfy.pi.sniperoo.app/alerts-<name>` from the tailnet |

```sh
curl -H "Title: Test" -H "Priority: high" -d "Hello from the tailnet" https://ntfy.pi.sniperoo.app/alerts-test
```

## First deploy

1. On the Pi, make the folders:

   ```sh
   sudo install -d -o root -g root -m 0700 /srv/ntfy
   sudo install -d -o 65523 -g 65523 -m 0700 /srv/ntfy/cache /srv/ntfy/lib
   ```

2. Deploy the `traefik` stack (new route file), then the `ntfy` stack.
3. Create your account. It asks for the password twice; generate one in
   Vaultwarden and save it there:

   ```sh
   sudo docker exec -it ntfy ntfy user add --role=admin serbog
   ```

   The account lives only in `/srv/ntfy/lib/user.db`. It isn't declared in
   `server.yml`, so a deploy never touches it.
4. On the phone:
   - Tailscale: keep **Always-on VPN** on (Android settings → VPN), so the
     subscription stays connected.
   - ntfy app (F-Droid or Google Play): Settings → **Manage users** → add
     `https://ntfy.pi.sniperoo.app` with `serbog` and the password.
   - **+** → topic `alerts-komodo`, tick **Use another server**, enter
     `https://ntfy.pi.sniperoo.app`. The same again for `alerts-uptime`.
   - Allow the app to ignore battery optimisation when it asks; otherwise
     Android delays the messages.
5. Send the test message above to `alerts-komodo`; it should arrive within
   seconds.

## Backups

None, on purpose (`/srv/ntfy` is in `services/backup/excludes/pi.txt`).
Messages expire after 24 h, and `user.db` holds only your account. After a
restore, run step 3 again with the same password and the phone keeps
working.

## Upgrades

Bump the tag and the digest (`docker buildx imagetools inspect
binwiederhier/ntfy:<version>` prints it), then deploy. Read the release
notes for `server.yml` changes first.
