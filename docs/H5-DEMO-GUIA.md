# Guía de demo de microservicios (H5) en Linux o macOS

> **Estado actual (14/12/2026): GO para el despliegue del TP con datos sintéticos**, por decisión del responsable. Las menciones anteriores a NO-GO conservan el contexto histórico. Ver [decisión](H5-TECHNICAL-ACCEPTANCE-DECISION.md) y [ensayo](evidencias/2026-12-14-legacy-rehearsal-automated.md).

Esta guía levanta la composición H5 (Identity, Events, Ticketing y, desde la Etapa II, Recomendaciones, cada servicio con su propia PostgreSQL, más Redis y el NGINX Gateway) desde bash o zsh. Después propone un guion que muestra en vivo cada aspecto del desafío "Arquitectura de microservicios" de la consigna. La receta para PowerShell está en el [README](../README.md#ejecutar-h5-como-uat-descartable), y el guion de recomendaciones y caché, en la [guía de la Etapa II](ETAPA-II-DEMO-GUIA.md).

H5 es un entorno descartable de prueba: las bases viven en memoria, no hay fallback a Legacy y **el corte a producción sigue en NO-GO**. Los comandos se probaron en Linux con zsh y bash ([evidencia](evidencias/2026-12-04-h5-demo-bash-guide/README.md)) y se volvieron a correr igual después de sumar la Etapa II ([evidencia](evidencias/2026-12-13-h5-demo-guide-stage-ii/README.md)); en macOS no se probaron.

## Requisitos

- Docker con Compose v2 (`docker compose version`).
- Node 22 y npm, `openssl`, `curl` y `python3`.
- Unos 3 GB libres en el disco donde Docker guarda sus datos:
  ```bash
  df -h "$(docker info --format '{{.DockerRootDir}}')"
  ```
- Los puertos 8091 (Gateway) y 5174 (React) libres. El stack Legacy puede seguir corriendo en 5173 y 8000.

## 1. Secretos descartables (una sola vez)

Los servicios se autentican entre sí con estos valores, y **todo** comando de Compose sobre H5 los necesita, incluidos `stop` y `down`. Se guardan en un archivo fuera del repositorio, que no se regenera si ya existe:

```bash
[ -f ~/.h5-demo.env ] || (umask 077 && printf 'export H3_INTERNAL_TOKEN=%s\nexport H4_SALES_TOKEN=%s\nexport H5_SIGNALS_TOKEN=%s\nexport H3_TEST_PASSWORD=%s\n' \
  "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" "$(openssl rand -hex 32)" "$(openssl rand -hex 12)" > ~/.h5-demo.env)
grep -q '^export H5_SIGNALS_TOKEN=' ~/.h5-demo.env || echo "export H5_SIGNALS_TOKEN=$(openssl rand -hex 32)" >> ~/.h5-demo.env
```

La segunda línea es para un archivo creado antes de la Etapa II: le agrega `H5_SIGNALS_TOKEN`, el secreto entre Ticketing y Recomendaciones, sin tocar los otros valores. Si ya lo tiene, no hace nada. **Nunca** imprimir ese archivo.

## 2. En cada terminal nueva

Desde la raíz del repositorio:

```bash
source ~/.h5-demo.env
F=(-f docker-compose.h3-contract.yml -f docker-compose.h4-live.yml -f docker-compose.h5-gateway-preview.yml)
P=h5-gateway-uat
G=http://127.0.0.1:8091/api/v1
```

## 3. Levantar H5

Es el mismo orden que el job `h5-gateway-stage-i` de CI. El primer build tarda unos minutos.

```bash
docker compose -p $P "${F[@]}" build h3-identity h3-events h4-ticketing h5-recommendations h5-gateway-smoke
docker compose -p $P "${F[@]}" up -d --wait h3-identity-db h3-events-db h4-ticketing-db h5-recommendations-db h5-redis
for s in h3-identity h3-events h4-ticketing; do
  docker compose -p $P "${F[@]}" run --rm --no-deps $s alembic upgrade head
done
docker compose -p $P "${F[@]}" run --rm --no-deps h3-identity python -m identity.h3_contract_seed
docker compose -p $P "${F[@]}" run --rm --no-deps h3-identity python -m identity.h5_admin_seed
docker compose -p $P "${F[@]}" up -d --wait h3-identity h3-events h4-ticketing h5-recommendations h5-gateway
curl -s http://127.0.0.1:8091/health
```

La última línea responde `{"status":"ok","mode":"three-service-preview"}`. Recomendaciones migra su propia base al arrancar, por eso el bucle de `alembic` no la incluye. El Gateway espera a que Recomendaciones esté sana.

**Prueba automática (opcional, recomendada antes de presentar).** Recorre todo por el Gateway y deja cargado un evento de prueba con una compra:

```bash
docker compose -p $P "${F[@]}" run --rm --no-deps h5-gateway-smoke | tee /tmp/h5-smoke.log
python3 scripts/verify_h5_correlation.py $P /tmp/h5-smoke.log
```

Termina con ocho líneas `PASS` del recorrido y nueve de correlación: la publicación y la compra en cada uno de los cuatro logs (Gateway, Identity, Events y Ticketing), y una final.

## 4. React contra el Gateway

En otra terminal, desde `frontend/`:

```bash
npm install --no-audit --no-fund --no-package-lock
VITE_API_PROXY_TARGET=http://127.0.0.1:8091 npm run dev -- --host 127.0.0.1 --port 5174 --strictPort
```

Abrir http://127.0.0.1:5174 y elegir **Operar ticketera**.

| Usuario | Rol |
| --- | --- |
| `h3owner` | organizador (`event_owner`) |
| `h3customer` | cliente (`customer`) |
| `h5admin` | administrador (`administrator`) |

Los tres usan la contraseña de `echo "$H3_TEST_PASSWORD"`.

## 5. Guion de la demo

| Aspecto de la consigna | Paso |
| --- | --- |
| Límites de servicios | 5.2 |
| Comunicación entre servicios | 5.3 |
| Manejo de fallos parciales | 5.4 |
| Despliegue independiente | 5.5 |
| Consistencia eventual | 5.6 |

Los pasos 5.2 a 5.5 usan la terminal del paso 2. Los resultados que se citan son los observados en el ensayo.

### 5.1 Recorrido funcional en React

1. Como `h3owner`: crear un evento futuro, agregarle una zona general con cupo 5 y publicarlo.
2. Como `h3customer`: comprar una entrada de ese evento y verla en **Mis tickets**.
3. Como `h5admin`: en **Roles**, pegar el UUID de otro usuario, elegir **Organizador** y **Cambiar rol**. Para tener un usuario de prueba, registrarlo desde la terminal del paso 2; el comando imprime su UUID:
   ```bash
   curl -s -X POST $G/auth/register -H 'Content-Type: application/json' \
     -d "{\"username\":\"demo$(date +%s)\",\"password\":\"demo-password-123\",\"display_name\":\"Demo\"}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])'
   ```

Todo pasa por el Gateway y ninguna llamada llega a Legacy.

### 5.2 Límites de servicios

```bash
docker compose -p $P "${F[@]}" ps --format 'table {{.Service}}\t{{.Status}}'
curl -s -o /dev/null -w 'ruta interna desde afuera: %{http_code}\n' $G/internal/sales-gates
```

Hay diez contenedores: cuatro servicios, cuatro bases (una por servicio, sin claves foráneas entre ellas), Redis (la caché de Recomendaciones) y el Gateway. El Gateway enruta por prefijo de ruta ([configuración](../gateway/three-service-preview.conf)) y responde 404 a las rutas internas entre servicios.

### 5.3 Comunicación sincrónica y correlación

Después de la compra del paso 5.1, buscar el identificador que el Gateway asignó a la última compra aceptada (`status=201`) y seguirlo por los logs:

```bash
RID=$(docker compose -p $P "${F[@]}" logs --no-log-prefix h5-gateway | grep 'method=POST path=/api/v1/orders status=201' | tail -1 | sed 's/^request_id=\([a-f0-9]*\).*/\1/')
docker compose -p $P "${F[@]}" logs --no-color | grep "$RID"
```

La compra aparece con el mismo identificador y su duración en cuatro logs: el Gateway (`request_time`), Ticketing (`duration_ms`), Identity, que Ticketing consulta en `/api/v1/internal/auth/introspect` para validar el token y el rol, y Events, al que Ticketing le pregunta si el evento está publicado (`GET /api/v1/events/{id}`). Ticketing reenvía el identificador a los dos servicios desde [#115](https://github.com/CipollaLucas/ticketing-tp/pull/115). Toda la comunicación entre servicios es **HTTP sincrónica**, con tiempos de espera acotados. **No hay mensajería asincrónica**: el broker y el *transactional outbox* quedaron como propuesta en [ADR-0005](ADR-0005-microservices-hexagonal.md).

### 5.4 Fallos parciales: Events caído

Preparar un token de cliente, el evento más reciente y una clave de idempotencia:

```bash
TOKEN=$(curl -s -X POST $G/auth/login -H 'Content-Type: application/json' \
  -d "{\"username\":\"h3customer\",\"password\":\"$H3_TEST_PASSWORD\"}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')
read EVENT ZONE <<<"$(python3 -c '
import json, urllib.request
g = "http://127.0.0.1:8091/api/v1"
items = json.load(urllib.request.urlopen(g + "/events?limit=100&offset=0"))["items"]
event = max(items, key=lambda item: item["created_at"])
zone = json.load(urllib.request.urlopen(g + "/events/" + event["id"] + "/inventory"))["zones"][0]
print(event["id"], zone["id"])
')"
KEY=demo-$(date +%s)
BODY="{\"event_id\":\"$EVENT\",\"items\":[{\"zone_id\":\"$ZONE\",\"quantity\":1,\"seat_ids\":[]}]}"
tickets() { curl -s $G/me/tickets -H "Authorization: Bearer $TOKEN" | python3 -c 'import json,sys; print("tickets:", json.load(sys.stdin)["total"])'; }
buy() {
  curl -s -D /tmp/h5-buy.headers -o /tmp/h5-buy.json -X POST $G/orders -H "Authorization: Bearer $TOKEN" \
    -H "Idempotency-Key: $KEY" -H 'Content-Type: application/json' -d "$BODY"
  head -1 /tmp/h5-buy.headers; grep -i '^idempotent-replayed' /tmp/h5-buy.headers; grep -o '"detail":"[^"]*"' /tmp/h5-buy.json
}
tickets
```

Apagar Events y probar:

```bash
docker compose -p $P "${F[@]}" stop h3-events
curl -s -o /dev/null -w 'catálogo: %{http_code} en %{time_total}s\n' "$G/events?limit=1&offset=0"
curl -s -o /dev/null -w 'stock: %{http_code}\n' $G/events/$EVENT/inventory
buy
tickets
```

Resultado del ensayo:

- el catálogo responde **504** a los 2 segundos: el Gateway no llega a Events y devuelve una página HTML, que es un desvío conocido. Pasa porque esa página del catálogo no estaba en la caché del Gateway. Si se hubiera pedido sin sesión en los últimos 10 minutos (por ejemplo, al repetir este paso), el Gateway respondería **200** con la copia guardada y `X-Cache-Status: STALE`: la caché de la Etapa II también amortigua este fallo ([guía de la Etapa II](ETAPA-II-DEMO-GUIA.md), 8.3);
- el stock y la compra responden **503 `Events unavailable`**: Ticketing no puede verificar el evento y rechaza sin escribir nada;
- **Mis tickets** sigue respondiendo con la misma cantidad que antes, porque depende solo de Ticketing e Identity.

```mermaid
sequenceDiagram
    participant B as Navegador o curl
    participant G as Gateway :8091
    participant T as Ticketing
    participant E as Events (detenido)
    B->>G: POST /api/v1/orders
    G->>T: misma solicitud, mismo X-Request-ID
    T-xE: ¿el evento está publicado?
    T-->>G: 503 Events unavailable (sin escribir)
    G-->>B: 503
    B->>G: GET /api/v1/events
    G-xE: upstream inalcanzable
    G-->>B: 504 (HTML)
```

Recuperar Events y reintentar con la **misma** clave:

```bash
docker compose -p $P "${F[@]}" up -d --wait h3-events
buy
buy
tickets
```

La primera compra responde **201** con `idempotent-replayed: false` y crea la orden. La segunda responde **200** con `idempotent-replayed: true`: es la misma orden. Hay un ticket más que antes del corte, no dos.

### 5.5 Despliegue independiente

Recrear solo Ticketing, como si se desplegara una versión nueva, mientras Events y la base de Ticketing siguen corriendo:

```bash
curl -s $G/events/$EVENT/inventory | python3 -c 'import json,sys; z=json.load(sys.stdin)["zones"][0]; print("disponibles antes:", z["available"])'
docker compose -p $P "${F[@]}" up -d --force-recreate --no-deps --wait h4-ticketing
curl -s -o /dev/null -w 'catálogo (Events): %{http_code}\n' "$G/events?limit=1&offset=0"
curl -s $G/events/$EVENT/inventory | python3 -c 'import json,sys; z=json.load(sys.stdin)["zones"][0]; print("disponibles después:", z["available"])'
tickets
```

Events no se reinicia y sigue respondiendo 200, y el stock y los tickets no cambian. Cada servicio tiene su propio Dockerfile, sus dependencias, sus migraciones y su job de CI. `--force-recreate` hace falta porque `up -d --build` no recrea un contenedor si su imagen no cambió.

### 5.6 Consistencia eventual

Publicar y despublicar un evento coordina dos servicios sin transacciones distribuidas. Events registra el comando y abre o cierra la venta en Ticketing; si la confirmación se pierde, el reintento converge al mismo estado sin duplicar efectos. No se muestra en vivo, porque forzar la pérdida necesita el overlay de fallas de H4. La evidencia es el job `h4-three-service-live` de CI y [H4-LOST-ACK-LIVE-RECOVERY.md](H4-LOST-ACK-LIVE-RECOVERY.md); el protocolo está en [ADR-0013](ADR-0013-events-ticketing-sale-gate.md).

## 6. Bajar H5

```bash
docker compose -p $P "${F[@]}" down
```

Cortar Vite con Ctrl+C. Se pierden todos los datos de H5; Legacy no se toca. Si no se va a volver a usar, borrar `~/.h5-demo.env`.

## 7. Problemas frecuentes

| Síntoma | Causa y solución |
| --- | --- |
| `error while interpolating ... required variable H3_INTERNAL_TOKEN is missing a value` | La terminal no tiene los secretos: `source ~/.h5-demo.env` y las variables del paso 2. |
| `required variable H5_SIGNALS_TOKEN is missing a value`, con los otros secretos cargados | El archivo de secretos es de antes de la Etapa II: repetir el paso 1, que solo agrega la variable que falta, y después `source ~/.h5-demo.env`. |
| `Port 5174 is already in use` | Usar otro puerto en `--port`. |
| `Bind for 127.0.0.1:8091 failed: port is already allocated` | Hay otro stack H5 corriendo: `docker ps --filter publish=8091` y bajarlo con su propio nombre de proyecto. |
| 502 en el Gateway después de reiniciar un servicio | NGINX guardó la dirección vieja: `docker compose -p $P "${F[@]}" up -d --force-recreate --no-deps h5-gateway`. |
| `no space left on device` en el build | Revisar `df -h` del paso de requisitos y liberar caché con `docker builder prune`. No usar `docker volume prune`: borra datos de otros proyectos. |
| Los servicios no llegan a `healthy` y sus logs muestran `TypeError` en `get_logger()` | La imagen instaló `opentelemetry-api` 1.46, que rompe FastAPI 0.165.1. El repositorio lo fija por debajo de 1.46 desde [#110](https://github.com/CipollaLucas/ticketing-tp/pull/110): actualizar la rama y repetir el `build` del paso 3. |
| Usuarios o eventos desaparecidos | Se reinició o recreó un contenedor `*-db`: sus datos viven en memoria. `down` y repetir el paso 3. Reiniciar los servicios (sin `-db`) no borra datos. |
