# Openflare Connector for Umbrel

This community-app-store app installs `openflared`, the outbound-only Openflare
connector, on umbrelOS.

## Add the store

1. Open **App Store → Community App Stores** in umbrelOS.
2. Add `https://github.com/martintondel02/openflare-umbrel`.
3. Install **Openflare Connector**.

## Enroll

In your Openflare panel, open **Servers → Add server** and copy the panel URL,
edge endpoint and one-time enrollment token into the app.

The connector:

- opens no inbound ports
- does not need a Docker socket or privileged access
- persists enrollment in `${APP_DATA_DIR}/data`
- runs `openflared run` and `openflared tunnel` under a small supervisor
- is updated through the Umbrel app store, not by a container self-updater

## Publishing a local app

Resource targets are configured in the Openflare panel. For services running on
the same Umbrel, use `host.docker.internal:<port>` as the target host. The
connector container includes the `host-gateway` host mapping for this.

## How it runs

The Umbrel app uses the public `python:3.12-slim-bookworm` image and mounts
this repository's `connector.py`. On first start it downloads the pinned,
signed `openflared-linux-<arch>-0.5.0` artifact from
`https://get.openflare.no/downloads/` and verifies its SHA-256 before running it.

No custom registry image is required. The container opens no inbound ports and
does not receive the Docker socket.
