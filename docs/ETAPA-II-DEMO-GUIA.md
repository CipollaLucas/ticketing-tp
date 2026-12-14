# Guía de demostración — Etapa II (recomendaciones y caché) en Linux o macOS

Esta guía levanta desde cero la composición H5 con el servicio de Recomendaciones (`h5-recommendations`, con su base pgvector) y la caché Redis, carga el conjunto de datos sintéticos de la demo y recorre, en vivo, el guion de la Etapa II: recomendaciones explicables y cada capa de caché (navegador, Gateway y Redis de Recomendaciones). El chat de eventos con un modelo real es opcional (sección 10.1).

H5 es un entorno descartable de prueba: las bases viven en memoria y no hay fallback a Legacy. El responsable decidió **GO para el despliegue del TP con datos sintéticos** el 14/12/2026; ver [decisión y límites](H5-TECHNICAL-ACCEPTANCE-DECISION.md). Los datos de la demo son inventados: ningún usuario, organizador, evento ni precio corresponde a una persona o a un hecho real.

Verificación anterior: los comandos de la versión entonces vigente de las secciones 1, 3 a 9 y 11 se ejecutaron (bloque por bloque, en el orden de la guía) con bash, en un stack nuevo, **sin Ollama** (proveedor de embeddings `disabled`). La sección 2 (agregar los secretos a `~/.h5-demo.env`) no se ejecutó en aquella pasada: se la emuló con variables de entorno generadas solo en memoria del proceso, con los mismos nombres. En aquella pasada no se probaron zsh ni macOS. Una verificación posterior en macOS ejecutó el seed y los smoke de H5 y Etapa II; el bloque actualizado de secretos se comprobó por separado en un archivo temporal. [Evidencia](evidencias/2026-12-14-etapa-ii-entrega.md). La evidencia, con cada comando y su salida real, está en [9.4-guide-run.md](evidencias/2026-12-12-stage-ii-recommendations-cache/9.4-guide-run.md). La sección 10 (modelo semántico con Ollama, opcional) se ejecutó **por separado el 2026-12-13** con el modelo real `embeddinggemma:300m`, montando el volumen `ollama` en solo lectura y usando solo los archivos del repositorio (la imagen de `h5-ollama` es `ollama/ollama:0.32.5` por defecto; la `0.40.5` que se fijaba antes no encontraba el modelo de ese volumen). Se verificó el `reindex` (24 eventos embebidos, y cero en la segunda corrida), el smoke con `H5_EXPECT_SEMANTIC=ok` (50 comprobaciones, `H5_RECOMMENDATIONS_HIT_OBSERVED=true`), el `MISS` y luego `HIT` de la lista, la invalidación al guardar una preferencia y la correlación de un mismo ID en los cinco logs. Los comandos de la sección 10 no se ejecutaron literalmente como están escritos aquí (la corrida usó una consola de larga duración con los mismos archivos y variables); el archivo de GPU solo se probó en el spike, no en la guía completa. Evidencia: [spike-embeddings.md](evidencias/2026-12-12-stage-ii-recommendations-cache/spike-embeddings.md), [7.1-7.2-compose.md](evidencias/2026-12-12-stage-ii-recommendations-cache/7.1-7.2-compose.md) y [7.4-smoke.md](evidencias/2026-12-12-stage-ii-recommendations-cache/7.4-smoke.md). La calidad semántica se midió solo con datos sintéticos (24 eventos, 3 perfiles y pocas preferencias): demuestra que el modelo y el servicio funcionan juntos, no la calidad con datos reales.

Chat de eventos (change `stage-ii-event-chat`): las salidas esperadas de 9.1 y 9.2 se actualizaron con las líneas que imprimieron el smoke y la correlación en las corridas en vivo de las tareas 3.1 y 4.2 de ese change, que reprodujeron localmente el job de CI con `H5_CHAT_RATE_LIMIT=5`; no hubo una corrida nueva de esta guía, y los comandos de 9.1 y 9.2 con el límite por defecto (20) no se ejecutaron después del chat. La sección 10.1 (chat con el modelo real) quedó verificada por la corrida de la tarea 5.2, en GPU, salvo lo que ella misma marca como no ejecutado. Evidencia: [README de evidencias del chat](evidencias/2026-12-13-stage-ii-event-chat/README.md).

La guía de H5 en bash, con su guion de microservicios, es [H5-DEMO-GUIA.md](H5-DEMO-GUIA.md) y levanta el mismo stack. Esta guía no depende de ella y escribe el levantamiento completo.

## Qué se ve con y sin modelo

Sin modelo (el caso de esta guía), la señal semántica queda en `disabled` y toda respuesta es `degraded: true`. Una lista degradada **nunca se guarda en la caché** (decisión D9), así que `X-Recommendations-Cache` muestra `MISS` en cada consulta y **el `HIT` no se puede observar**. El `HIT` aparece solo con un modelo de embeddings sano (sección 10). Todo lo demás (los tres perfiles con listas distintas, la exclusión de lo comprado, el 304, las capas del navegador y del Gateway, `BYPASS`, `STALE`, la correlación) funciona igual sin modelo. El chat de eventos también responde sin modelo: los tres archivos de H5 lo encienden con el proveedor `disabled`, que contesta siempre con una respuesta fija y los tres primeros eventos de la página; la respuesta del modelo se ve solo con el chat de la sección 10.1.

## 1. Requisitos

- Docker con Compose v2 (`docker compose version`), `openssl`, `curl` y `python3`.
- Espacio en disco: consultar el espacio del proyecto con `df -h .` y, en Docker Desktop, revisar también el espacio disponible para su almacenamiento. La construcción requiere aproximadamente 3 GB; no usar `docker system prune`, `docker builder prune` ni borrar volúmenes para preparar la demo.
- El puerto 8091 (Gateway, solo loopback) libre.
- Usar **únicamente** el proyecto Compose `h5-gateway-uat`. No tocar contenedores ni volúmenes de otros proyectos (`defensoria-*`, `ticketing-tp-*`, el volumen `ollama`).

```bash
df -h .
```

## 2. Secretos descartables (una sola vez)

Los servicios se autentican entre sí con valores aleatorios que viven en `~/.h5-demo.env` (modo 600, fuera del repositorio). El siguiente bloque crea el archivo si falta y agrega las cinco variables necesarias, también en una instalación nueva:

| Variable | Para qué | Tamaño |
| --- | --- | --- |
| `H3_INTERNAL_TOKEN` | Autenticación interna de Identity | 32 o más caracteres |
| `H4_SALES_TOKEN` | Autenticación de comandos de venta | 32 o más caracteres |
| `H3_TEST_PASSWORD` | Contraseña de usuarios iniciales de prueba | 12 o más caracteres |
| `H5_SIGNALS_TOKEN` | Secreto compartido entre Ticketing (señales privadas de compras) y Recomendaciones | 32 o más caracteres |
| `DEMO_SEED_PASSWORD` | Contraseña de todos los usuarios de la demo; la usan la carga de datos, el smoke y el script de fallos | 12 o más caracteres |

Agregar **una línea literal por variable**, una sola vez. El comando calcula el valor en ese momento y escribe el valor, no la expresión `$(...)`: si el archivo guardara la expresión, cada `source` generaría un secreto distinto y los servicios en ejecución dejarían de coincidir. Las condiciones `grep -q` evitan duplicar la línea si se repite el comando:

```sh
umask 077
touch ~/.h5-demo.env
chmod 600 ~/.h5-demo.env
grep -q '^export H3_INTERNAL_TOKEN=' ~/.h5-demo.env || echo "export H3_INTERNAL_TOKEN=$(openssl rand -hex 32)" >> ~/.h5-demo.env
grep -q '^export H4_SALES_TOKEN=' ~/.h5-demo.env || echo "export H4_SALES_TOKEN=$(openssl rand -hex 32)" >> ~/.h5-demo.env
grep -q '^export H3_TEST_PASSWORD=' ~/.h5-demo.env || echo "export H3_TEST_PASSWORD=$(openssl rand -hex 16)" >> ~/.h5-demo.env
grep -q '^export H5_SIGNALS_TOKEN=' ~/.h5-demo.env || echo "export H5_SIGNALS_TOKEN=$(openssl rand -hex 32)" >> ~/.h5-demo.env
grep -q '^export DEMO_SEED_PASSWORD=' ~/.h5-demo.env || echo "export DEMO_SEED_PASSWORD=$(openssl rand -hex 16)" >> ~/.h5-demo.env
```

