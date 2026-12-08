# check=skip=SecretsUsedInArgOrEnv
# NGINX_KEY_URL is a public URL of nginx's signing key, not a secret.
# OpenFreeMap tile server (linux_host) as a container: the sync loop and nginx. By default nginx serves
# plain HTTP on port 80 behind a reverse proxy; with a TLS cert type it serves port 443
# itself. See docs/docker.md.
#
# Build from the repo root:
#   docker build -f docker/tileserver/Dockerfile -t openfreemap-tileserver .

# Overridable for internal registries and mirrors.
ARG BASE_IMAGE=debian:trixie-slim
# Pinned, so a uv release cannot change the build of an unchanged commit.
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.13

FROM ${UV_IMAGE} AS uv

FROM ${BASE_IMAGE}

ARG NGINX_KEY_URL=https://nginx.org/keys/nginx_signing.key
ARG NGINX_REPO_URL=https://nginx.org/packages/mainline/debian
# Optional PyPI mirror, e.g. https://mirror.example.internal/pypi/simple
ARG UV_DEFAULT_INDEX=

# Debian trixie ships Python 3.13, so uv never downloads an interpreter.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        aria2 btrfs-progs ca-certificates curl mount openssl python3 tini util-linux \
    && install -d /etc/apt/keyrings \
    && curl -fsSL "$NGINX_KEY_URL" -o /etc/apt/keyrings/nginx.asc \
    && . /etc/os-release \
    && echo "deb [signed-by=/etc/apt/keyrings/nginx.asc] $NGINX_REPO_URL $VERSION_CODENAME nginx" \
        > /etc/apt/sources.list.d/nginx.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends nginx nginx-module-acme \
    && rm -rf /var/lib/apt/lists/*

COPY --from=uv /uv /usr/local/bin/uv

ENV UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON=python3 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_FROZEN=1 \
    PYTHONUNBUFFERED=1

# Same layout as a deployed server: full source in /data/ofm/src, uv project root there.
WORKDIR /data/ofm/src
COPY pyproject.toml uv.lock .python-version ./
# The SSH deploy tooling (fabric) is not needed in the container.
RUN uv sync --no-dev --no-group deploy --no-install-project
COPY . .
RUN uv sync --no-dev --no-group deploy
# The scripts' `uv run` must not try to sync or download at runtime.
ENV UV_NO_SYNC=1

# nginx base config, as the deploy installs it (without the Cloudflare real-IP config).
RUN install -d /data/nginx/config /data/nginx/sites /data/nginx/logs /data/nginx/acme \
    && cp shared_lib/assets/nginx/nginx.conf shared_lib/assets/nginx/mime.types /etc/nginx/ \
    && cp shared_lib/assets/nginx/default_disable.conf /data/nginx/sites/ \
    && chown nginx:nginx /data/nginx/acme && chmod 700 /data/nginx/acme \
    && ln -sf /dev/stderr /data/nginx/logs/nginx-error.log \
    && install -d /data/ofm/config/linux_host \
    && cp config/linux_host/schema.json /data/ofm/config/linux_host/

# Mount the config read-only at /data/ofm/config/linux_host/config.jsonc.
VOLUME /data/ofm/linux_host
# 443 only with a TLS cert type. Port 80 also answers Let's Encrypt's HTTP-01 challenge.
EXPOSE 80 443
STOPSIGNAL SIGTERM

COPY docker/tileserver/entrypoint.sh /usr/local/bin/ofm-entrypoint
ENTRYPOINT ["tini", "-g", "--", "ofm-entrypoint"]
