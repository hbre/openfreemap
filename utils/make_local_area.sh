#!/usr/bin/env bash
# Build a small local test dataset for the tileserver container: extract a bounding box
# from the published planet PMTiles (only that part is downloaded), then build
# versions/monaco/local_<date>_<name>/tiles.btrfs in the tileserver's data volume. It is served
# as area monaco, so it cannot be mistaken for the world data.
#
# Run on the Docker host, from a checkout with config/linux_host/docker.jsonc:
#   ./utils/make_local_area.sh [name] [west,south,east,north]
#
# In docker.jsonc: "areas": ["monaco"], "local_areas": ["monaco"]. Then:
#   cd docker/tileserver && docker compose up -d --build
#
# The work image is 1 GB, so this is for small regions only.
set -euo pipefail

name=${1:-frankfurt}
# Default: Gross-Gerau to Gelnhausen.
bbox=${2:-8.40,49.85,9.25,50.25}
# Same release as tilegen/deploy_tilegen/install_pmtiles.py.
pmtiles_image=docker.io/protomaps/go-pmtiles:v1.31.2

repo=$(cd "$(dirname "$0")/.." && pwd)
config=$repo/config/linux_host/docker.jsonc

# It becomes part of the version name, which ends up in URLs and the nginx config.
if [[ ! $name =~ ^[A-Za-z0-9_-]+$ ]]; then
  echo "invalid name: $name" >&2
  exit 1
fi
# Without the file, compose would create a directory in its place.
if [ ! -f "$config" ]; then
  echo "linux_host config not found: $config, see docs/docker.md" >&2
  exit 1
fi

version=$(curl -fsS https://assets.openfreemap.com/deployed_versions/planet.txt)
url=https://btrfs.openfreemap.com/areas/planet/$version/tiles.pmtiles

input=$(mktemp -d)
trap 'rm -rf "$input"' EXIT

echo "extracting $bbox from planet $version"
docker run --rm -v "$input:/out" "$pmtiles_image" extract "$url" /out/area.pmtiles --bbox="$bbox"

# Privileged and with the data volume, as the tileserver itself. --build: the published
# image follows main and may lack this checkout's code.
docker compose -f "$repo/docker/tileserver/compose.yaml" run --rm --build \
  -v "$input:/input:ro" --entrypoint ./utils/make_local_area.py \
  tileserver /input/area.pmtiles monaco "$name"
