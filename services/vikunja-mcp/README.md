# vikunja-mcp: Vikunja for Claude on the web and the phone

**One of the two things on the Pi that the internet can reach** (the other is
`services/sparkyfitness-mcp`, built the same way). Claude's web and
phone apps connect to MCP servers from Anthropic's servers, which can't reach
the tailnet. This stack publishes Vikunja's MCP server to them, and nothing
else, at `https://vikunja-mcp.<tailnet>.ts.net/api/v2/mcp`. Komodo stack
`vikunja-mcp` deploys this folder.

```
Anthropic -> Tailscale Funnel -> tailscale -> gateway -> vikunja-fold -> vikunja
```

`vikunja-fold` belongs to the `vikunja` stack and adds the pointer to the
project rules (`services/vikunja/README.md`). If it is down, the gateway goes
straight to Vikunja.

| Container | Image | uid | Networks | Data |
|---|---|---|---|---|
| `vikunja-mcp-tailscale` | `tailscale/tailscale:v1.104.7` | 65512 | `egress`, `gateway` | `/srv/vikunja-mcp/tailscale` (node key, certificate) |
| `vikunja-mcp-gateway` | `traefik:v3.7.20` | 65511 | `gateway`, `vikunja_mcp` | none |

What a request has to pass:

1. **Path:** only `/api/v2/mcp`. Anything else is a 404.
2. **Address:** only Anthropic's connector ranges. Anyone else gets a 403.
   Tailscale sets the caller's address itself, so it can't be faked.
3. **Vikunja's API token.** This is the real lock: everyone's Claude comes
   from the same addresses.

Tailscale's relays pass the traffic on encrypted; it is decrypted on the Pi.
No router port is open. The node is in no tailnet grant, so it can't open
connections to other tailnet devices. Like every container with an `egress`
network, `vikunja-mcp-tailscale` can reach the internet and the home LAN.

## First deploy

1. **Tailscale, DNS page:** MagicDNS on, HTTPS certificates enabled.
2. **Tailscale, Access controls:** the tag, and Funnel for that tag only. No
   grant for it.

   ```json
   "tagOwners": { "tag:vikunja-mcp": ["autogroup:admin"] },
   "nodeAttrs": [ { "target": ["tag:vikunja-mcp"], "attr": ["funnel"] } ],
   ```
3. **On the Pi:**

   ```sh
   sudo install -d -o root -g root -m 0700 /srv/vikunja-mcp
   sudo install -d -o 65512 -g 65512 -m 0700 /srv/vikunja-mcp/tailscale
   ```
4. **Tailscale, Keys page:** Generate auth key, with Pre-approved on and the
   tag `tag:vikunja-mcp`. Reusable and Ephemeral stay off.
5. **Infisical,** Homelab → prod → folder `/vikunja-mcp`: `TS_AUTHKEY`. It
   works once, so it can stay there afterwards.
6. **Merge, then Execute the `pi` sync.** Deploy `vikunja` first (it makes
   the `vikunja_mcp` network), then `vikunja-mcp`. It is public from here on.
7. **Check it from a phone with Tailscale off:** `/` says
   `404 page not found` and `/api/v2/mcp` says `Forbidden`. The name can take
   10 minutes to appear.

## Connecting Claude

1. Vikunja → Settings → MCP: a token of its own for Claude, with an expiry
   date, and without delete permissions.
2. claude.ai → Customize → Connectors → Add custom connector: the address
   above, sign-in **API key**, sent as **Authorization: Bearer**. If there is
   no API key choice, add the request header `Authorization` with the value
   `Bearer <token>`.

It then works on the web, in the desktop app and on the phone. A connector's
token can't be changed: for a new one, remove the connector and add it again.

## Turning it off

- **Right now:** stop the `vikunja-mcp` stack in Komodo. Vikunja itself
  isn't affected.
- **A leaked token:** delete it in Vikunja's settings.
- **For good:** also remove the machine and the `funnel` attribute in
  Tailscale.

## When something is wrong

- **It times out from a device on the tailnet:** expected. There the name
  points straight at the node, which no grant allows.
- **Claude gets a 403:** compare the ranges in `dynamic/mcp.yaml` with
  "Outbound IP addresses" at
  `https://platform.claude.com/docs/en/api/ip-addresses`. The gateway's log
  shows the address of every caller.
- **Claude gets a 401:** the Vikunja token is wrong or has expired.
- **Claude gets a 429:** more than 10 requests a second for a while.
- **`vikunja-mcp-tailscale` is unhealthy:** it isn't logged in. Its log says
  why; usually the auth key was used up or has expired, so make a new one.
- **Not in Uptime Kuma:** the Pi uses the tailnet's DNS, so a check from
  there would time out like any tailnet device. Both containers have
  healthchecks instead, which Komodo shows.