**Nunca** imprimir ese archivo (`cat`, `less`, capturas, chats, issues). Todo comando de Compose sobre H5 necesita `H5_SIGNALS_TOKEN` (también `ps`, `stop` y `down`), por eso cada terminal empieza con `source`.

Si hay que iniciar sesión en React con un usuario de la demo, la contraseña se lee solo en la propia terminal con `echo "$DEMO_SEED_PASSWORD"`.

## 3. En cada terminal nueva

Desde la raíz del repositorio:

```bash
source ~/.h5-demo.env
F=(-f docker-compose.h3-contract.yml -f docker-compose.h4-live.yml -f docker-compose.h5-gateway-preview.yml)
P=h5-gateway-uat
G=http://127.0.0.1:8091/api/v1
dc() { docker compose -p $P "${F[@]}" "$@"; }
```

`dc` es un atajo para `docker compose` del proyecto H5. Comprobar que las cinco variables están cargadas sin imprimir su valor (solo la longitud):

```bash
for v in H3_INTERNAL_TOKEN H4_SALES_TOKEN H5_SIGNALS_TOKEN H3_TEST_PASSWORD DEMO_SEED_PASSWORD; do
  eval "n=\${#$v}"; echo "$v: $n caracteres"
done
```

Esperado: ninguna en `0`; `H5_SIGNALS_TOKEN` y los otros tokens con 64, `DEMO_SEED_PASSWORD` con 32 y `H3_TEST_PASSWORD` con al menos 24 caracteres si se generaron como en esta sección o en la guía H5.

## 4. Levantar H5 desde cero

Es el mismo orden que el job `h5-gateway-stage-i` de CI, con los servicios nuevos. El primer build tarda unos minutos.

```bash
df -h .
dc build h3-identity h3-events h4-ticketing h5-recommendations h5-recommendations-smoke h5-gateway-smoke
dc up -d --wait h3-identity-db h3-events-db h4-ticketing-db h5-recommendations-db h5-redis
for s in h3-identity h3-events h4-ticketing; do
  dc run --rm --no-deps $s alembic upgrade head
done
dc run --rm --no-deps h3-identity python -m identity.h3_contract_seed
dc run --rm --no-deps h3-identity python -m identity.h5_admin_seed
dc up -d --wait h3-identity h3-events h4-ticketing h5-recommendations h5-gateway
curl -s http://127.0.0.1:8091/health
```

Notas:

- Recomendaciones **migra su propia base al arrancar** (`alembic upgrade head` antes de `uvicorn`, es idempotente): no hay un paso de migración aparte para `h5-recommendations`. La base usa la imagen `pgvector/pgvector:pg16` y crea la extensión `vector`.
- El Gateway espera a que Recomendaciones esté sana (`depends_on`), por eso se arranca en el último `up`.

La última línea del bloque anterior responde `{"status":"ok","mode":"three-service-preview"}`. Comprobar los diez contenedores (cuatro servicios, sus cuatro bases, Redis y el Gateway) y la migración propia de Recomendaciones:

```bash
dc ps --format 'table {{.Service}}\t{{.Status}}'
dc exec -T h5-recommendations alembic current
```

Salida observada:

```text
SERVICE                 STATUS
h3-events               Up 8 seconds (healthy)
h3-events-db            Up 17 seconds (healthy)
h3-identity             Up 8 seconds (healthy)
h3-identity-db          Up 17 seconds (healthy)
h4-ticketing            Up 8 seconds (healthy)
h4-ticketing-db         Up 17 seconds (healthy)
h5-gateway              Up Less than a second
h5-recommendations      Up 4 seconds (healthy)
h5-recommendations-db   Up 17 seconds (healthy)
h5-redis                Up 17 seconds (healthy)
0001_recommendations (head)
```

Todos están `healthy`; el Gateway no tiene chequeo de salud propio y figura solo como `Up`.

## 5. Datos de la demo y calentamiento

### 5.1 Carga de datos sintéticos (seed)

El seed usa solo rutas públicas del Gateway: registra 7 usuarios (3 organizadores, 3 perfiles con compras y 1 cliente sin historial), promueve a los organizadores con el administrador `h5admin`, crea y publica 24 eventos con zonas y registra 10 compras. Corre dentro de la imagen de Recomendaciones, contra el Gateway de la red de Compose. Es idempotente: repetirlo no cambia nada.

```bash
DEMO_ADMIN_PASSWORD=$H3_TEST_PASSWORD dc run --rm --no-deps -e DEMO_SEED_PASSWORD -e DEMO_ADMIN_PASSWORD h5-recommendations python -m demo.seed --gateway-url http://h5-gateway:8080 | tail -n 4
```

`| tail -n 4` solo recorta la salida; sin él se ven unas 45 líneas, una por usuario, evento y compra, y ninguna imprime contraseñas ni tokens. Salida observada en un stack nuevo:

```text
purchase placed: demo-futbol x3 futbol-clasico-barrio
purchase placed: demo-futbol x1 futbol-copa-juvenil
purchase placed: demo-futbol x1 futbol-femenino-semifinal
seed done: users created 7, existing 0; organizers promoted 3; events created 24, existing 0, completed 0; purchases placed 10, already recorded 0
```

Repetido, el resumen (medido en la evidencia 7.3 y 7.4, no en este ensayo) es `users created 0, existing 7; organizers promoted 0; events created 0, existing 24, completed 0; purchases placed 0, already recorded 10`.

### 5.2 Calentamiento (reindex)

Embebe todo el catálogo para que la primera consulta de la demo no pague el costo del modelo. **Sin proveedor de embeddings termina con código 1**, que es el comportamiento documentado (no un fallo del stack):

```bash
dc exec -T h5-recommendations python -m recommendations_service.reindex; echo "exit=$?"
```

Salida observada:

```text
reindex: the embedding provider is disabled; nothing to embed

exit=1
```

Con un modelo (sección 10) imprime una línea `reindex: events seen: N, already stored: M, embedded: K, failed: 0`, y una segunda corrida no embebe nada. Observado con el modelo real: `reindex: events seen: 24, already stored: 0, embedded: 24, failed: 0` y luego `reindex: events seen: 24, already stored: 24, embedded: 0, failed: 0`, con código de salida 0.

## 6. Preparar la demo: sesiones y atajos

Los cuatro usuarios de la demo comparten `DEMO_SEED_PASSWORD`:

| Usuario | Historial |
| --- | --- |
| `demo-jazz` | 3 compras de jazz |
| `demo-escena` | 4 compras de teatro y comedia |
| `demo-futbol` | 3 compras de fútbol |
| `demo-recien-llegado` | ninguna (arranque en frío) |

Los usuarios `demo-*` se dejan intactos: el smoke de la sección 9 espera que `demo-recien-llegado` siga sin historial, y los perfiles con compras son los que muestran las listas distintas. Para los pasos que **modifican** datos (comprar, guardar preferencias) se registra un cliente nuevo y descartable por corrida.

Definir dos atajos (iniciar sesión e imprimir una lista de recomendaciones de forma legible), obtener los tokens y registrar al cliente nuevo. Los tokens **no se imprimen**:

```bash
login() {
  curl -s -X POST $G/auth/login -H 'Content-Type: application/json' \
    -d "{\"username\":\"$1\",\"password\":\"$DEMO_SEED_PASSWORD\"}" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])'
}
rec() {  # uso: rec <token> [argumentos extra de curl]
  local t=$1; shift
  rm -f /tmp/h5-rec.json
  curl -s -D /tmp/h5-rec.h -o /tmp/h5-rec.json "$G/me/recommendations?limit=5" -H "Authorization: Bearer $t" "$@"
  tr -d '\r' < /tmp/h5-rec.h | grep -iE '^(HTTP/|cache-control:|etag:|vary:|x-recommendations-cache:)'
  python3 - <<'PY'
import json
try:
    b = json.load(open('/tmp/h5-rec.json'))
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
```

## 7. Guion de la demo: recomendaciones

### 7.1 Tres perfiles y un arranque en frío: cuatro listas distintas

