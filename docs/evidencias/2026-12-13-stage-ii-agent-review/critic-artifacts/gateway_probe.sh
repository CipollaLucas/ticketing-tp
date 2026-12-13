#!/usr/bin/env bash
# Critic probe (Stage II review, 2026-12-13): runs the REAL gateway/three-service-preview.conf
# (nginx:1.27-alpine) in front of nginx stub upstreams that echo the X-Request-ID they receive.
# Usage: gateway_probe.sh <path-to-three-service-preview.conf> <path-to-gateway-stub-upstreams.conf>
# Uses its own network and containers (critic-probe-*) on 127.0.0.1:58180; removes them at exit.
set -euo pipefail
CONF=$(realpath "$1"); STUB=$(realpath "$2"); G=http://127.0.0.1:58180
cleanup() { docker rm -f critic-probe-gw critic-probe-stub >/dev/null 2>&1 || true; docker network rm critic-probe-net >/dev/null 2>&1 || true; }
trap cleanup EXIT
docker network create critic-probe-net >/dev/null
docker run -d --name critic-probe-stub --network critic-probe-net \
  --network-alias h3-identity --network-alias h3-events --network-alias h4-ticketing --network-alias h5-recommendations \
  -v "$STUB:/etc/nginx/conf.d/default.conf:ro" nginx:1.27-alpine >/dev/null
sleep 1
docker run -d --name critic-probe-gw --network critic-probe-net -p 127.0.0.1:58180:8080 \
  -v "$CONF:/etc/nginx/conf.d/default.conf:ro" nginx:1.27-alpine >/dev/null
sleep 2
echo "## Anonymous catalog x3: response X-Request-ID vs Gateway log request_id"
for i in 1 2 3; do curl -s -D - -o /dev/null "$G/api/v1/events" | grep -iE '^(x-cache-status|x-request-id)' | tr -d '\r' | tr '\n' ' '; echo; done
docker logs critic-probe-gw 2>/dev/null | grep 'path=/api/v1/events ' | tail -3
echo "## Authorization => BYPASS"
curl -s -D - -o /dev/null -H 'Authorization: Bearer probe-not-a-token' "$G/api/v1/events" | grep -i '^x-cache-status' | tr -d '\r'
echo "## /api/v1/me/* never from cache"
for i in 1 2; do curl -s -D - -o /dev/null "$G/api/v1/me/recommendations" | grep -iE '^(HTTP|x-cache-status)' | tr -d '\r' | tr '\n' ' '; echo; done
echo "## Internal signal routes"
for p in /api/v1/internal/recommendation-signals/popularity /api/v1/%69nternal/recommendation-signals/popularity \
         /api/v1/events/../internal/recommendation-signals/popularity /api/v1/events/x/..%2f..%2finternal/recommendation-signals/popularity; do
  printf '%-80s %s\n' "$p" "$(curl -s --path-as-is -o /dev/null -w '%{http_code}' "$G$p")"
done
echo "stub log lines with 'internal': $(docker logs critic-probe-stub 2>/dev/null | grep -ci internal || true)"
