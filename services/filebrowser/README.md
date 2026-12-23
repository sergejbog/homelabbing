# filebrowser: the Pi's cloud drive

`https://cloud.pi.sniperoo.app`, tailnet only, behind the Pi's Traefik
(route file `services/traefik/dynamic/filebrowser.yaml`). Komodo stack
`filebrowser` deploys this folder.
[FileBrowser Quantum](https://github.com/gtsteffaniak/filebrowser)
(Apache-2.0) shows folders of the USB drives in the browser, with upload and
download.

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `filebrowser` | `ghcr.io/gtsteffaniak/filebrowser:2.1.1-stable-slim` | 65505 | `proxy` | `/srv/filebrowser/data` (SQLite), `/var/cache/filebrowser` (thumbnails, index, zips in progress), `/mnt/drives` (the USB drives) |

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
| Cloud | `/mnt/drives/cloud` (the folder `Cloud` on the Toshiba) | everything |
| USB drives → Toshiba | `/mnt/drives/hdd/Toshiba` | look and download |
| USB drives → Verbatim | `/mnt/drives/hdd/Verbatim` | look and download |

The old data is protected twice: the source is `readOnly` in
`config/config.yaml`, and the container gets it as a read-only mount. To
work on an old file, copy it to Cloud first.

- **Search works only in Cloud**, and folders in USB drives show 4 KB instead
  of their size. Both need an index, and the Toshiba alone holds about 1.4
  million files, too many for the Pi.
- **The files are not backed up.** The nightly backup covers `/srv` only.
  Don't keep the only copy of anything important in Cloud.
- A power cut or a pulled cable during an upload can damage the drive's file
  system, old files included. Unmount the Toshiba before unplugging it (below).
- Deleting in the app is final; there is no recycle bin.
- The Toshiba is SMR: long uploads can drop to 2-3 MB/s.
- A folder download is zipped on the SD card first, so it is limited to
  5 GB (`maxArchiveSize`). Single files have no such limit.

## The drive's mounts

In the Pi's `/etc/fstab`:

```text
UUID=FC6E3FE36E3F94FC /mnt/hdd-rw ntfs-3g rw,nofail,noatime,big_writes,windows_names,uid=65505,gid=65528,umask=0027,x-systemd.device-timeout=30s,x-systemd.before=docker.service 0 0
/mnt/hdd-rw /mnt/hdd none bind,ro,nofail,x-systemd.requires-mounts-for=/mnt/hdd-rw,x-systemd.before=docker.service 0 0
/mnt/hdd-rw/Cloud /mnt/drives/cloud none bind,nofail,x-systemd.requires-mounts-for=/mnt/hdd-rw,x-systemd.before=docker.service 0 0
/mnt/hdd /mnt/drives/hdd/Toshiba none bind,ro,nofail,x-systemd.requires-mounts-for=/mnt/hdd,x-systemd.before=docker.service 0 0
UUID=E0DE8D49DE8D1944 /mnt/drives/hdd/Verbatim ntfs-3g ro,nofail,noatime,uid=65505,gid=65505,umask=0027,x-systemd.device-timeout=30s,x-systemd.before=docker.service 0 0
```

- `/mnt/hdd-rw` is the Toshiba itself. Only `Cloud` from it goes into a
  container writable. `/mnt/hdd` is a read-only view for everything else
  (BookOrbit too).
- The container gets `/mnt/drives` and nothing else.
- The Verbatim is mounted read-only as a whole, with no upload folder: its
  cable drops the connection at random, and a drop during a write can damage
  the files that are already there.
- `uid=65505`: the app must own the files. Otherwise copying a folder stops
  halfway, because only the owner may set a folder's date.
- `gid=65528`: BookOrbit may read.
- So on the Pi itself, looking at the drive needs `sudo`.
- `windows_names` refuses names that Windows can't open.

### When a drive drops out

`pi-usb-drives` (`hosts/pi/README.md`, "USB drives") clears its mounts and
mounts it again when it is back. The apps keep running, with an empty folder
in its place meanwhile. An upload or download in progress fails; start it
again.

### Unplugging a drive

The Verbatim can be pulled out at any time, since nothing writes to it. The
Toshiba has to be unmounted first, with the service stopped, or it would mount
the drive again:

```bash
sudo systemctl stop pi-usb-drives
sudo docker stop filebrowser bookorbit
sudo umount "/srv/bookorbit/books/Dylan Dog" /mnt/drives/cloud /mnt/drives/hdd/Toshiba /mnt/hdd /mnt/hdd-rw
```

After plugging it in again:

```bash
sudo systemctl start pi-usb-drives
sudo docker start bookorbit filebrowser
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

Read-only, it needs no deploy:

1. `sudo blkid` shows its UUID. Make its folder: `sudo mkdir /mnt/drives/hdd/<name>`.
2. Copy the Verbatim's line in `/etc/fstab`, with the new UUID and folder.
3. `sudo systemctl daemon-reload`. `pi-usb-drives` mounts it within a minute,
   and it appears under USB drives.

For a writable folder on it, mount the drive like the Toshiba, bind that folder
to `/mnt/drives/<name>`, add a source in `config/config.yaml`, deploy, and give
your account access to it in Settings → User Management.

## Backups

The nightly backup copies `/srv/filebrowser/data` as plain files. It holds
only the account and the app's settings, so there is no dump job: if the
copy is torn, make the account again (step 3).

## Upgrades

Read the release notes first and bump the tag and the digest together. Stay
on `-stable` tags; the betas change the database format.