```bash
for p in "demo-jazz:$T_JAZZ" "demo-escena:$T_ESCENA" "demo-futbol:$T_FUTBOL" "demo-recien-llegado:$T_FRIO"; do
  echo "== ${p%%:*}"; rec "${p#*:}"
done
```

Salida observada en el ensayo (sin modelo; los `ETag` y los puntajes cambian entre corridas, las listas y los motivos son los de este conjunto de datos):

```text
== demo-jazz
HTTP/1.1 200 OK
cache-control: private, no-cache
vary: Authorization
etag: "1eed6e20eaf8ef0660f8608f79b85a63"
x-recommendations-cache: MISS
strategy=hybrid degraded=True semantic=disabled
  - Guitarras y jazz manouche ['same_venue', 'same_organizer', 'similar_to_purchase']
  - Fútbol: el clásico del barrio ['popular']
  - Blues y jazz en el club ['same_venue', 'same_organizer', 'similar_to_purchase']
  - Teatro: El último tren, un drama ['popular']
  - Festival de jazz latino ['same_organizer', 'similar_to_purchase']
== demo-escena
HTTP/1.1 200 OK
cache-control: private, no-cache
vary: Authorization
etag: "9ae5c18c1d915bce2d375b5cac2c52f5"
x-recommendations-cache: MISS
strategy=hybrid degraded=True semantic=disabled
  - Fútbol: el clásico del barrio ['similar_to_purchase', 'popular']
  - Festival de humor y stand-up ['same_venue', 'same_organizer', 'similar_to_purchase']
  - Teatro experimental: Espejos ['same_venue', 'same_organizer', 'similar_to_purchase']
  - Noche de jazz con cuarteto ['similar_to_purchase', 'popular']
  - Teatro clásico: La casa del lago ['same_venue', 'same_organizer', 'similar_to_purchase']
== demo-futbol
HTTP/1.1 200 OK
cache-control: private, no-cache
vary: Authorization
etag: "a7168c9b699f0ccfc78af3200574ead3"
x-recommendations-cache: MISS
strategy=hybrid degraded=True semantic=disabled
  - Fútbol: amistoso internacional ['same_venue', 'same_organizer', 'similar_to_purchase']
  - Teatro: El último tren, un drama ['similar_to_purchase', 'popular']
  - Noche de jazz con cuarteto ['popular']
  - Fútbol del ascenso: fecha de local ['same_venue', 'same_organizer', 'similar_to_purchase']
  - Teatro musical: Voces de barrio ['similar_to_purchase', 'popular']
== demo-recien-llegado
HTTP/1.1 200 OK
cache-control: private, no-cache
vary: Authorization
etag: "6ed81069de2dd9134a03967cd5cd0600"
x-recommendations-cache: MISS
strategy=popularity degraded=True semantic=disabled
  - Fútbol: el clásico del barrio ['popular']
  - Noche de jazz con cuarteto ['popular']
  - Teatro: El último tren, un drama ['popular']
  - Trío de bossa nova y jazz ['popular']
  - Noche de stand-up: risas sin filtro ['popular']
```

- Los tres perfiles reciben **listas distintas** (`strategy=hybrid`), con los motivos que los explican: `same_venue`, `same_organizer` y `similar_to_purchase` vienen de sus compras reales; `popular` es un evento muy vendido de otros perfiles; `matches_preferences` aparece cuando hay una preferencia guardada.
- `demo-recien-llegado` no tiene compras: `strategy=popularity`, los más vendidos primero, todos con motivo `popular`.
- `degraded=True` y `semantic=disabled` en todas: no hay modelo (ver arriba). Por eso `X-Recommendations-Cache` es `MISS`.
- `Cache-Control: private, no-cache` y `Vary: Authorization`: la respuesta es privada del cliente y el navegador debe revalidarla siempre.

### 7.2 Una compra se excluye de la lista siguiente

Con el cliente nuevo (arranque en frío, como `demo-recien-llegado`): se toma el primer evento recomendado, se compra una entrada y se vuelve a pedir la lista. El evento comprado ya no figura entre los recomendados; aparece, eso sí, como **motivo** (`similar_to_purchase`) de otros.

```bash
rec "$T_NUEVO" > /dev/null
EVENT=$(python3 -c 'import json; print(json.load(open("/tmp/h5-rec.json"))["items"][0]["event"]["id"])')
ZONE=$(curl -s $G/events/$EVENT/inventory | python3 -c 'import json,sys; print(json.load(sys.stdin)["zones"][0]["id"])')
curl -s -o /dev/null -w 'compra: HTTP %{http_code}\n' -X POST $G/orders \
  -H "Authorization: Bearer $T_NUEVO" -H "Idempotency-Key: demo-guia-$(date +%s)" -H 'Content-Type: application/json' \
  -d "{\"event_id\":\"$EVENT\",\"items\":[{\"zone_id\":\"$ZONE\",\"quantity\":1,\"seat_ids\":[]}]}"
rec "$T_NUEVO"
python3 -c 'import json,sys; print("el evento comprado sigue entre los recomendados (0 = no):", sum(i["event"]["id"] == sys.argv[1] for i in json.load(open("/tmp/h5-rec.json"))["items"]))' $EVENT
```

Salida observada:

```text
compra: HTTP 201
HTTP/1.1 200 OK
cache-control: private, no-cache
vary: Authorization
etag: "1094030f82b8d447dd4555de2f549548"
x-recommendations-cache: MISS
strategy=hybrid degraded=True semantic=disabled
  - Copa juvenil de fútbol ['same_venue', 'same_organizer', 'similar_to_purchase', 'popular']
  - Teatro: El último tren, un drama ['similar_to_purchase', 'popular']
  - Noche de jazz con cuarteto ['popular']
  - Fútbol femenino: semifinal del torneo ['same_organizer', 'similar_to_purchase', 'popular']
  - Fútbol: amistoso internacional ['same_venue', 'same_organizer', 'similar_to_purchase']
el evento comprado sigue entre los recomendados (0 = no): 0
```

La compra responde 201. La lista nueva es `MISS` (la compra invalidó la lista cacheada de ese cliente) y el evento comprado ya no está entre los recomendados; la estrategia pasó de `popularity` a `hybrid` porque ahora el cliente tiene historial.

### 7.3 Guardar una preferencia: MISS y luego MISS (HIT solo con modelo)

El texto libre de preferencias (hasta 500 caracteres) se guarda en Recomendaciones, con `Cache-Control: no-store`, y borra la lista cacheada de ese cliente.

```bash
curl -s -D - -o /dev/null -X PUT $G/me/preferences -H "Authorization: Bearer $T_NUEVO" \
  -H 'Content-Type: application/json' -d '{"text":"jazz en vivo con saxo y piano"}' | tr -d '\r' | grep -iE '^(HTTP/|cache-control:)'
rec "$T_NUEVO"
rec "$T_NUEVO"
```

Salida observada:

```text
HTTP/1.1 200 OK
cache-control: no-store
HTTP/1.1 200 OK
cache-control: private, no-cache
vary: Authorization
etag: "08e7a1065b591f63ed70fd7c855e63ab"
x-recommendations-cache: MISS
strategy=hybrid degraded=True semantic=disabled
  - Copa juvenil de fútbol ['same_venue', 'same_organizer', 'similar_to_purchase', 'popular']
  - Noche de jazz con cuarteto ['matches_preferences', 'popular']
  - Teatro: El último tren, un drama ['similar_to_purchase', 'popular']
  - Fútbol femenino: semifinal del torneo ['same_organizer', 'similar_to_purchase', 'popular']
  - Fútbol: amistoso internacional ['same_venue', 'same_organizer', 'similar_to_purchase']
HTTP/1.1 200 OK
cache-control: private, no-cache
vary: Authorization
etag: "08e7a1065b591f63ed70fd7c855e63ab"
x-recommendations-cache: MISS
strategy=hybrid degraded=True semantic=disabled
  - Copa juvenil de fútbol ['same_venue', 'same_organizer', 'similar_to_purchase', 'popular']
  - Noche de jazz con cuarteto ['matches_preferences', 'popular']
  - Teatro: El último tren, un drama ['similar_to_purchase', 'popular']
  - Fútbol femenino: semifinal del torneo ['same_organizer', 'similar_to_purchase', 'popular']
  - Fútbol: amistoso internacional ['same_venue', 'same_organizer', 'similar_to_purchase']
```

