#!/usr/bin/env bash
# Container entrypoint for the tile server (linux_host). A container start plays the role of a deploy:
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

# Validates the config, lists the configured areas and the cert types, and copies
# uploaded certificates into place. Every cert type works: none for plain HTTP behind
# a reverse proxy, the others for TLS on port 443 in the container.
prepared=$(.venv/bin/python docker/tileserver/prepare_config.py)
areas=$(sed -n 1p <<< "$prepared")
cert_types=$(sed -n 2p <<< "$prepared")
catch_all=$(sed -n 3p <<< "$prepared")
echo "areas: $areas"
echo "cert types: $cert_types"

if [ "$catch_all" = 1 ]; then
  # Plain HTTP for the only domain: nginx answers any Host on port 80. The shipped
  # default_disable.conf claims port 80 as default_server too, so it goes.
  echo 'port 80 answers any Host header (cert none, one domain)'
  export OFM_HTTP_CATCH_ALL=1
  rm -f /data/nginx/sites/default_disable.conf
else
  # Restore it on every start: a restart after a config change must not leave port 80
  # without the 444 drop for unknown hosts.
  install -m 644 shared_lib/assets/nginx/default_disable.conf /data/nginx/sites/default_disable.conf
fi

case " $cert_types " in
  *" dummy "*)
    # Generated per container, so no image ships a shared private key.
    if [ ! -f /etc/nginx/ssl/self_signed.cert ]; then
      install -d /etc/nginx/ssl
      openssl req -x509 -nodes -days 3650 -newkey rsa:2048 \
        -keyout /etc/nginx/ssl/self_signed.key -out /etc/nginx/ssl/self_signed.cert \
        -subj '/C=US/ST=Dummy/L=Dummy/O=Dummy/CN=example.com' 2>/dev/null
    fi
    ;;
esac

case " $cert_types " in
  *" letsencrypt "*)
    # nginx-acme writes its key files 0666, so the directory modes protect them.
    chown -R nginx:nginx /data/nginx/acme
    find /data/nginx/acme -type d -exec chmod 700 {} +
    find /data/nginx/acme -type f -exec chmod 600 {} +
    if ! mountpoint -q /data/nginx/acme; then
      echo 'warning: /data/nginx/acme is not a volume. Every new container requests new' >&2
      echo "certificates and soon hits Let's Encrypt rate limits. See docs/docker.md." >&2
    fi
    ;;
esac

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
