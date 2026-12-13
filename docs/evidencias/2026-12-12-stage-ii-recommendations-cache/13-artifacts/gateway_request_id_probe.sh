#!/usr/bin/env bash
# FW-A probe: runs the REAL gateway/three-service-preview.conf (nginx:1.27-alpine) in front of nginx stub
# upstreams and checks that a cache HIT answers with the CURRENT request's X-Request-ID (equal to the id the
# Gateway logs), and that the upstream received the Gateway-generated id on the MISS.
# Usage: gateway_request_id_probe.sh <three-service-preview.conf> <gateway-stub-upstreams.conf>
# Own network/containers (fwa-probe-*) on 127.0.0.1:58181; removed by name at exit. Not the Compose stack.
set -euo pipefail
CONF=$(realpath "$1"); STUB=$(realpath "$2"); G=http://127.0.0.1:58181
cleanup() { docker rm -f fwa-probe-gw fwa-probe-stub >/dev/null 2>&1 || true; docker network rm fwa-probe-net >/dev/null 2>&1 || true; }
trap cleanup EXIT
docker network create fwa-probe-net >/dev/null
docker run -d --name fwa-probe-stub --network fwa-probe-net \
  --network-alias h3-identity --network-alias h3-events --network-alias h4-ticketing --network-alias h5-recommendations \
  -v "$STUB:/etc/nginx/conf.d/default.conf:ro" nginx:1.27-alpine >/dev/null
sleep 1
docker run -d --name fwa-probe-gw --network fwa-probe-net -p 127.0.0.1:58181:8080 \
  -v "$CONF:/etc/nginx/conf.d/default.conf:ro" nginx:1.27-alpine >/dev/null
sleep 2
echo "## Anonymous catalog x3: response X-Request-ID must equal the id in the Gateway log, per request"
ids=()
for i in 1 2 3; do
  line=$(curl -s -D - -o /dev/null "$G/api/v1/events" | tr -d '\r' | grep -iE '^(x-cache-status|x-request-id)' | tr '\n' ' ')
  echo "$line"
  ids+=("$(sed -E 's/.*[Xx]-[Rr]equest-[Ii][Dd]: ([0-9a-f]+).*/\1/' <<<"$line")")
done
logged=$(docker logs fwa-probe-gw 2>/dev/null | grep 'path=/api/v1/events ' | sed -E 's/^request_id=([0-9a-f]+) .*/\1/' | tail -3)
echo "-- gateway access log request ids:"; echo "$logged"
[ "$(printf '%s\n' "${ids[@]}")" = "$logged" ] && echo "RESULT: response ids == logged ids (3/3, including the HITs)" || { echo "RESULT: MISMATCH"; exit 1; }
[ "$(printf '%s\n' "${ids[@]}" | sort -u | wc -l)" = 3 ] && echo "RESULT: the three ids are distinct"
echo "-- upstream (stub) saw this id on the MISS (the Gateway-generated one):"
docker logs fwa-probe-stub 2>/dev/null | grep 'port=8002' | head -1
echo "## Authorization => BYPASS, still the current id"
curl -s -D - -o /dev/null -H 'Authorization: Bearer probe-not-a-token' "$G/api/v1/events" | tr -d '\r' | grep -iE '^(x-cache-status|x-request-id)' | tr '\n' ' '; echo
echo "## Non-cached route keeps the upstream-echoed (Gateway-generated) id"
curl -s -D - -o /dev/null "$G/api/v1/me/recommendations" | tr -d '\r' | grep -iE '^(x-cache-status|x-request-id)' | tr '\n' ' '; echo
