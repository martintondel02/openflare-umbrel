# Openflare Connector for Umbrel

This community-app-store app installs `openflared`, the outbound-only Openflare
connector, on umbrelOS.

## Add the store

1. Open **App Store → Community App Stores** in umbrelOS.
2. Add `https://github.com/martintondel02/openflare-umbrel`.
3. Install **Openflare Connector**.

After this package changes, refresh the community store in umbrelOS and update
the app; the version bump makes the update available.

## Enroll

In your Openflare panel, open **Servers → Add server** and copy the panel URL,
edge endpoint and one-time enrollment token into the app.

The connector:

- opens no inbound ports
- does not need a Docker socket or privileged access
- persists enrollment in `${APP_DATA_DIR}/data`
- runs `openflared run` and `openflared tunnel` under a small supervisor
- is updated through the Umbrel app store, not by a container self-updater

The panel must be reachable over HTTPS (or HTTP) with a publicly trusted
certificate; the connector uses the system trust store. If the panel's edge has
not started yet, enrollment can succeed but `openflared tunnel` will stop with
`no edge fingerprint saved`. Start the edge, then use **Reconfigure** and enroll
with a fresh one-time token.

## Publishing a local app

Resource targets are configured in the Openflare panel. For services running on
the same Umbrel, use `host.docker.internal:<port>` as the target host. The
connector container includes the `host-gateway` host mapping for this.

The app URL is served on Umbrel port `3047` (the manifest `port`), while the
container itself listens on `3000`. The separate host port avoids colliding
with other apps such as ThunderHub that also use `3000`.

## How it runs

The Umbrel app uses the public `python:3.12-slim-trixie` image and mounts the
rendered setup script:

1. `connector.py.template` is copied into `${APP_DATA_DIR}` by umbrelOS.
2. umbrelOS renders it with `envsubst` to `${APP_DATA_DIR}/connector.py` on
   install, start and update (top-level `*.template` files are on the update
   whitelist, so script fixes arrive through normal app updates).
3. `docker-compose.yml` mounts `${APP_DATA_DIR}/connector.py` read-only at
   `/app/connector.py`. The source must be absolute: umbreld adds its own
   compose fragments before the app's file, so Compose resolves relative
   sources against umbreld's directory, not the app data directory.

The template must not contain shell-style variable references (a dollar sign
followed by a name or brace), because `envsubst` would replace them. The
validate workflow enforces this.

On first start the connector downloads the pinned, checksum-verified
`openflared-linux-<arch>-<version>` artifact from
`https://get.openflare.no/downloads/` and runs it. No custom registry image is
required. The container opens no inbound ports and does not receive the Docker
socket.

## Troubleshooting

- **`can't find '__main__' module in '/app/connector.py'`** — this was the
  pre-0.6.2 package. Update the app (or reinstall it) to 0.6.2 or newer.
- **Connector binary not ready** — the Umbrel cannot reach
  `get.openflare.no`; check outbound connectivity, then restart the app.
- **Tunnel keeps stopping** — check the log panel. The most common cause is an
  edge endpoint that is wrong or not started yet; reconfigure with a new token
  after the edge is up.
- **Setup page unreachable** — the app is on host port `3047`. Another app using
  that port would conflict; report it and we can move it again.