- El guardado responde 200 con `Cache-Control: no-store`.
- La primera lista después de guardar es `MISS` y aparece un motivo nuevo, `matches_preferences` (el evento de jazz sube por la preferencia).
- La segunda es **`MISS` otra vez, con el mismo `ETag`**: sin modelo la lista es degradada y no se guarda. **Con un modelo sano (sección 10) esta segunda consulta es `HIT`**: se observó el 2026-12-13 (`MISS` tras guardar, `HIT` en la siguiente) y está en [7.4-smoke.md](evidencias/2026-12-12-stage-ii-recommendations-cache/7.4-smoke.md).

### 7.4 304 con If-None-Match

El `ETag` no incluye la hora de generación, así que dos listas iguales tienen el mismo `ETag` y la segunda se confirma con 304 y sin cuerpo:

```bash
ETAG=$(tr -d '\r' < /tmp/h5-rec.h | sed -n 's/^[Ee][Tt]ag: //p')
rec "$T_NUEVO" -H "If-None-Match: $ETAG"
```

Salida observada: `304 Not Modified`, sin cuerpo, con las mismas cabeceras y el mismo `ETag` (por eso no se imprime ninguna lista).

```text
HTTP/1.1 304 Not Modified
cache-control: private, no-cache
vary: Authorization
etag: "08e7a1065b591f63ed70fd7c855e63ab"
x-recommendations-cache: MISS
```

## 8. Guion de la demo: cada capa de caché

| Capa | Dónde | Qué se muestra |
| --- | --- | --- |
| Navegador | Cabeceras de Events (`Cache-Control`, `ETag`) | lo que el navegador puede guardar y revalidar |
| Gateway | NGINX, solo catálogo y detalle públicos de Events | `X-Cache-Status`: `MISS`, `HIT`, `BYPASS`, `STALE` |
| Redis | Recomendaciones (lista por cliente y copia del catálogo) | `X-Recommendations-Cache`: `MISS`, `HIT`, `BYPASS` |

Nada de `/api/v1/me/*` pasa por la caché del Gateway y las respuestas autenticadas nunca se comparten.

### 8.1 Navegador: Cache-Control y ETag de Events

```bash
curl -s -D - -o /dev/null "$G/events?limit=5" | tr -d '\r' | grep -iE '^(HTTP/|cache-control:|etag:|x-cache-status:)'
curl -s -D - -o /dev/null "$G/events/$EVENT" | tr -d '\r' | grep -iE '^(HTTP/|cache-control:|etag:|x-cache-status:)'
EVT=$(curl -s -D - -o /dev/null "$G/events/$EVENT" | tr -d '\r' | sed -n 's/^[Ee][Tt]ag: //p')
curl -s -D - -o /dev/null -H "If-None-Match: $EVT" "$G/events/$EVENT" | tr -d '\r' | grep -iE '^(HTTP/|etag:)'
```

Salida observada (el `ETag` y el `id` cambian en cada corrida):

```text
HTTP/1.1 200 OK
cache-control: public, max-age=10, s-maxage=30
etag: "f53a862e6d76a5a25100fb20fa58388c"
X-Cache-Status: MISS
HTTP/1.1 200 OK
cache-control: public, max-age=15, s-maxage=30
etag: "7e7308f890b5e2bffc1ea4c1ab4ae237"
X-Cache-Status: MISS
HTTP/1.1 304 Not Modified
etag: "7e7308f890b5e2bffc1ea4c1ab4ae237"
```

- Catálogo: `Cache-Control: public, max-age=10, s-maxage=30` (el navegador puede reutilizarlo 10 s; el Gateway, 30 s).
- Detalle: `public, max-age=15, s-maxage=30`.
- Con `If-None-Match` igual al `ETag` el detalle responde `304 Not Modified`.
- La primera lectura de cada ruta es `MISS` en el Gateway (entrada nueva); el 304 viene de revalidar.

### 8.2 Gateway: MISS, HIT y BYPASS

La clave de la caché incluye la consulta; se usa un `limit` al azar para empezar con una entrada nueva.

```bash
Q="$G/events?limit=$((RANDOM % 80 + 11))"
for i in 1 2; do curl -s -D - -o /dev/null "$Q" | tr -d '\r' | grep -i '^x-cache-status:'; done
curl -s -D - -o /dev/null "$Q" -H "Authorization: Bearer $T_NUEVO" | tr -d '\r' | grep -i '^x-cache-status:'
```

Salida observada:

```text
X-Cache-Status: MISS
X-Cache-Status: HIT
X-Cache-Status: BYPASS
```

`MISS` la primera vez, `HIT` la segunda, y `BYPASS` cuando la petición lleva `Authorization`: el Gateway nunca guarda ni sirve desde la caché una lectura autenticada.

### 8.3 Gateway: STALE con Events caído

La copia del catálogo vive 30 s en el Gateway (`s-maxage=30`) y se conserva vencida: si Events cae, el Gateway la sirve marcada `STALE` en lugar de fallar. Se espera a que venza y se apaga solo Events:

```bash
sleep 32
dc stop h3-events
curl -s -D - -o /dev/null "$Q" | tr -d '\r' | grep -iE '^(HTTP/|x-cache-status:)'
dc up -d --wait h3-events
curl -s -D - -o /dev/null "$Q" | tr -d '\r' | grep -iE '^(HTTP/|x-cache-status:)'
```

Salida observada (se omiten las líneas de progreso de Compose):

```text
HTTP/1.1 200 OK
X-Cache-Status: STALE
HTTP/1.1 200 OK
X-Cache-Status: REVALIDATED
```

Con Events detenido y la copia vencida, el Gateway responde 200 con `X-Cache-Status: STALE`; ya con Events de vuelta, la copia se revalida (`REVALIDATED`) y deja de ser `STALE`.

### 8.4 Redis caído: BYPASS (sigue respondiendo)

Si Redis no está, Recomendaciones omite la caché y responde igual:

```bash
dc stop h5-redis
rec "$T_JAZZ"
rec "$T_JAZZ"
dc up -d --wait h5-redis
rec "$T_JAZZ"
```

Salida observada (se omiten las líneas de progreso de Compose y los eventos de cada lista, que no cambian):

```text
HTTP/1.1 200 OK
cache-control: private, no-cache
vary: Authorization
etag: "34714b6247dc11b16fbb548bba05581b"
x-recommendations-cache: BYPASS
HTTP/1.1 200 OK
cache-control: private, no-cache
vary: Authorization
etag: "34714b6247dc11b16fbb548bba05581b"
x-recommendations-cache: BYPASS
HTTP/1.1 200 OK
cache-control: private, no-cache
vary: Authorization
etag: "34714b6247dc11b16fbb548bba05581b"
x-recommendations-cache: MISS
```

Con Redis detenido la respuesta sigue siendo 200 con `X-Recommendations-Cache: BYPASS` (sin caché, pero con lista). Al volver Redis, la caché se usa de nuevo (`MISS`; con un modelo sano la siguiente debería ser `HIT`, no verificado).

### 8.5 Las señales internas no son públicas

Las rutas privadas de señales de compras (Ticketing hacia Recomendaciones) no existen para el mundo exterior: el Gateway responde 404, con o sin credencial:

```bash
for p in internal/recommendation-signals/popularity internal/recommendation-signals/customers/00000000-0000-0000-0000-000000000001/purchases; do
  curl -s -o /dev/null -w "sin credencial       $p -> %{http_code}\n" "$G/$p"
  curl -s -o /dev/null -w "con token inventado  $p -> %{http_code}\n" -H 'Authorization: Bearer inventado' "$G/$p"
done
```

Salida observada:

```text
sin credencial       internal/recommendation-signals/popularity -> 404
con token inventado  internal/recommendation-signals/popularity -> 404
sin credencial       internal/recommendation-signals/customers/00000000-0000-0000-0000-000000000001/purchases -> 404
con token inventado  internal/recommendation-signals/customers/00000000-0000-0000-0000-000000000001/purchases -> 404
```

## 9. Pruebas automáticas y correlación entre servicios

### 9.1 Smoke de Etapa II y de Etapa I

