#!/usr/bin/env bash
# Container entrypoint for linux_host. A container start plays the role of a deploy:
# it rebuilds disposable state and keeps downloaded images and assets. Then it runs
# the sync every minute, which mounts the images and starts or reloads nginx.
set -euo pipefail

data_dir=/data/ofm/linux_host
config=/data/ofm/config/linux_host/config.jsonc
interval=${OFM_SYNC_INTERVAL:-60}

cd /data/ofm/src

if [ ! -f "$config" ]; then
  echo "linux_host config not found: $config" >&2
  echo 'Mount your config there, see docs/docker.md.' >&2
  exit 1
fi

# Validates the config against the schema and lists the configured areas. TLS ends at
# the reverse proxy: port 443 is not published and ACME state is not kept, so every
# domain must use cert type none.
areas=$(.venv/bin/python -c '
import sys
from linux_host.linux_host_lib.linux_host_config import get_linux_host_config
config = get_linux_host_config()
tls_domains = [d["domain"] for d in config.domains if d["cert"]["type"] != "none"]
if tls_domains:
    sys.exit(
        "cert type must be none in the container, TLS ends at the reverse proxy: "
        + ", ".join(tls_domains) + ". See docs/docker.md."
    )
print(" ".join(config.areas))
')
echo "areas: $areas"

# The container's /dev only holds the loop nodes that existed at start, while
# `mount -o loop` may get a new device from /dev/loop-control. Create the nodes up
# front, so every loop device the kernel hands out is reachable.
for i in $(seq 0 255); do
  [ -e "/dev/loop$i" ] || mknod -m 0660 "/dev/loop$i" b 7 "$i"
done

# Same cleanup as clean_linux_host in the server deploy. nginx is not running yet.
rm -rf "$data_dir/state" "$data_dir/tmp" "$data_dir/runs"
rm -f /run/lock/ofm_linux_host.lock /var/run/nginx.pid /data/nginx/sites/ofm-*.conf
mkdir -p "$data_dir/versions" "$data_dir/logs_nginx" /mnt/ofm
chown nginx:nginx "$data_dir/logs_nginx"
for area_dir in "$data_dir"/versions/*/; do
  [ -d "$area_dir" ] || continue
  area=$(basename "$area_dir")
  case " $areas " in
    *" $area "*) ;;
    *)
      echo "removing images of unconfigured area: $area"
      rm -rf "$area_dir"
      ;;
  esac
done

sync_pid=
stop() {
  echo 'stopping'
  # tini -g has already sent the signal to the sync and its downloads.
  if [ -n "$sync_pid" ]; then
    wait "$sync_pid" 2>/dev/null || true
  fi
  if [ -s /var/run/nginx.pid ]; then
    nginx -s quit || true
    for _ in $(seq 20); do
      [ -s /var/run/nginx.pid ] || break
      sleep 0.5
    done
  fi
  findmnt -rn -o TARGET | grep '^/mnt/ofm/' | sort -r | xargs -r -n1 umount || true
  exit 0
}
trap stop TERM INT

while true; do
  # In the background, so a stop signal is handled at once.
  ./linux_host/scripts/linux_host.py sync &
  sync_pid=$!
  wait "$sync_pid" || echo "sync exited with $?"
  sync_pid=
  sleep "$interval" &
  wait $!
done
