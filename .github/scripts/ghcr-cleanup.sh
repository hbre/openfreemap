#!/usr/bin/env bash
# Deletes untagged versions of the tileserver image in GHCR that are older than MAX_AGE_DAYS.
# Manifests that a tagged image still references (its platform manifests and attestations)
# are kept, so no tag is ever left pointing at a deleted manifest.
#
# Env: OWNER, PACKAGE, GH_TOKEN (read and delete packages), DRY_RUN (1 = only list, default 1),
# MAX_AGE_DAYS (default 14).
set -euo pipefail

: "${OWNER:?OWNER is required}" "${PACKAGE:?PACKAGE is required}" "${GH_TOKEN:?GH_TOKEN is required}"
DRY_RUN="${DRY_RUN:-1}"
MAX_AGE_DAYS="${MAX_AGE_DAYS:-14}"
MAX_AGE_SECONDS=$((MAX_AGE_DAYS * 24 * 3600))

repo="$OWNER/$PACKAGE"
base="/users/$OWNER/packages/container/$PACKAGE/versions"
cutoff=$(jq -nr --argjson age "$MAX_AGE_SECONDS" 'now - $age | todate')

versions=$(gh api --paginate "$base" | jq -s 'add // []')

# Digests of all tagged versions, that is the images users pull.
tagged=$(jq -r '.[] | select((.metadata.container.tags // []) | length > 0) | .name' <<<"$versions")
if [ -z "$tagged" ]; then
  echo "No tagged versions found, refusing to delete anything." >&2
  exit 1
fi

# Anonymous-style token for GHCR, authenticated with the same token as the API.
registry_token=$(curl -fsS -u "$OWNER:$GH_TOKEN" "https://ghcr.io/token?scope=repository:$repo:pull" | jq -r .token)

# Everything a tagged image references: its own digest and the digests listed in its index.
keep=$(mktemp)
trap 'rm -f "$keep"' EXIT
while read -r digest; do
  echo "$digest" >>"$keep"
  curl -fsS \
    -H "Authorization: Bearer $registry_token" \
    -H 'Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json' \
    "https://ghcr.io/v2/$repo/manifests/$digest" |
    jq -r '.manifests[]?.digest' >>"$keep"
done <<<"$tagged"

# Untagged, older than the cutoff, and not referenced by any tagged image.
candidates=$(jq -r --arg cutoff "$cutoff" '
  .[]
  | select((.metadata.container.tags // []) | length == 0)
  | select(.created_at < $cutoff)
  | "\(.id) \(.name)"' <<<"$versions")

to_delete=0
kept_by_tags=0
while read -r id name; do
  [ -n "$id" ] || continue
  if grep -qxF "$name" "$keep"; then
    kept_by_tags=$((kept_by_tags + 1))
    continue
  fi
  if [ "$DRY_RUN" = "1" ]; then
    echo "would delete version $id ($name)"
  else
    echo "deleting version $id ($name)"
    gh api --method DELETE "$base/$id" >/dev/null
  fi
  to_delete=$((to_delete + 1))
done <<<"$candidates"

echo "cutoff $cutoff, tagged versions $(wc -l <<<"$tagged" | tr -d ' '), old untagged to delete $to_delete, old untagged kept by a tag $kept_by_tags, dry run: $DRY_RUN"