El smoke de Recomendaciones corre dentro de un contenedor contra el Gateway y comprueba 64 casos (siembra primero, es idempotente): 48 de recomendaciones y caché y 16 del chat de eventos (13 con respuesta JSON y 3 del stream). `H5_TRACE_COLD_WAIT_SECONDS=61` hace que espere a que venza la copia del catálogo en Redis (60 s) antes de la consulta que se traza, para que esa consulta llegue a Events y el ID aparezca en los cinco logs:

```bash
dc run --rm --no-deps h5-gateway-smoke | tee /tmp/h5-smoke.log | tail -n 3
H5_TRACE_COLD_WAIT_SECONDS=61 dc run --rm --no-deps h5-recommendations-smoke | tee /tmp/h5-recs-smoke.log | tail -n 3
```

Salida esperada (el primer par de comandos es la Etapa I; el segundo, la Etapa II). Las tres líneas de la Etapa I se observaron en la corrida de esta guía. De la Etapa II, la última línea es la que imprimieron las corridas de las tareas 3.1 y 4.2 del change del chat, con `H5_CHAT_RATE_LIMIT=5`; las otras dos siguen el formato del smoke (`N` se explica debajo):

```text
PASS: create draft, zone, publish, catalog, inventory, buy and ticket list
PASS: repeat purchase replays one order, changed payload conflicts
PASS: confirmed order blocks unpublish; logout invalidates customer token
H5_RECOMMENDATIONS_HIT_OBSERVED=false
PASS: no /api/v1/me/* response was served from the Gateway cache (N seen)
PASS: all 64 Stage II recommendation, cache and chat checks
```

`H5_RECOMMENDATIONS_HIT_OBSERVED=false` es lo esperado sin modelo (ver arriba): el smoke verifica en ese caso que la lista repetida sea `MISS`, no `HIT`. `N` cuenta las respuestas `/api/v1/me/*` que vio el smoke, las del chat incluidas, así que depende del límite de mensajes del chat: fue 23 antes del chat y 37 en la corrida de la tarea 2.8 con `H5_CHAT_RATE_LIMIT=5`; las corridas con 64 comprobaciones no lo anotaron. Lo que importa es que la línea diga `PASS`. Para ver los 64 `PASS` completos, quitar el `| tail -n 3`.

El chat del smoke usa `H5_EXPECT_CHAT=disabled`, el valor por defecto que pone el archivo de vista previa: el primer mensaje espera la respuesta fija del proveedor `disabled`. `H5_CHAT_RATE_LIMIT` y `H5_CHAT_RATE_WINDOW_SECONDS` tienen que valer lo mismo en el smoke y en el servicio; el archivo de vista previa le pasa la misma variable a los dos (20 mensajes cada 600 s si no se exporta nada). El cliente que prueba el límite manda esos 20 mensajes y uno más, que recibe 429; el servicio contesta todos con el texto fijo "No tengo más eventos próximos para mostrarte." sin llamar al modelo. Sin el `| tail -n 3` aparecen además estas líneas `NOTE` (el texto es el del código del smoke; los valores, los que registraron las corridas de las tareas 2.8 y 3.1):

```text
NOTE: chat: the first reply is a fallback (disabled) with 3 events
NOTE: chat: 5 of 5 limited messages got the fixed answer without events (the model is not called for them)
NOTE: chat stream: 0 token, 1 replace and 1 done frames; done degraded True, reason disabled, 3 events; X-Accel-Buffering not seen (NGINX consumes it)
```

Con el límite por defecto, la segunda dice `of 20` en lugar de `of 5`. Dos `NOTE` más aparecen solo en casos raros: si la ventana del límite cambió durante la prueba (el smoke la repite una vez con otro cliente) o si el catálogo tiene más eventos próximos de los que entran en `shown_event_ids` (50).

### 9.2 Un mismo ID en los cinco logs

El Gateway asigna `X-Request-ID` y cada servicio lo registra con su duración. `verify_h5_correlation.py` exige el ID de la consulta de recomendaciones en el Gateway, Recomendaciones, Identity, Events y Ticketing. Para el chat exige el ID del primer mensaje en el Gateway, Recomendaciones, Identity y Ticketing (Events lo ve solo si la copia del catálogo estaba fría, por eso no se exige) y comprueba que ningún log de los cinco servicios guarde el mensaje (cada mensaje del smoke lleva una palabra al azar) ni la respuesta fija del proveedor `disabled`:

```bash
python3 scripts/verify_h5_correlation.py $P /tmp/h5-smoke.log /tmp/h5-recs-smoke.log
```

Salida esperada. Las 15 primeras líneas se observaron en la corrida de esta guía; las del chat salieron completas en la corrida de la tarea 4.2 del change del chat (diez líneas `no … log line holds` y la línea final), en el orden en que las imprime el script:

```text
PASS: h5-gateway emits correlated publish request and duration
PASS: h3-identity emits correlated publish request and duration
PASS: h3-events emits correlated publish request and duration
PASS: h4-ticketing emits correlated publish request and duration
PASS: h5-gateway emits correlated purchase request and duration
PASS: h3-identity emits correlated purchase request and duration
PASS: h3-events emits correlated purchase request and duration
PASS: h4-ticketing emits correlated purchase request and duration
PASS: H5 publication and purchase correlated across four process logs
PASS: h5-gateway emits correlated recommendations request and duration
PASS: h5-recommendations emits correlated recommendations request and duration
PASS: h3-identity emits correlated recommendations request and duration
PASS: h3-events emits correlated recommendations request and duration
PASS: h4-ticketing emits correlated recommendations request and duration
PASS: H5 recommendation request correlated across five process logs
PASS: h5-gateway emits correlated chat request and duration
PASS: h5-recommendations emits correlated chat request and duration
PASS: h3-identity emits correlated chat request and duration
PASS: h4-ticketing emits correlated chat request and duration
PASS: no h5-gateway log line holds the chat message
PASS: no h5-recommendations log line holds the chat message
PASS: no h3-identity log line holds the chat message
PASS: no h3-events log line holds the chat message
PASS: no h4-ticketing log line holds the chat message
PASS: no h5-gateway log line holds the chat answer
PASS: no h5-recommendations log line holds the chat answer
PASS: no h3-identity log line holds the chat answer
PASS: no h3-events log line holds the chat answer
PASS: no h4-ticketing log line holds the chat answer
PASS: H5 chat request correlated across four process logs; no log holds the message or the answer
```

Si falta la línea de Events, la copia del catálogo estaba tibia: repetir el smoke con `H5_TRACE_COLD_WAIT_SECONDS=61` (o en un stack nuevo). La comprobación de la respuesta busca el texto fijo del proveedor `disabled`: está pensada para el stack sin modelo de esta sección.

### 9.3 Fallos inyectados (Redis y Events) con restauración

`verify_stage_ii_faults.py` repite desde el host los escenarios 8.3 y 8.4 más el caso sin proveedor, y **siempre** restaura lo que apagó (también con error o Ctrl-C). Solo detiene `h5-redis` y `h3-events` del proyecto `h5-gateway-uat`:

```bash
H5_DISPOSABLE_UAT=yes python3 scripts/verify_stage_ii_faults.py | tail -n 12
```

Salida observada (las últimas 12 líneas; sin `| tail -n 12` son unas 70 líneas, una por cada una de las 26 comprobaciones). Tarda unos dos minutos:

```text
PASS: state B: the 503 is not stored (no-store)
  docker start h5-gateway-uat-h3-events-1
  h5-gateway-uat-h3-events-1 is healthy
  [events back] GET /api/v1/me/recommendations -> 200 X-Cache-Status=<absent> X-Recommendations-Cache=MISS Cache-Control=private, no-cache ETag="ca6218862084c044da7833a1dc8ba5a5" Vary=Authorization body={"degraded": true, "items": 10, "signals": {"history": "ok", "lexical": "ok", "popularity": "ok", "preferences": "ok", "semantic": "disabled"}}
PASS: after the restart recommendations answer 200 again
  [events back] GET /api/v1/events?limit=71 -> 200 X-Cache-Status=REVALIDATED X-Recommendations-Cache=<absent> Cache-Control=public, max-age=10, s-maxage=30 ETag="6a8a1b8ab297b68536d7b14b5eacd65b" Vary=<absent>
PASS: after the restart the Gateway no longer answers STALE

== Restoring whatever was stopped ==
PASS: everything stopped was restarted and is healthy

PASS: all 26 Stage II fault-injection checks
```

