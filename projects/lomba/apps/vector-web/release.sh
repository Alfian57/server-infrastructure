#!/usr/bin/env bash
set -euo pipefail
umask 077

app_dir=/opt/docker-stack/applications/vector-web
host_lock=/opt/docker-stack/bin/with-deployment-lock.sh
request=${SSH_ORIGINAL_COMMAND:-}
if [[ "$request" == check ]]; then
  test -r "$app_dir/docker-compose.yml"
  test -x "$host_lock"
  docker compose version
  exit
fi

release_request='^deploy ([0-9a-f]{40}) (sha256:[0-9a-f]{64}) ([A-Za-z0-9-]+(\[bot\])?)$'
if [[ ! "$request" =~ $release_request ]]; then
  echo 'Expected: deploy <commit SHA> <image digest> <GitHub actor>' >&2
  exit 2
fi
release_sha=${BASH_REMATCH[1]}
image="ghcr.io/alfian57/vector-web-production@${BASH_REMATCH[2]}"
registry_user=${BASH_REMATCH[3]}

if ! "$host_lock" --validate; then
  exec "$host_lock" "$0"
fi

cd "$app_dir"
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
export DOCKER_CONFIG="$scratch"
docker login ghcr.io --username "$registry_user" --password-stdin
docker pull "$image"
docker logout ghcr.io >/dev/null

revision=$(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' "$image")
if [[ "$revision" != "$release_sha" ]]; then
  echo "Image revision does not match release $release_sha." >&2
  exit 1
fi
expected_image_id=$(docker image inspect --format '{{.Id}}' "$image")

services=(vector-web vector-web-worker)
for service in "${services[@]}"; do
  previous=$(docker inspect --format '{{.Image}}' "$service" 2>/dev/null || true)
  printf '%s previous image: %s\n' "$service" "${previous:-none}"
done

cat > "$scratch/release.yml" <<EOF
services:
  vector-web:
    image: $image
  vector-web-worker:
    image: $image
EOF
compose=(docker compose -f docker-compose.yml)
if [[ -f docker-compose.preserve.json ]]; then
  compose+=(-f docker-compose.preserve.json)
fi
compose+=(-f "$scratch/release.yml")

echo "Applying the forward migration from $image."
if ! "${compose[@]}" run --rm --no-deps --pull never -T vector-web bun scripts/migrate.ts > "$scratch/migration.log" 2>&1; then
  install -m 0600 "$scratch/migration.log" "$app_dir/.release-migration-error.log"
  echo 'VECTOR migration failed. See the private .release-migration-error.log on the VPS.' >&2
  exit 1
fi
rm -f "$app_dir/.release-migration-error.log"

"${compose[@]}" up -d --no-deps --pull never --wait --wait-timeout 150 "${services[@]}"
for service in "${services[@]}"; do
  actual=$(docker inspect --format '{{.Image}} {{.State.Running}}' "$service")
  if [[ "$actual" != "$expected_image_id true" ]]; then
    echo "$service is not running the published image." >&2
    exit 1
  fi
done
printf 'VECTOR web and worker run %s (%s).\n' "$release_sha" "$image"
