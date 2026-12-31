# koreader-updates: plugins for the Kindle

`https://kindle.pi.sniperoo.app`, tailnet only, behind the Pi's Traefik
(route file `services/traefik/dynamic/koreader-updates.yaml`). Komodo stack
`koreader-updates` deploys this folder.

The Pi collects KOReader plugins from GitHub, public and private, and offers
them to the Kindle. On the Kindle, **Tools > More tools > Pi Updates** lists
them; nothing installs without a tap there.

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `koreader-updates` | `python:3.13-alpine`, pinned by digest | 65504 | `proxy`, `egress` (10.91.4.0/24) | `/var/cache/koreader-updates`, not backed up |

- `app/updates.py` checks GitHub every 6 hours, when the Kindle opens the
  list, and within a minute of a change to `config/`. Standard library only, about 30 MB of memory.
- `config/plugins.toml` is the list. `config/patches/` holds KOReader user
  patches. `config/piupdates.koplugin/` is the Kindle's side, which updates
  itself the same way.
- If a check fails, the last good version stays on offer and the Kindle shows
  why. After 3 days without a good check the monitor alerts.

## Add a plugin

Add it to `config/plugins.toml`, merge, and deploy the stack:

```toml
[[plugin]]
name = "example"                  # the folder without .koplugin
repo = "someone/example.koplugin" # its latest release
```

`asset`, `keep`, `branch` and `original` are explained at the top of the file.
Before adding a plugin that is already on the Kindle, check for files it
writes into its own folder (LocalSend's `certs`) and list them in `keep`.

## Your own plugin, or your own version of one

Three ways, from small to large:

1. **A small change to someone's plugin: a patch.** A KOReader user patch in
   `config/patches/` changes the plugin while it runs, so the plugin's own
   updates carry on. It can break when the plugin changes, so let it check
   the version, like `2-bookorbit-tidy.lua` does.
2. **A new feature in someone's plugin: your own repository**, with their
   repository as a second remote. Point `repo` and `branch` at yours and
   `original` at theirs. The Kindle then shows when theirs has moved; merge it
   when it is worth it. Keep your code in files of its own with few hooks into
   theirs, so merges stay easy.
3. **A plugin of your own:** a repository with `main.lua` and `_meta.lua`, and
   `branch = "main"`. Every push is offered at the next check.

A repository must hold real files. GitHub turns a link (symlink) into a text
file in its downloads, so the check refuses it.

Not in the list on purpose: BookOrbit's plugin (the BookOrbit server offers
the version that fits it) and Tailscale's (a bad update would cut the Kindle
off from the Pi).

## GitHub token

Only needed for private repositories. On GitHub: Settings > Developer settings
> Fine-grained tokens. Repository access: only the plugin repositories.
Permissions: Contents, read-only. Store it in [OpenBao](../openbao), in
`homelab`, secret `koreader-updates`, key `GITHUB_TOKEN`. The secret must exist
for the deploy to work; without private repositories the value can be empty.

The token stays on the Pi: it goes to api.github.com only, not to GitHub's
download hosts and not to the Kindle.

## First deploy

1. In OpenBao, make the secret `homelab/koreader-updates` with the key
   `GITHUB_TOKEN` (empty if you have no token).
2. On the Pi: `sudo install -d -o 65504 -g 65504 -m 0750 /var/cache/koreader-updates`
3. In Komodo, run the resource sync, then deploy `koreader-updates`, `traefik`,
   `uptime-kuma` and `glance`.
4. Open `https://kindle.pi.sniperoo.app` on a tailnet device: it lists every
   plugin with its version.
5. Copy `config/piupdates.koplugin` to `koreader/plugins/` on the Kindle once,
   over USB. After that it updates itself.

## How the Kindle installs

It checks the server's certificate and name (KOReader itself doesn't), then
the size and SHA-256 of the download. It unpacks next to the plugins, keeps
the files in `keep`, and swaps the folders. The version before stays in
`koreader/piupdates/previous`, and "Go back" swaps it in again. If the battery
dies during a swap, the next start undoes it.

## Tests

```sh
python -m unittest discover -s services/koreader-updates/tests
```
