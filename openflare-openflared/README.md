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

## Image

`ghcr.io/martintondel02/openflared-umbrel:0.5.0`
