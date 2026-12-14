#!/usr/bin/env bash
# Isolated synthetic rehearsal. Builds dedicated images; never uses named volumes.
set -euo pipefail
cd "$(dirname "$0")/../.."
root="$PWD"
prefix="tp-rehearsal-$$"
network="$prefix-net"
tmpdir=$(mktemp -d "${TMPDIR:-/tmp}/tp-rehearsal.XXXXXXXX")
token='disposable-internal-token-12345678901234567890'
containers=()
cleanup() {
  result=$?
  trap - EXIT
  set +e
  if [[ ${containers[0]+set} ]]; then docker rm -f "${containers[@]}" >/dev/null 2>&1; fi
  docker network rm "$network" >/dev/null 2>&1 || true
  rm -f "$tmpdir/legacy.dump"
  rmdir "$tmpdir" 2>/dev/null || true
  exit "$result"
}
trap cleanup EXIT

docker build -q -t tp-rehearsal-backend "$root/backend" >/dev/null
docker build -q -t tp-rehearsal-identity "$root/services/identity" >/dev/null
docker build -q -t tp-rehearsal-events "$root/services/events" >/dev/null
docker build -q -t tp-rehearsal-ticketing "$root/services/ticketing" >/dev/null
docker network create "$network" >/dev/null
for name in legacy restore identity events ticketing; do
  dbname="$name"; [[ "$name" == restore ]] && dbname=legacy
  container="$prefix-$name"
  docker run -d --name "$container" --network "$network" --tmpfs /var/lib/postgresql/data \
    -e POSTGRES_USER=rehearsal -e POSTGRES_PASSWORD=disposable-only -e POSTGRES_DB="$dbname" postgres:16-alpine >/dev/null
  containers+=("$container")
done
for name in legacy restore identity events ticketing; do
  for attempt in {1..60}; do
    if docker exec "$prefix-$name" pg_isready -U rehearsal >/dev/null 2>&1; then break; fi
    if [[ "$attempt" == 60 ]]; then echo "FAIL database startup: $name" >&2; exit 1; fi
    sleep 1
  done
done
url() { printf 'postgresql+psycopg://rehearsal:disposable-only@%s-%s/%s' "$prefix" "$1" "$1"; }
for name in legacy identity events ticketing; do
  case "$name" in
    legacy) image=tp-rehearsal-backend; args=(-v "$root/backend:/app:ro" -w /app);;
    identity) image=tp-rehearsal-identity; args=();;
    events) image=tp-rehearsal-events; args=();;
    ticketing) image=tp-rehearsal-ticketing; args=();;
  esac
  docker run --rm --network "$network" ${args[@]+"${args[@]}"} -e DATABASE_URL="$(url "$name")" \
    -e IDENTITY_INTERNAL_TOKEN="$token" "$image" alembic upgrade head
done
runner() {
 docker run --rm --network "$network" -v "$root/scripts/legacy_rehearsal:/work:ro" -w /work \
   -e PREFIX="$prefix" -e PHASE="$1" tp-rehearsal-backend python exercise.py
}
runner seed
docker run -d --name "$prefix-source-api" --network "$network" -e DATABASE_URL="$(url legacy)" -v "$root/backend:/app:ro" -w /app tp-rehearsal-backend uvicorn app.main:app --host 0.0.0.0 --port 8000 >/dev/null
containers+=("$prefix-source-api")
for attempt in {1..30}; do
 if docker run --rm --network "$network" tp-rehearsal-backend python -c "import httpx; assert httpx.get('http://$prefix-source-api:8000/health',timeout=2).status_code==200" >/dev/null 2>&1; then break; fi
 if [[ "$attempt" == 30 ]]; then echo 'FAIL source Legacy startup' >&2; exit 1; fi
 sleep 1
done
# Freeze the only source application writer. There are no host ports or other app writers.
docker stop "$prefix-source-api" >/dev/null
runner source-stopped
docker exec "$prefix-legacy" pg_dump -U rehearsal -Fc legacy > "$tmpdir/legacy.dump"
checksum=$(shasum -a 256 "$tmpdir/legacy.dump" | cut -d' ' -f1)
docker exec -i "$prefix-restore" pg_restore -U rehearsal --exit-on-error -d legacy < "$tmpdir/legacy.dump"
echo "PASS source frozen, snapshot $checksum restored"
runner migrate-first
runner migrate

docker run -d --name "$prefix-identity-api" --network "$network" -e DATABASE_URL="$(url identity)" -e IDENTITY_INTERNAL_TOKEN="$token" tp-rehearsal-identity >/dev/null
containers+=("$prefix-identity-api")
docker run -d --name "$prefix-events-api" --network "$network" -e DATABASE_URL="$(url events)" -e IDENTITY_SERVICE_URL="http://$prefix-identity-api:8001" -e IDENTITY_INTERNAL_TOKEN="$token" tp-rehearsal-events >/dev/null
containers+=("$prefix-events-api")
docker run -d --name "$prefix-ticketing-api" --network "$network" -e DATABASE_URL="$(url ticketing)" -e IDENTITY_SERVICE_URL="http://$prefix-identity-api:8001" -e EVENTS_SERVICE_URL="http://$prefix-events-api:8002" -e IDENTITY_INTERNAL_TOKEN="$token" -e PURCHASES_ENABLED=true tp-rehearsal-ticketing >/dev/null
containers+=("$prefix-ticketing-api")
for attempt in {1..30}; do
 if docker run --rm --network "$network" tp-rehearsal-backend python -c "import httpx; assert all(httpx.get('http://$prefix-'+x,timeout=2).status_code==200 for x in ('identity-api:8001/health','events-api:8002/health','ticketing-api:8003/health'))" >/dev/null 2>&1; then break; fi
 if [[ "$attempt" == 30 ]]; then echo 'FAIL API startup' >&2; exit 1; fi
 sleep 1
done
runner buy
docker stop "$prefix-ticketing-api" >/dev/null
runner target-stopped
echo 'PASS target purchase writer stopped before reconciliation'
runner reject
runner reconcile
docker run -d --name "$prefix-legacy-api" --network "$network" -e DATABASE_URL="postgresql+psycopg://rehearsal:disposable-only@$prefix-restore/legacy" -v "$root/backend:/app:ro" -w /app tp-rehearsal-backend uvicorn app.main:app --host 0.0.0.0 --port 8000 >/dev/null
containers+=("$prefix-legacy-api")
for attempt in {1..30}; do
 if docker run --rm --network "$network" tp-rehearsal-backend python -c "import httpx; assert httpx.get('http://$prefix-legacy-api:8000/health',timeout=2).status_code==200" >/dev/null 2>&1; then break; fi
 if [[ "$attempt" == 30 ]]; then echo 'FAIL restored Legacy startup' >&2; exit 1; fi
 sleep 1
done
runner legacy-replay
echo 'PASS disposable rehearsal completed; not production authorization'
