# filebrowser: the Pi's cloud drive

`https://cloud.pi.sniperoo.app`, tailnet only, behind the Pi's Traefik
(route file `services/traefik/dynamic/filebrowser.yaml`). Komodo stack
`filebrowser` deploys this folder.
[FileBrowser Quantum](https://github.com/gtsteffaniak/filebrowser)
(Apache-2.0) shows folders of the USB drive in the browser, with upload and
download.

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `filebrowser` | `ghcr.io/gtsteffaniak/filebrowser:2.1.1-stable-slim` | 65505 | `proxy` | `/srv/filebrowser/data` (SQLite), `/var/cache/filebrowser` (thumbnails, index, zips in progress), the USB drive |

- The image is pinned by multi-arch digest. The container is `read_only`
  with `cap_drop: ALL`. It uses about 50 MB when idle (measured on the PC).
- **No secrets and no internet access.**
- **Why this one:** it shows existing folders as they are, on several
  drives. OpenCloud needs a folder of its own and writes metadata onto every
  file. Seafile keeps files in its own block format. Nextcloud needs far
  more memory than the Pi has free. The original File Browser was archived
  in 2026.

## What can be changed

| Source in the app | Folder on the Pi | Access |
|---|---|---|
| Cloud | `/mnt/hdd-rw/Cloud` | everything |
| USB drive | `/mnt/hdd` | look and download |

The old data is protected twice: the source is `readOnly` in
`config/config.yaml`, and the container gets it as a read-only mount. To
work on an old file, copy it to Cloud first.

- **Search works only in Cloud.** The drive holds about 1.4 million files;
  indexing them is too much for the Pi.
- **The files are not backed up.** The nightly backup covers `/srv` only.
  Don't keep the only copy of anything important in Cloud.
- A power cut or a pulled cable during an upload can damage the drive's file
  system, old files included. Stop the container before unplugging (below).
- Deleting in the app is final; there is no recycle bin.
- The drive is SMR: long uploads can drop to 2-3 MB/s.
- A folder download is zipped on the SD card first, so it is limited to
  5 GB (`maxArchiveSize`). Single files have no such limit.

## The drive's mounts

In the Pi's `/etc/fstab`:

```text
UUID=FC6E3FE36E3F94FC /mnt/hdd-rw ntfs-3g rw,nofail,noatime,big_writes,windows_names,uid=65505,gid=65528,umask=0027,x-systemd.device-timeout=30s,x-systemd.before=docker.service 0 0
/mnt/hdd-rw /mnt/hdd none bind,ro,nofail,x-systemd.requires-mounts-for=/mnt/hdd-rw,x-systemd.before=docker.service 0 0
```

- `/mnt/hdd-rw` is the drive itself. Only `Cloud` from it goes into a
  container. `/mnt/hdd` is a read-only view for everything else (BookOrbit
  too).
- `uid=65505`: the app must own the files. Otherwise copying a folder stops
  halfway, because only the owner may set a folder's date.
- `gid=65528`: BookOrbit may read.
- So on the Pi itself, looking at the drive needs `sudo`.
- `windows_names` refuses names that Windows can't open.

If the drive is missing at boot, the container fails to start on purpose, so
uploads can't land on the SD card. After plugging it in:

```bash
sudo mount /mnt/hdd-rw && sudo mount /mnt/hdd && sudo mount "/srv/bookorbit/books/Dylan Dog"
sudo docker start filebrowser
```

Before unplugging it:

```bash
sudo docker stop filebrowser bookorbit
sudo umount "/srv/bookorbit/books/Dylan Dog" /mnt/hdd /mnt/hdd-rw
```

## First deploy

1. On the Pi, with the mounts above in place:

   ```bash
   sudo install -d -o root -g root -m 0700 /srv/filebrowser
   sudo install -d -o 65505 -g 65505 -m 0700 /srv/filebrowser/data /var/cache/filebrowser
   sudo mkdir /mnt/hdd-rw/Cloud
   ```

2. Merge, then Execute the `pi` sync. Deploy `traefik` (new route file).
3. Make the `admin` account **before** the first deploy. Otherwise the app
   makes up a password and writes it to its log, which goes to Loki. Copy
   this folder to the Pi and run it there; it asks for a password:

   ```bash
   sudo docker compose run --rm filebrowser user set admin --admin --password
   ```

4. Deploy `filebrowser`. The first login asks for a new password.
5. In the app: Settings → turn on two-factor authentication or a passkey.
6. Pull `uptime-kuma` and `glance`: the monitor and the Glance entry appear.

Forgot the password: `docker stop filebrowser`, repeat step 3, start it.

## Adding another drive

1. Mount it in `/etc/fstab` like the one above, with `uid=65505`.
2. Add a bind mount in `docker-compose.yaml`, with `create_host_path: false`
   (and `read_only: true` if it should be protected).
3. Add a source in `config/config.yaml`. For a big drive copy the rule that
   turns indexing off.
4. Deploy, then give your account access to the new source in Settings →
   User Management.

## Backups

The nightly backup copies `/srv/filebrowser/data` as plain files. It holds
only the account and the app's settings, so there is no dump job: if the
copy is torn, make the account again (step 3).

## Upgrades

Read the release notes first and bump the tag and the digest together. Stay
on `-stable` tags; the betas change the database format.
