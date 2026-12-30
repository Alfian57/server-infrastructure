#!/usr/bin/env bash
# Restricted SSH release entrypoint for Kisalora main-branch CI/CD deploys on Portfolio VPS.
set -Eeuo pipefail
umask 077

host_lock=/opt/docker-stack/bin/with-deployment-lock.sh
if [[ ! -x "$host_lock" ]]; then
  echo 'Shared deployment lock is missing; provision helpers with Ansible first.' >&2
  exit 1
fi
if ! "$host_lock" --validate; then
  exec "$host_lock" bash "$0" "$@"
fi

RAW_ARGS="${SSH_ORIGINAL_COMMAND:-$*}"
read -r RELEASE_SHA EXTRA_FLAG _ <<< "$RAW_ARGS"

if [[ ! "${RELEASE_SHA:-}" =~ ^[0-9a-f]{40}$ ]]; then
  echo "Invalid release SHA: expected 40-character lowercase hex commit SHA." >&2
  exit 1
fi

RUN_SEED="false"
if [[ "${EXTRA_FLAG:-}" == "--seed" ]]; then
  RUN_SEED="true"
elif [[ -n "${EXTRA_FLAG:-}" ]]; then
  echo "Unsupported argument: ${EXTRA_FLAG}" >&2
  exit 1
fi

APP_DIR="/opt/docker-stack/applications/kisalora"
PASSWORD_FILE="/opt/docker-stack/docker-password.txt"
DOCKER_CONFIG="$(mktemp -d)"
export DOCKER_CONFIG
ENV_SWITCHED="false"
SERVICES_SWITCHED="false"
cleanup() {
  local rc=$?
  if [[ "$rc" -ne 0 && "$ENV_SWITCHED" == "true" && "$SERVICES_SWITCHED" != "true" && -f "$DOCKER_CONFIG/env.bak" ]]; then
    echo "Release aborted before service switch; restoring previous .env." >&2
    cp -p "$DOCKER_CONFIG/env.bak" "$APP_DIR/.env" || true
  fi
  docker logout ghcr.io >/dev/null 2>&1 || true
  rm -rf "$DOCKER_CONFIG"
  exit "$rc"
}
trap cleanup EXIT

if [[ -r "$PASSWORD_FILE" ]]; then
  docker login ghcr.io --username alfian57 --password-stdin < "$PASSWORD_FILE" >/dev/null
else
  sudo -n cat "$PASSWORD_FILE" | docker login ghcr.io --username alfian57 --password-stdin >/dev/null
fi

cd "$APP_DIR"

# Pre-migration local safety dump (atomic write; retains latest single dump to save portfolio VPS disk)
DUMP_TMP="$(mktemp /srv/kisalora/backups/pre-release.XXXXXX)"
if docker exec kisalora-postgres sh -ec 'pg_dump -Fc --no-owner --no-privileges -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$DUMP_TMP" && [[ -s "$DUMP_TMP" ]]; then
  chmod 600 "$DUMP_TMP"
  mv -f "$DUMP_TMP" /srv/kisalora/backups/pre-release-latest.dump
else
  rm -f "$DUMP_TMP"
  echo "Pre-migration database dump failed." >&2
  exit 1
fi

cp -p .env "$DOCKER_CONFIG/env.bak"
sed -i \
  -e "s|^KISALORA_WEB_IMAGE=.*|KISALORA_WEB_IMAGE=ghcr.io/alfian57/kisalora/kisalora-web:${RELEASE_SHA}|" \
  -e "s|^KISALORA_WORKER_IMAGE=.*|KISALORA_WORKER_IMAGE=ghcr.io/alfian57/kisalora/kisalora-worker:${RELEASE_SHA}|" \
  -e "s|^KISALORA_DATABASE_IMAGE=.*|KISALORA_DATABASE_IMAGE=ghcr.io/alfian57/kisalora/kisalora-database:${RELEASE_SHA}|" \
  .env
ENV_SWITCHED="true"

docker compose up -d --wait postgres redis
docker compose --profile maintenance pull migrate
docker compose pull web worker
docker compose --profile maintenance run --rm migrate

if [[ "$RUN_SEED" == "true" ]]; then
  if docker compose --profile maintenance config --services | grep -qx 'seed'; then
    docker compose --profile maintenance run --rm seed
  else
    echo "Initial seed already completed on this host; skipping --seed."
  fi
fi

SERVICES_SWITCHED="true"
docker compose up -d --pull never --wait redis web worker nginx tunnel

for _ in $(seq 1 20); do
  if READY_BODY="$(docker exec kisalora-web node -e "fetch('http://127.0.0.1:3000/readyz').then(async r=>{const t=await r.text();process.stdout.write(t);process.exit(r.ok?0:1)}).catch(()=>process.exit(1))")"; then
    # Prune only obsolete unused Kisalora release images so portfolio VPS disk stays healthy
    for img in $(docker images --format '{{.Repository}}:{{.Tag}}' 'ghcr.io/alfian57/kisalora/*' | grep -v ":${RELEASE_SHA}$" || true); do
      docker rmi "$img" >/dev/null 2>&1 || true
    done
    echo "Kisalora release ${RELEASE_SHA} is live and ready (${READY_BODY})."
    exit 0
  fi
  sleep 3
done

echo "Kisalora /readyz failed after deploying ${RELEASE_SHA}." >&2
exit 1
