# Openflare Umbrel Community App Store

Add this repository as a community app store in umbrelOS:

`https://github.com/martintondel02/openflare-umbrel`

Then install **Openflare Connector** to join this Umbrel to a self-hosted
Openflare panel.

- Website: <https://openflare.no>
- Get Openflare: <https://get.openflare.no>
- App source: this repository (public); the connector wrapper is
  `openflare-openflared/connector.py.template`
- Support: <https://github.com/martintondel02/openflare-umbrel/issues>

## Updating

umbrelOS only re-copies a whitelist of files when an installed app is updated:
`docker-compose.yml`, top-level `*.template`, `exports.sh`, `torrc`, `hooks`
and `umbrel-app.yml`. That is why the setup script lives in
`connector.py.template` and is mounted from `${APP_DATA_DIR}/connector.py`:
the compose file and the rendered script both update. Files outside that
whitelist are copied only on a fresh install.

When this repository changes, refresh the store in umbrelOS and update the app.
The `version` field in `openflare-openflared/umbrel-app.yml` must increase for
umbrelOS to offer the update.

## Layout

```text
umbrel-app-store.yml          # store metadata (id must prefix every app id)
openflare-openflared/
  umbrel-app.yml              # app manifest (id must match the folder name)
  docker-compose.yml          # app definition; all host paths must be absolute
  connector.py.template       # rendered to ${APP_DATA_DIR}/connector.py
  data/.gitkeep               # keeps ${APP_DATA_DIR}/data owned by 1000:1000
```

## Validate locally

The `validate` GitHub workflow runs these checks on every push:

```sh
python3 -c 'import re, yaml; store = yaml.safe_load(open("umbrel-app-store.yml")); app = yaml.safe_load(open("openflare-openflared/umbrel-app.yml")); assert store["id"] == "openflare" and app["id"] == "openflare-openflared" and app["id"].startswith(store["id"] + "-") and re.fullmatch(r"[a-z][a-z0-9-]*", app["category"]); print(app["id"], app["version"])'

# The template must survive envsubst byte-for-byte and stay valid Python.
! grep -nE '\$[A-Za-z_{]' openflare-openflared/connector.py.template
envsubst < openflare-openflared/connector.py.template \
  | cmp - openflare-openflared/connector.py.template
python3 -c 'import ast; ast.parse(open("openflare-openflared/connector.py.template").read())'

# app_proxy gets its image from umbrelOS, so merge a stub fragment to make
# `docker compose config` resolvable locally.
mkdir -p /tmp/openflare-app-data/data
envsubst < openflare-openflared/connector.py.template \
  > /tmp/openflare-app-data/connector.py
APP_DATA_DIR=/tmp/openflare-app-data APP_PROXY_PORT=3047 \
  docker compose -f /tmp/docker-compose.app_proxy.yml \
  -f openflare-openflared/docker-compose.yml config
```

`/tmp/docker-compose.app_proxy.yml` is the stub used in
`.github/workflows/validate.yml`.
