# sparkyfitness-mcp: SparkyFitness for Claude on the web and the phone

**One of the two things on the Pi that the internet can reach** (the other is
`services/vikunja-mcp`, built the same way). Claude's web and phone apps
connect to MCP servers from Anthropic's servers, which can't reach the
tailnet. This stack publishes SparkyFitness's MCP server to them, and nothing
else, at `https://sparkyfitness-mcp.<tailnet>.ts.net/mcp`. Komodo stack
`sparkyfitness-mcp` deploys this folder.

```
Anthropic -> Tailscale Funnel -> tailscale -> gateway -> sparkyfitness
```

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `sparkyfitness-mcp-tailscale` | `tailscale/tailscale:v1.104.7` | 65507 | `egress`, `gateway` | `/srv/sparkyfitness-mcp/tailscale` (node key, certificate) |
| `sparkyfitness-mcp-gateway` | `traefik:v3.7.20` | 65506 | `gateway`, `sparkyfitness_mcp` | none |

What a request has to pass:

1. **Path:** only `/mcp`. Anything else is a 404, so the app, its login and
   its sign-up page stay on the tailnet.
2. **Address:** only Anthropic's connector ranges. Anyone else gets a 403.
   Tailscale sets the caller's address itself, so it can't be faked.
3. **A personal SparkyFitness API key.** This is the real lock: everyone's
   Claude comes from the same addresses. A key opens only its owner's diary.

Tailscale's relays pass the traffic on encrypted; it is decrypted on the Pi.
No router port is open. The node is in no tailnet grant, so it can't open
connections to other tailnet devices. Like every container with an `egress`
network, `sparkyfitness-mcp-tailscale` can reach the internet and the home
LAN.

## First deploy

1. **Tailscale, DNS page:** MagicDNS on, HTTPS certificates enabled (already
   so for `vikunja-mcp`).
2. **Tailscale, Access controls:** the tag, and Funnel for that tag. No grant
   for it.

   ```json
   "tagOwners": { "tag:sparkyfitness-mcp": ["autogroup:admin"] },
   "nodeAttrs": [ { "target": ["tag:sparkyfitness-mcp"], "attr": ["funnel"] } ],
   ```
3. **On the Pi,** the folder, and the node's one-time login. It prints a link;
   open it as the tailnet's admin and choose Connect. The login stays in the
   folder, so the stack needs no auth key.

   ```sh
   sudo install -d -o root -g root -m 0700 /srv/sparkyfitness-mcp
   sudo install -d -o 65507 -g 65507 -m 0700 /srv/sparkyfitness-mcp/tailscale
   sudo docker run --rm --name sparkyfitness-mcp-login --user 65507:65507 \
     --read-only --cap-drop ALL --security-opt no-new-privileges:true \
     --tmpfs /tmp -v /srv/sparkyfitness-mcp/tailscale:/var/lib/tailscale \
     --entrypoint sh tailscale/tailscale:v1.104.7 -c '
       tailscaled --tun=userspace-networking --statedir=/var/lib/tailscale \
         --socket=/tmp/tailscaled.sock >/tmp/log 2>&1 &
       sleep 3
       tailscale --socket=/tmp/tailscaled.sock up --hostname=sparkyfitness-mcp \
         --advertise-tags=tag:sparkyfitness-mcp --timeout=15m'
   ```
4. **Merge, then Execute the `pi` sync.** Deploy `sparkyfitness` first (it
   makes the `sparkyfitness_mcp` network), then `sparkyfitness-mcp`. It is
   public from here on.
5. **Check it from a phone with Tailscale off:** `/` says
   `404 page not found` and `/mcp` says `Forbidden`. The name can take 10
   minutes to appear.

## Connecting Claude

Each person does this once, with their own SparkyFitness account:

1. SparkyFitness → Settings → Developer & Integrations → API Key Management:
   a key of its own for Claude.
2. claude.ai → Customize → Connectors → Add custom connector: the address
   above, sign-in **API key**, sent as **Authorization: Bearer**. If there is
   no API key choice, add the request header `Authorization` with the value
   `Bearer <key>`. OAuth doesn't work here: its login page is on the tailnet.

It then works on the web, in the desktop app and on the phone.

## Turning it off

- **Right now:** stop the `sparkyfitness-mcp` stack in Komodo. SparkyFitness
  itself isn't affected.
- **A leaked key:** delete it in SparkyFitness's settings.
- **For good:** also remove the machine and the `funnel` attribute in
  Tailscale.

## When something is wrong

- **It times out from a device on the tailnet:** expected. There the name
  points straight at the node, which no grant allows.
- **Claude gets a 403:** compare the ranges in `dynamic/mcp.yaml` with
  "Outbound IP addresses" at
  `https://platform.claude.com/docs/en/api/ip-addresses`. The gateway's log
  shows the address of every caller. If the address is right, the `gateway`
  subnet and `trustedIPs` in `traefik.yaml` differ.
- **Claude gets a 401:** the API key is wrong, deleted or expired.
- **Claude gets a 429:** more than 10 requests a second for a while, or more
  than about 100 with one key without a minute's pause.
- **`sparkyfitness-mcp-tailscale` is unhealthy:** it isn't logged in. Stop the
  stack and repeat the login in step 3.
- **Not in Uptime Kuma:** the Pi uses the tailnet's DNS, so a check from there
  would time out like any tailnet device. Both containers have healthchecks
  instead, which Komodo shows.