El script apunta al stack **sin modelo** de esta guía (los tres archivos de H5, embeddings y chat en `disabled`). En un stack levantado con `docker-compose.h5-ollama.yml` su comprobación 3, que exige el proveedor de embeddings `disabled`, falla igual. Además, con `--seed` el script corre primero el smoke de Recomendaciones (que siembra los datos) con los tres archivos de H5, y ese smoke toma `H5_EXPECT_CHAT=disabled` del archivo de vista previa si la terminal no exporta otro valor: en un stack cuyo chat usa un modelo hay que exportar antes `H5_EXPECT_CHAT=model`, o el primer chequeo del chat espera la respuesta fija del proveedor `disabled`. El script no se corrió sobre un stack con Ollama.

## 10. Opcional: modelo semántico con Ollama (verificado el 2026-12-13)

Esta sección se ejecutó el 2026-12-13 en la máquina del equipo con el modelo real `embeddinggemma:300m` (768 dimensiones). Se montó el volumen `ollama` **en solo lectura** y no se descargó ni se escribió nada en él. Lo que se midió y se vio, con las salidas reales, está en [spike-embeddings.md](evidencias/2026-12-12-stage-ii-recommendations-cache/spike-embeddings.md), [7.1-7.2-compose.md](evidencias/2026-12-12-stage-ii-recommendations-cache/7.1-7.2-compose.md) y [7.4-smoke.md](evidencias/2026-12-12-stage-ii-recommendations-cache/7.4-smoke.md).

Desde el change `stage-ii-event-chat`, el mismo archivo configura también el chat de eventos con el modelo `gemma4:e4b` (sección 10.1). Las salidas de esta sección que mencionan el chat vienen de la corrida de la tarea 5.2 de ese change, en GPU; las demás son de la verificación de esta sección, en CPU.

Dos archivos Compose opcionales, siempre **después** de los tres de H5 y nunca en CI:

- `docker-compose.h5-ollama.yml`: un contenedor `h5-ollama` (imagen `ollama/ollama:0.32.5` por defecto, CPU), el modelo de embeddings `embeddinggemma:300m` y el modelo de chat `gemma4:e4b` (proveedor `ollama` por defecto). También hace que el smoke de Recomendaciones espere el chat con modelo (`H5_EXPECT_CHAT=model` por defecto).
- `docker-compose.h5-ollama-gpu.yml`: solo la reserva de GPU NVIDIA; se agrega además del anterior si hay GPU.

El volumen de modelos es **externo**: Compose nunca lo crea ni lo borra (ni siquiera con `down -v`, que de todos modos esta guía no usa).

**Paso 1: qué imagen de Ollama.** La imagen es `${H5_OLLAMA_IMAGE:-ollama/ollama:0.32.5}`: `0.32.5` es la versión verificada contra el volumen `ollama` de esta máquina (la `0.40.5`, que se fijaba antes, respondía `model 'embeddinggemma:300m' not found` con ese volumen y no podía embeber nada). Con un volumen propio y un `pull`, usá el mismo valor por defecto. Para probar otra versión, definir la variable antes de levantar (sin crear archivos):

```sh
export H5_OLLAMA_IMAGE=ollama/ollama:0.32.5     # opcional; ese es el valor por defecto
```

**Paso 2: levantar y calentar.**

```sh
export H5_OLLAMA_VOLUME=ollama H5_OLLAMA_MOUNT_MODE=ro
F=("${F[@]}" -f docker-compose.h5-ollama.yml)        # CPU
F=("${F[@]}" -f docker-compose.h5-ollama-gpu.yml)    # solo si hay GPU NVIDIA
dc config -q && echo "compose ok"
dc up -d --wait h5-ollama h5-recommendations h5-gateway
dc exec -T h5-ollama ollama list                     # debe listar embeddinggemma:300m y gemma4:e4b
dc exec -T h5-recommendations python -m recommendations_service.chat_warmup   # chat: ver 10.1
dc exec -T h5-recommendations python -m recommendations_service.reindex
H5_EXPECT_SEMANTIC=ok dc run --rm --no-deps h5-recommendations-smoke | tail -n 3
```

Hay que usar el **mismo** conjunto `F` en todos los comandos posteriores, `down` incluido para incluir también `h5-ollama` en la detención. En la verificación se usó CPU (el archivo de GPU solo se probó en el spike, ver más abajo). Antes del `reindex` hay que haber cargado los datos de la sección 5.1; si no, no hay eventos que embeber. La línea `chat_warmup` se agregó con el chat: la corrida de la tarea 5.2 la ejecutó en ese lugar (después del `up` y antes del `reindex`), en GPU; la verificación de esta sección en CPU fue anterior al chat y no la tenía. En CPU, exportar antes del `up` el tiempo límite del chat (10.1).

Si el volumen de modelos no tiene `gemma4:e4b`, el chat se puede dejar sin modelo y conservar los embeddings: exportar `H5_CHAT_PROVIDER=disabled H5_EXPECT_CHAT=disabled` antes del `up` y saltear `chat_warmup` (no se ejecutó; lo dice el comentario del archivo Compose).

Observado con el modelo real (CPU):

- `ollama list` lista `embeddinggemma:300m` (621 MB). Con el chat, el volumen tiene que tener también `gemma4:e4b` (9,6 GB en disco, tarea 5.2).
- `reindex`: `reindex: events seen: 24, already stored: 0, embedded: 24, failed: 0`; la segunda corrida: `already stored: 24, embedded: 0`. Los 24 vectores guardados tienen 768 dimensiones.
- El smoke con `H5_EXPECT_SEMANTIC=ok` imprimió `H5_RECOMMENDATIONS_SEMANTIC_MODE=ok degraded=false`, `H5_RECOMMENDATIONS_HIT_OBSERVED=true`, `PASS: all 50 Stage II recommendation and cache checks` y terminó con código 0. Esa corrida fue **anterior al chat**. Ahora el smoke suma las 16 comprobaciones del chat y, con este archivo, espera el chat con modelo (`H5_EXPECT_CHAT=model`): el primer mensaje acepta una respuesta del modelo (`degraded: false`) o un fallback del modelo (`busy`, `unavailable`, `timeout` o `invalid_output`), no el fallback `disabled`. En la tarea 5.2 (GPU, después de `chat_warmup`, con `H5_CHAT_RATE_LIMIT=5`) terminó con `PASS: all 66 Stage II recommendation, cache and chat checks` y código 0.
- `X-Recommendations-Cache` pasa a `MISS` y luego `HIT` en la segunda consulta (7.3), porque la lista ya no está degradada (`degraded=False semantic=ok`).
- Tras guardar una preferencia, la primera consulta es `MISS` y la siguiente `HIT`.
- Los eventos que coinciden con la preferencia suben: con `jazz en vivo con saxo y piano` los cinco primeros son de jazz; con `comedia y stand-up, quiero reírme`, los tres primeros son de humor. Con el modelo apagado, preferencias sin palabras en común con los eventos no mueven la lista; con el modelo encendido sí (por ejemplo `algo para disfrutar con los chicos` sube la función de títeres al segundo lugar). Para preferencias muy abstractas el efecto es modesto.
- Los motivos son **solo orientativos** con el modelo activo: `matches_preferences` se arma con palabras compartidas (no aparece si el acierto viene solo del modelo) y `similar_to_purchase` aparece casi siempre; la lista ordenada es la fuente confiable.

Medidas del spike (`embeddinggemma:300m`, una corrida por configuración, orden de magnitud): CPU, primera llamada en frío 1,7 s y 0,3 s por texto en caliente; GPU (RTX 2070), 0,3 s por texto en caliente pero **26 s en frío**, más que el tiempo límite de 3 s del adaptador: la primera consulta a un Ollama de GPU recién arrancado puede salir degradada. Por eso conviene correr `reindex` primero (sección 5.2). El modelo `embeddinggemma-2:270m` no se pudo usar en esta máquina (necesita un runtime que las imágenes de Linux no traen, y tiene 512 dimensiones, no 768).

