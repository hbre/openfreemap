# linux_host in Docker

Use this to run linux_host as a container instead of deploying it to a server over SSH. The container runs the same sync as a deployed server: it downloads the tile images, mounts them, writes the nginx config and serves the tiles, TileJSON, styles, fonts and sprites with nginx.

The container serves **plain HTTP on port 80**. TLS ends at a reverse proxy in front of it, for example Traefik, Caddy, nginx or a corporate proxy. Certificates and ACME are the proxy's job.

## Requirements

- A Linux host whose kernel supports btrfs and loop devices. Docker Desktop and Podman machines on macOS work for a `monaco` test, if the Podman machine is rootful.
- The container runs **privileged**, because it loop-mounts the btrfs tile images. Run it only on a host you dedicate to this, as for a deployed server.
- Disk space as in the [self-hosting requirements](self_hosting.md#system-requirements): 200 GB for planet, 400 GB with `auto_update: true`.

## Configure

```bash
cp docker/tileserver/config.example.jsonc config/linux_host/docker.jsonc
```

Edit `config/linux_host/docker.jsonc`:

- `domain`: the public domain the reverse proxy serves. TileJSON and styles point to `https://<domain>`.
- `cert`: keep `{ "type": "none" }`. nginx then listens on port 80 only, without TLS and without the HTTPS redirect. The container refuses to start with any other cert type: port 443 is not published and ACME state is not kept.
- `hosts`: required by the schema, not used. Keep `["docker"]`.
- `areas`: start with `["monaco"]`, then switch to `["planet", "monaco"]`.

All other keys work as in [config.sample.jsonc](../config/linux_host/config.sample.jsonc). The `proxy` and `mirrors` blocks are not used in the container; see [Restricted network](#restricted-network).

## Run

With the published image `ghcr.io/hbre/openfreemap-tileserver:latest`, built for `linux/amd64` and `linux/arm64`, so it also runs natively on Apple silicon. `:latest` follows the fork's `main` and is rebuilt every Monday for Debian and nginx updates; `:sha-<commit>` pins one build.

```bash
cd docker/tileserver
docker compose pull
docker compose up -d
docker compose logs -f
```

Or build the image locally from this checkout instead of pulling it:

```bash
docker compose up -d --build
```

The first sync starts right away and repeats every minute (`OFM_SYNC_INTERVAL` changes the pause in seconds). Check it, with the Host header the proxy will send:

```bash
curl -sI -H 'Host: tiles.example.com' http://localhost:8080/monaco
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: tiles.example.com' http://localhost:8080/monaco/latest/14/8529/5975.pbf
```

Downloaded images, assets and TileJSON files live in the `ofm_data` volume. A container restart or a new image keeps them and does not download them again.

Each container start does what a deploy does: it removes the sync state and generated nginx sites, and deletes images of areas that are no longer in `areas`.

## Reverse proxy

Point the proxy at port 8080 of the host, or at port 80 of the container in a shared Docker network. `compose.yaml` publishes port 8080 on `127.0.0.1` only, so the plain HTTP port is not reachable past the proxy. For a proxy on another host, publish it on an interface only that proxy can reach.

- **Pass the Host header through.** nginx only answers for the configured domain, and drops connections for any other host without a response.
- Do not add `Cache-Control`, CORS or compression. nginx already sets them per path, and the tiles are served pre-compressed with `Content-Encoding: gzip`.

A minimal nginx proxy server:

```nginx
location / {
    proxy_pass http://127.0.0.1:8080;
    proxy_set_header Host $host;
}
```

Caddy keeps the Host header by default:

```
tiles.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

## Restricted network

Pass the proxy at build time and at runtime, in `compose.yaml`:

- Build args `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` for apt, the nginx repository and `uv sync`.
- Build args `NGINX_KEY_URL`, `NGINX_REPO_URL` and `UV_DEFAULT_INDEX` replace the nginx.org and PyPI sources with mirrors. `BASE_IMAGE` and `UV_IMAGE` replace the base images.
- The `environment` variables `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` for the sync. It needs `https://btrfs.openfreemap.com/` and `https://assets.openfreemap.com/`, and `https://api.telegram.org/` if Telegram is set.

The image contains Python and all packages. At runtime the container only downloads tiles and assets.

## How it works

- `entrypoint.sh` runs under `tini`. It validates the config, cleans up as a deploy would, then runs `linux_host.py sync` in a loop.
- Without systemd, the sync starts nginx with `nginx` and reloads it with `nginx -s reload`.
- The container's `/dev` holds only the loop device nodes that existed at start. The entrypoint creates `/dev/loop0` to `/dev/loop255`, so `mount -o loop` finds the device the kernel hands out.
- On stop, the entrypoint ends the sync, stops nginx and unmounts the images.
- The sync log goes to `docker logs`, and so does the nginx error log. The access log is written to `/data/ofm/linux_host/logs_nginx/` in the volume. Nothing rotates it in the container.

## Failure patterns

| Symptom                                   | Cause and fix                                                                                                         |
| ----------------------------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `failed to setup loop device`             | The container is not privileged, or the Podman machine is rootless. Run it privileged on a rootful engine.            |
| `unknown filesystem type 'btrfs'`         | The host kernel lacks btrfs. Load the `btrfs` module on the host.                                                     |
| `curl: (52) Empty reply from server`      | The request's Host header is not the configured domain. Pass it through at the proxy.                                 |
| `linux_host config not found`             | The config is not mounted at `/data/ofm/config/linux_host/config.jsonc`.                                              |
| `Configuration validation failed`         | The config does not match the schema. The message names the key.                                                      |
| `cert type must be none in the container` | A domain uses `letsencrypt`, `upload` or `dummy`. Set `"cert": { "type": "none" }`; TLS belongs to the reverse proxy. |
