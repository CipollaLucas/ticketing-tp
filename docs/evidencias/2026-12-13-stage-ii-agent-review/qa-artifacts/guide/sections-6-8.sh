echo; echo "######## guide section 6"
login() {
  curl -s -X POST $G/auth/login -H 'Content-Type: application/json' \
    -d "{\"username\":\"$1\",\"password\":\"$DEMO_SEED_PASSWORD\"}" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])'
}
rec() {  # uso: rec <token> [argumentos extra de curl]
  local t=$1; shift
  rm -f /tmp/claude-1000/s/257222097916/scratchpad/art/guide/h5-rec.json
  curl -s -D /tmp/claude-1000/s/257222097916/scratchpad/art/guide/h5-rec.h -o /tmp/claude-1000/s/257222097916/scratchpad/art/guide/h5-rec.json "$G/me/recommendations?limit=5" -H "Authorization: Bearer $t" "$@"
  tr -d '\r' < /tmp/claude-1000/s/257222097916/scratchpad/art/guide/h5-rec.h | grep -iE '^(HTTP/|cache-control:|etag:|vary:|x-recommendations-cache:)'
  python3 - <<'PY'
import json
try:
    b = json.load(open('/tmp/claude-1000/s/257222097916/scratchpad/art/guide/h5-rec.json'))
except (OSError, ValueError):  # una respuesta 304 no trae cuerpo
    raise SystemExit
print('strategy=%s degraded=%s semantic=%s' % (b['strategy'], b['degraded'], b['signals']['semantic']))
for i in b['items']:
    print('  -', i['event']['name'], [r['kind'] for r in i['reasons']])
PY
}
T_JAZZ=$(login demo-jazz); T_ESCENA=$(login demo-escena); T_FUTBOL=$(login demo-futbol); T_FRIO=$(login demo-recien-llegado)
CLIENTE=guia-$(date +%s)
curl -s -o /dev/null -w 'registro de cliente nuevo: HTTP %{http_code}\n' -X POST $G/auth/register -H 'Content-Type: application/json' \
  -d "{\"username\":\"$CLIENTE\",\"password\":\"$DEMO_SEED_PASSWORD\",\"display_name\":\"Guia (demo)\"}"
T_NUEVO=$(login $CLIENTE)
for t in "$T_JAZZ" "$T_ESCENA" "$T_FUTBOL" "$T_FRIO" "$T_NUEVO"; do [ -n "$t" ] && echo "sesión ok"; done

echo; echo "######## guide section 7.1"
for p in "demo-jazz:$T_JAZZ" "demo-escena:$T_ESCENA" "demo-futbol:$T_FUTBOL" "demo-recien-llegado:$T_FRIO"; do
  echo "== ${p%%:*}"; rec "${p#*:}"
done

echo; echo "######## guide section 7.2"
rec "$T_NUEVO" > /dev/null
EVENT=$(python3 -c 'import json; print(json.load(open("/tmp/claude-1000/s/257222097916/scratchpad/art/guide/h5-rec.json"))["items"][0]["event"]["id"])')
ZONE=$(curl -s $G/events/$EVENT/inventory | python3 -c 'import json,sys; print(json.load(sys.stdin)["zones"][0]["id"])')
curl -s -o /dev/null -w 'compra: HTTP %{http_code}\n' -X POST $G/orders \
  -H "Authorization: Bearer $T_NUEVO" -H "Idempotency-Key: demo-guia-$(date +%s)" -H 'Content-Type: application/json' \
  -d "{\"event_id\":\"$EVENT\",\"items\":[{\"zone_id\":\"$ZONE\",\"quantity\":1,\"seat_ids\":[]}]}"
rec "$T_NUEVO"
python3 -c 'import json,sys; print("el evento comprado sigue entre los recomendados (0 = no):", sum(i["event"]["id"] == sys.argv[1] for i in json.load(open("/tmp/claude-1000/s/257222097916/scratchpad/art/guide/h5-rec.json"))["items"]))' $EVENT

echo; echo "######## guide section 7.3"
curl -s -D - -o /dev/null -X PUT $G/me/preferences -H "Authorization: Bearer $T_NUEVO" \
  -H 'Content-Type: application/json' -d '{"text":"jazz en vivo con saxo y piano"}' | tr -d '\r' | grep -iE '^(HTTP/|cache-control:)'
rec "$T_NUEVO"
rec "$T_NUEVO"

echo; echo "######## guide section 7.4"
ETAG=$(tr -d '\r' < /tmp/claude-1000/s/257222097916/scratchpad/art/guide/h5-rec.h | sed -n 's/^[Ee][Tt]ag: //p')
rec "$T_NUEVO" -H "If-None-Match: $ETAG"

echo; echo "######## guide section 8.1"
curl -s -D - -o /dev/null "$G/events?limit=5" | tr -d '\r' | grep -iE '^(HTTP/|cache-control:|etag:|x-cache-status:)'
curl -s -D - -o /dev/null "$G/events/$EVENT" | tr -d '\r' | grep -iE '^(HTTP/|cache-control:|etag:|x-cache-status:)'
EVT=$(curl -s -D - -o /dev/null "$G/events/$EVENT" | tr -d '\r' | sed -n 's/^[Ee][Tt]ag: //p')
curl -s -D - -o /dev/null -H "If-None-Match: $EVT" "$G/events/$EVENT" | tr -d '\r' | grep -iE '^(HTTP/|etag:)'

echo; echo "######## guide section 8.2"
Q="$G/events?limit=$((RANDOM % 80 + 11))"
for i in 1 2; do curl -s -D - -o /dev/null "$Q" | tr -d '\r' | grep -i '^x-cache-status:'; done
curl -s -D - -o /dev/null "$Q" -H "Authorization: Bearer $T_NUEVO" | tr -d '\r' | grep -i '^x-cache-status:'

echo; echo "######## guide section 8.3"
sleep 32
dc stop h3-events
curl -s -D - -o /dev/null "$Q" | tr -d '\r' | grep -iE '^(HTTP/|x-cache-status:)'
dc up -d --wait h3-events
curl -s -D - -o /dev/null "$Q" | tr -d '\r' | grep -iE '^(HTTP/|x-cache-status:)'

echo; echo "######## guide section 8.4"
dc stop h5-redis
rec "$T_JAZZ"
rec "$T_JAZZ"
dc up -d --wait h5-redis
rec "$T_JAZZ"

echo; echo "######## guide section 8.5"
for p in internal/recommendation-signals/popularity internal/recommendation-signals/customers/00000000-0000-0000-0000-000000000001/purchases; do
  curl -s -o /dev/null -w "sin credencial       $p -> %{http_code}\n" "$G/$p"
  curl -s -o /dev/null -w "con token inventado  $p -> %{http_code}\n" -H 'Authorization: Bearer inventado' "$G/$p"
done