Si `reindex` termina con código 1 y `failed: N` (todos los lotes fallan) con un modelo real en una CPU cargada: el tiempo límite de cada pedido de embeddings del `reindex` es `EMBEDDING_REINDEX_TIMEOUT_SECONDS` (60 s por defecto, **aparte** de los 3 s por consulta, `EMBEDDING_TIMEOUT_SECONDS`, que no cambian). Antes de ese ajuste el `reindex` usaba los 3 s de la consulta y, con la CPU ocupada, cada lote de hasta 64 textos vencía y no se guardaba nada (hallazgo F-QA-04 de la revisión QA). Si aun con 60 s vence, subirlo para esa corrida, por ejemplo `dc exec -T -e EMBEDDING_REINDEX_TIMEOUT_SECONDS=180 h5-recommendations python -m recommendations_service.reindex`; el `reindex` guarda lo que alcanzó y una segunda corrida completa el resto. Las consultas de los clientes mantienen su límite corto y degradan con `semantic: unavailable` si el modelo tarda más.

Qué pasa si el montaje de solo lectura falla: `ollama serve` puede querer escribir un archivo de claves bajo `~/.ollama` al arrancar. Con `ro` eso puede dejar `h5-ollama` sin pasar su chequeo de salud; como `h5-recommendations` espera a que `h5-ollama` esté sano, **también el Gateway queda sin arrancar**. En la verificación el montaje de solo lectura **funcionó** (la única escritura rechazada fue un archivo de caché, que Ollama registró como advertencia), y el problema que apareció en la primera corrida fue la versión de la imagen (paso 1), ya corregido en el archivo. Si algo de esto falla, las salidas, de la más simple a la más costosa:

1. Quitar el archivo `docker-compose.h5-ollama.yml` de `F` y volver a levantar: vuelve el modo sin modelo (`EMBEDDING_PROVIDER=disabled`).
2. Crear un volumen propio `h5-ollama-models` (`docker volume create h5-ollama-models`), no definir `H5_OLLAMA_VOLUME` ni `H5_OLLAMA_MOUNT_MODE`, y bajar el modelo dentro con `dc exec -T h5-ollama ollama pull embeddinggemma:300m` (hace falta red; no se probó). Comprobar antes el espacio en disco.
3. Copiar el contenido del volumen `ollama` al volumen propio con un contenedor descartable que monte `ollama` en solo lectura. No está probado y duplica el tamaño de los modelos en disco.

### 10.1 Opcional: chat de eventos con `gemma4:e4b`

Estado: verificado por la tarea 5.2 del change `stage-ii-event-chat` el 2026-12-13, en GPU (NVIDIA RTX 2070 de 8 GB), con Ollama 0.32.5 y el volumen `ollama` en solo lectura: los dos proveedores (`ollama` y `openai_compat` contra el `/v1` del mismo Ollama), el calentamiento, el panel de React y el smoke con modelo. Cada punto de abajo marca lo que **no** se ejecutó: la CPU, el ejemplo con `curl -N`, un proveedor remoto y el archivo de `OLLAMA_KEEP_ALIVE`. Ningún proveedor pago se probó. Evidencia: [5.2-chat.md](evidencias/2026-12-13-stage-ii-event-chat/5.2-chat.md) y el [README de evidencias del chat](evidencias/2026-12-13-stage-ii-event-chat/README.md). Los datos son sintéticos: la corrida muestra que el modelo, el servicio y el Gateway funcionan juntos, no la calidad de las respuestas con datos reales.

**Qué hace.** `POST /api/v1/me/chat`, solo para clientes con sesión (un organizador recibe 403), con el panel "Buscá eventos con tus palabras" en React. El servicio busca una página de 5 eventos con el mismo ranking de las recomendaciones, le pide al modelo un JSON que solo puede citar esos eventos (`E1` a `E5`), controla el texto mientras llega y lo valida entero al final; las tarjetas (como mucho 3, armadas solo con el catálogo) aparecen recién con `done`. Si el modelo está ocupado, tarda, falla o responde algo inválido, el cliente recibe la respuesta fija con los tres primeros eventos de la página (`degraded: true` y `fallback_reason`). "Ver más" pide la página siguiente sin repetir eventos. Hay un límite de 20 mensajes por cliente cada 600 s (después, 429 con `Retry-After`). La decisión está en [ADR-0017](ADR-0017-grounded-chat.md).

**El modelo.** `gemma4:e4b` (8.0B, Q4_K_M, 9,6 GB en disco; cargado ocupó 3,2 GB de VRAM con contexto 4096 en la tarea 5.2). Tiene que estar en el volumen de modelos. Con un volumen propio se baja con `dc exec -T h5-ollama ollama pull gemma4:e4b` (hace falta red y espacio en disco; no se probó).

**Calentar antes de la demo.** Un modelo frío tarda en cargar mucho más que el tiempo límite de un turno, así que el primer cliente recibiría el fallback `timeout`. `chat_warmup` manda una sola llamada de tamaño real por el proveedor configurado, con un tiempo límite propio de 180 s, y no imprime la respuesta:

```bash
dc exec -T h5-recommendations python -m recommendations_service.chat_warmup
```

Salida observada en la tarea 5.2 (GPU, contenedor recién levantado), con código 0:

```text
chat warm-up: the model is ready, load time 90.50 s
```

Con el modelo ya cargado (al pasar a `openai_compat`) dio `load time 2.35 s`. Si falla, imprime una línea `chat warm-up failed: …` en stderr y sale con código 1 (por ejemplo, con el proveedor `disabled`). El proveedor `ollama` le pide a Ollama que mantenga el modelo cargado 30 minutos (`keep_alive`); en la tarea 5.2, `ollama ps` mostró `gemma4:e4b 3.2 GB 100% GPU 4096` después del calentamiento.

**GPU.** Es el caso verificado: agregar `docker-compose.h5-ollama-gpu.yml` a `F` (paso 2 de la sección 10). El tiempo límite de un turno queda en 10 s. En la tarea 5.2 la mediana del primer fragmento de texto fue 1,809 s y la de la respuesta completa 2,494 s con `ollama` (1,775 s y 2,502 s con `openai_compat`), medidas desde el cliente y a través del Gateway.

**CPU (no se ejecutó con el chat).** El spike midió en CPU entre 18 y 25 s por respuesta JSON (mediana), más que los 10 s por defecto. El tiempo límite de un turno es `H5_CHAT_TIMEOUT_SECONDS`; exportarlo **antes** del `up`:

```sh
export H5_CHAT_TIMEOUT_SECONDS=30
```

La configuración del servicio rechaza un valor mayor que 30: así siempre decide él antes de los 35 s que el Gateway espera en la ruta del chat. Si el stack ya estaba arriba, recrear Recomendaciones y después el Gateway (el Gateway resuelve la dirección de Recomendaciones al arrancar): `dc up -d --wait h5-recommendations` y `dc up -d --force-recreate --no-deps h5-gateway`. Esta variable solo se comprobó con `dc config` (sin ella, `CHAT_TIMEOUT_SECONDS=10`; con ella, `30`), no con un turno real en CPU. Aun con 30 s, la CPU sirve para probar el recorrido, no para una demo fluida: el spike la descartó para uso interactivo.

**Probar la ruta con `curl -N` (no se ejecutó).** Con las sesiones de la sección 6. `-N` evita que `curl` junte el stream en su buffer; el token viaja como variable y no se imprime:

```bash
curl -s -N -X POST "$G/me/chat" -H "Authorization: Bearer $T_JAZZ" \
  -H 'Content-Type: application/json' -H 'Accept: text/event-stream' \
  -d '{"message":"Quiero ir a escuchar jazz este mes, ¿qué me recomendás?"}'
```

Según el contrato, la respuesta es `200 text/event-stream` con `Cache-Control: no-store` y llega por partes: frames `event: token` con `data: {"text": "…"}` (texto que ya pasó los controles), como mucho un `event: replace` (solo en un fallback; reemplaza todo el texto anterior) y siempre un `event: done` al final, el único con las tarjetas (`events`), `degraded`, `fallback_reason`, `has_more` y `generated_at`. Sin el encabezado `Accept: text/event-stream`, la misma ruta responde un solo JSON con `answer` y esos mismos campos. Para pedir la página siguiente, el cuerpo lleva además `shown_event_ids` con los ids de los eventos ya mostrados (como mucho 50).

