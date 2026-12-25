# pihole: ad blocking for the home network

[Pi-hole](https://pi-hole.net/) (EUPL-1.2) is the DNS server of the home
network. It answers `0.0.0.0` for ad and tracker domains, so ads don't load on
any device, phones and TVs included. Everything else it asks 1.1.1.1 and
9.9.9.9. The web page is `https://pihole.pi.sniperoo.app`, tailnet only, behind
the Pi's Traefik (route file `services/traefik/dynamic/pihole.yaml`). Komodo
stack `pihole` deploys this folder.

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `pihole` | `pihole/pihole:2026.12.0` | root to start, DNS server 65502 | `proxy`, `dns` (10.91.6.0/24) | `/srv/pihole/data` (settings, lists, query log) |

- The image is pinned by multi-arch digest. It uses about 15 MB when idle
  (measured on the PC).
- **Settings are in `docker-compose.yaml`**, so the web page shows those as
  read-only. Block lists, allowed domains and groups are changed on the web
  page.
- **The query log shows which device looked up which name**, for 30 days. It is
  not in the backups.
- **What it can't block:** ads that come from the same domain as the content
  (YouTube, Instagram), and apps that bring their own encrypted DNS.
- Away from home, devices don't use it. That would need a global DNS server in
  Tailscale and port 53 in the tailnet policy.

## The router

TP-Link Archer AX23, `http://192.168.0.1` → Advanced → Network → DHCP Server:

| Field | Value | Before Pi-hole |
|---|---|---|
| Primary DNS | `192.168.0.73` (the Pi's cable) | `1.1.1.1` |
| Secondary DNS | `9.9.9.9` | `9.9.9.9` |

- The address is reserved on the same page. The Pi's Wi-Fi has its own,
  `192.168.0.74`, where Pi-hole answers too.
- **The second server is the backup for when the Pi is down.** It doesn't block
  anything, and devices may also use it while Pi-hole is up, so some ads can
  come through. If that happens too often, empty the field; then the internet at
  home depends on the Pi.
- Devices take over a change when they renew their address, within 2 hours, or
  when their Wi-Fi is turned off and on.

## When it is down

Devices switch to the second DNS server by themselves. Ads are back, and names
can take a few seconds to load. If it lasts, put the old primary DNS from the
table above back in the router (open it by its address: `tplinkwifi.net` is a
name too). The Pi itself keeps working: `hosts/pi/dns.conf` gives it its own DNS
servers.

After a reboot of the Pi, Pi-hole is the first container to start
(`hosts/pi/pi-staged-start.py`).

## Firewall

Published Docker ports bypass ufw, so `/usr/local/sbin/pi-docker-user-fw.sh` on
the Pi (not in this repo) drops everything that comes in from the home network.
Two IPv4 rules in it let DNS through, to this container only:

```text
-A DOCKER-USER -s 192.168.0.0/24 -d 10.91.6.2/32 -p udp --dport 53 -j RETURN
-A DOCKER-USER -s 192.168.0.0/24 -d 10.91.6.2/32 -p tcp --dport 53 -j RETURN
```

If the container's address changes, change it there too and run the script.

## First deploy

1. On the Pi: the firewall rules above, `hosts/pi/install.sh`, and

   ```bash
   sudo install -d -o root -g root -m 0700 /srv/pihole
   sudo install -d -o 65502 -g 65502 -m 0755 /srv/pihole/data
   ```

2. Merge, then Execute the `pi` sync. Deploy `traefik` (new route file) and
   `pihole`.
3. Set the password. Until then it is a random one from the container's log:

   ```powershell
   ssh.exe -t pi sudo docker exec -it pihole pihole setpassword
   ```

4. On the web page: Settings → Web interface / API → Enable 2FA, if wanted.
5. Test it from a computer at home, then change the router:

   ```powershell
   nslookup doubleclick.net 192.168.0.73   # 0.0.0.0
   nslookup github.com 192.168.0.73        # a real address
   ```

6. Pull `uptime-kuma` and `glance`: the monitor and the Glance entry appear.

## Everyday use

- **A site or app is broken:** Query Log → find the red line → Allow. To check
  that Pi-hole is the reason, use Disable Blocking → 5 minutes first.
- **Names instead of addresses:** the router doesn't tell Pi-hole the devices'
  names. Add them under Settings → Local DNS Records.
- The block list updates itself every Sunday night.

## Backups

The nightly backup copies `/srv/pihole/data` as plain files, without the query
log. To restore, put the folder back and deploy.

## Upgrades

Read the release notes first and bump the tag and the digest together. Pull the
new image before the deploy, so DNS is gone for seconds and not minutes:
`sudo docker pull pihole/pihole:<tag>@<digest>`.
