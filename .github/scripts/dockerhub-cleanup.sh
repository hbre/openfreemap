#!/usr/bin/env bash
# Deletes old sha-<commit> tags of the tileserver image on Docker Hub. Other tags (latest,
# version tags, branch tags) are never touched.
#
# Env: DOCKERHUB_IMAGE (namespace/repository), DOCKERHUB_USERNAME, DOCKERHUB_TOKEN (personal access
# token with read and delete rights), DRY_RUN (1 = only list, default 1), MAX_AGE_DAYS (default 14).
set -euo pipefail

: "${DOCKERHUB_IMAGE:?DOCKERHUB_IMAGE is required}" "${DOCKERHUB_USERNAME:?}" "${DOCKERHUB_TOKEN:?}"
DRY_RUN="${DRY_RUN:-1}"
MAX_AGE_DAYS="${MAX_AGE_DAYS:-14}"

api=https://hub.docker.com/v2
namespace="${DOCKERHUB_IMAGE%%/*}"
repository="${DOCKERHUB_IMAGE#*/}"
cutoff=$(jq -nr --argjson age "$((MAX_AGE_DAYS * 86400))" 'now - $age | todate')

# Short-lived bearer token from the personal access token. The token is passed via env, not argv.
jwt=$(DHU="$DOCKERHUB_USERNAME" DHT="$DOCKERHUB_TOKEN" jq -n '{identifier: env.DHU, secret: env.DHT}' |
  curl -fsS -H 'Content-Type: application/json' -d @- "$api/auth/token" | jq -r .access_token)

# All tags of the repository, following the pagination.
tags=$(mktemp)
trap 'rm -f "$tags"' EXIT
url="$api/namespaces/$namespace/repositories/$repository/tags?page_size=100"
while [ -n "$url" ] && [ "$url" != null ]; do
  page=$(curl -fsS -H "Authorization: Bearer $jwt" "$url")
  jq -r '.results[] | "\(.name) \(.last_updated)"' <<<"$page" >>"$tags"
  url=$(jq -r '.next // empty' <<<"$page")
done

if [ ! -s "$tags" ]; then
  echo "No tags found, refusing to delete anything." >&2
  exit 1
fi

to_delete=0
while read -r name updated; do
  # Only sha-<commit> tags, and only once they are older than the cutoff.
  [[ "$name" =~ ^sha-[0-9a-f]{7,40}$ ]] || continue
  [[ "$updated" < "$cutoff" ]] || continue
  if [ "$DRY_RUN" = "1" ]; then
    echo "would delete tag $name (last updated $updated)"
  else
    echo "deleting tag $name (last updated $updated)"
    curl -fsS -X DELETE -H "Authorization: Bearer $jwt" \
      "$api/repositories/$namespace/$repository/tags/$name/" >/dev/null
  fi
  to_delete=$((to_delete + 1))
done <"$tags"

echo "cutoff $cutoff, tags $(wc -l <"$tags" | tr -d ' '), sha tags to delete $to_delete, dry run: $DRY_RUN"