**Pasar al proveedor `openai_compat`.** El chat también habla el protocolo compatible con OpenAI (sin SDK). Contra el `/v1` del mismo Ollama, sin clave:

```sh
export H5_CHAT_PROVIDER=openai_compat H5_CHAT_BASE_URL=http://h5-ollama:11434/v1
dc up -d --wait h5-recommendations
dc up -d --force-recreate --no-deps h5-gateway
dc exec -T h5-recommendations python -m recommendations_service.chat_warmup
```

La tarea 5.2 corrió estos mismos comandos, con las dos variables delante del primer `up` en lugar de `export`. El log de arranque de Recomendaciones dice `chat provider=openai_compat model=gemma4:e4b base_url_host=h5-ollama api_key_set=false`. Para volver a `ollama`: `unset H5_CHAT_PROVIDER H5_CHAT_BASE_URL` y repetir los dos `up`.

Este proveedor no manda `keep_alive`, así que Ollama puede descargar el modelo cuando pasa su tiempo de inactividad por defecto y el turno siguiente pagaría la recarga (el spike midió entre 6,4 y 11,0 s). En la tarea 5.2 el modelo siguió cargado porque las llamadas del proveedor `ollama`, con `keep_alive` de 30 minutos, vinieron antes y después; la descarga con `openai_compat` solo **no se observó**. Para usar `openai_compat` contra este Ollama, levantar `h5-ollama` con `OLLAMA_KEEP_ALIVE=30m`. El archivo del repositorio no expone esa variable; un archivo Compose temporal, fuera del repositorio, la agrega (no se ejecutó con el stack; solo se comprobó con `dc config` que `h5-ollama` queda con `OLLAMA_KEEP_ALIVE=30m` y `OLLAMA_NOPRUNE=1`):

```sh
printf 'services:\n  h5-ollama:\n    environment:\n      OLLAMA_KEEP_ALIVE: 30m\n' > /tmp/h5-ollama-keep-alive.yml
F=("${F[@]}" -f /tmp/h5-ollama-keep-alive.yml)
dc up -d --wait h5-ollama h5-recommendations
dc up -d --force-recreate --no-deps h5-gateway
dc exec -T h5-recommendations python -m recommendations_service.chat_warmup
```

Recrear `h5-ollama` descarga los modelos de la memoria, por eso se repite `chat_warmup`. El mismo `F` sigue valiendo para todos los comandos posteriores, `down` incluido.

**Un proveedor remoto (no se ejecutó).** `H5_CHAT_BASE_URL` puede apuntar a otro servidor compatible con OpenAI. Entonces salen de la plataforma, junto con la instrucción fija y la fecha actual, solo los mensajes del cliente (el actual y hasta tres anteriores) y los campos públicos de los eventos de la página (referencia, nombre, lugar, inicio y descripción); nunca su id, su usuario, su token, sus compras ni el texto de su preferencia (ADR-0017). La clave es un secreto: se lee sin eco y se exporta, nunca se escribe en un archivo del repositorio ni en la línea de comandos:

```bash
read -rs H5_CHAT_API_KEY && export H5_CHAT_API_KEY
export H5_CHAT_PROVIDER=openai_compat H5_CHAT_BASE_URL=<url del proveedor>
```

Con la clave cargada **no** correr `dc config` sin `-q` (imprime los valores resueltos, la clave incluida). El log de arranque solo dice `api_key_set=true` o `false`. El modelo sigue siendo `gemma4:e4b` (`CHAT_MODEL` no se cambia desde una variable), y el archivo tampoco expone `CHAT_JSON_SCHEMA` para un servidor que no acepte el esquema JSON: un proveedor remoto necesita esos ajustes en otro archivo Compose. Ningún proveedor pago se probó.

## 11. Apagar (equivalente al paso 6 de H5)

Solo este proyecto, sin `-v` y sin purgar volúmenes. Las bases y Redis viven en memoria, así que al apagar se pierden los datos de la demo (el seed los vuelve a crear). Las imágenes locales se conservan para la próxima vez:

```bash
dc down
dc ps -a --format 'table {{.Service}}\t{{.Status}}'
```

## 12. Problemas frecuentes

| Síntoma | Causa y arreglo |
| --- | --- |
| `no space left on device` al construir | `/home` lleno. Liberar espacio fuera de Docker; no usar `prune` ni borrar volúmenes. |
| `required variable H5_SIGNALS_TOKEN is missing a value` en cualquier comando de Compose | La terminal no cargó los secretos: `source ~/.h5-demo.env`. Compose lo exige en todos los comandos, `down` incluido. |
| Ticketing responde 503 en las rutas de señales y las recomendaciones salen sin historial | `H5_SIGNALS_TOKEN` tiene menos de 32 caracteres (Compose solo rechaza un valor vacío). Regenerar con `openssl rand -hex 32`, actualizar el archivo y recrear el stack con `dc down`. |
| `seed` o el smoke terminan con código 2 o con "contraseña" | `DEMO_SEED_PASSWORD` vacía o con menos de 12 caracteres. |
| `login` devuelve un token vacío (HTTP 401) | Los usuarios no existen: falta el seed (5.1), o el stack se reinició y las bases en memoria se vaciaron. |
| `h5-ollama` no pasa a `healthy` y el Gateway no arranca | Solo con el archivo opcional de Ollama: ver la sección 10 (montaje `ro`, o quitar el archivo). |
| `verify_h5_correlation.py` falla con "Missing end-to-end recommendations correlation in h3-events" | La copia `rec:v1:catalog` (TTL 60 s) seguía en Redis y Recomendaciones no llamó a Events. Repetir el smoke con `H5_TRACE_COLD_WAIT_SECONDS=61` o en un stack nuevo. |
| `X-Recommendations-Cache` es siempre `MISS` | Esperado sin modelo: una lista degradada no se cachea (sección 7.3). Con modelo debería dar `HIT`. |
| Todos los `X-Cache-Status` del catálogo dan `HIT` y no se ve el `MISS` | La clave de la caché ya existía: usar un `limit` distinto (8.2) o esperar 10 minutos. |
| `reindex` termina con código 1 y `failed` igual a la cantidad de eventos (modelo real, CPU cargada) | Cada lote venció su tiempo límite. El `reindex` usa `EMBEDDING_REINDEX_TIMEOUT_SECONDS` (60 s); subirlo para esa corrida o liberar la CPU (sección 10). Una segunda corrida completa lo que falte. |
| El primer mensaje del chat con modelo recibe la respuesta fija con `fallback_reason: timeout` | El modelo estaba frío: correr `chat_warmup` (10.1) antes de la demo. En CPU, además, `H5_CHAT_TIMEOUT_SECONDS=30` antes del `up`. |
| El smoke de Recomendaciones falla en el primer mensaje del chat | `H5_EXPECT_CHAT` no coincide con el proveedor del stack: los tres archivos de H5 esperan `disabled`; con `docker-compose.h5-ollama.yml`, `model`. Con `H5_CHAT_PROVIDER=disabled` sobre el archivo de Ollama, exportar `H5_EXPECT_CHAT=disabled`. |
| El smoke falla en el 429 del chat | El smoke y el servicio tienen límites distintos: `H5_CHAT_RATE_LIMIT` (y `H5_CHAT_RATE_WINDOW_SECONDS`) tienen que estar exportadas igual cuando se levantó Recomendaciones y cuando corre el smoke. |
| `chat warm-up failed: the chat provider is disabled` | El stack no tiene el archivo de Ollama, o se exportó `H5_CHAT_PROVIDER=disabled`: sin modelo de chat no hay nada que calentar. |
| El script de fallos termina con código 2 | Se negó a correr: falta `H5_DISPOSABLE_UAT=yes`, alguna de las cinco variables o la contraseña de 12 caracteres. |
| El puerto 8091 está ocupado | Identificar qué proceso usa el puerto; no detener contenedores de otros proyectos. |

## Exclusiones explícitas

Sin pagos reales ni cola masiva (Etapa III). El modelo semántico fue verificado con datos sintéticos, según la sección 10. Los datos de la demo son sintéticos y sirven para validar el recorrido (seed, Gateway, señales, ranking y cachés), no la calidad real de las recomendaciones. El chat con modelo es opcional, se verificó solo en GPU y con datos sintéticos, y ningún proveedor pago se probó.
