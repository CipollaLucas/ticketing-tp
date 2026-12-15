# Ticketing TP — Tópicos II 2026

Trabajo práctico grupal de tres integrantes, basado metodológicamente en [ticketin](https://github.com/jwackito/ticketin), con implementación propia en Python/FastAPI, React, PostgreSQL y Docker.

## Estado de la entrega — Etapa II

**Etapa II está implementada y mergeada:** el servicio de Recomendaciones usa el historial y las preferencias del cliente y la solución incorpora caché en navegador, Gateway y Redis. El change principal está archivado; el chat opcional también está integrado. Ver [entrega y evidencia](docs/ENTREGA-ETAPA-II.md).

**Para presentar la Etapa II**, seguir la [guía de demo](docs/ETAPA-II-DEMO-GUIA.md): levanta los servicios H5, Recomendaciones y caché, y carga datos sintéticos. El responsable dio GO para el TP con datos sintéticos; ver [decisión y límites](docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md).

El repositorio conserva dos modalidades: **H5** ejecuta los servicios independientes y la Etapa II; **Legacy** ejecuta el backend original de Etapa I y no incluye recomendaciones ni caché de Etapa II. Los pasos de Legacy se conservan más abajo para referencia. No hay pagos reales; colas, devoluciones, búsqueda avanzada y pruebas de carga corresponden a Etapa III.

## Arquitectura H5

```mermaid
flowchart TB
    UI["React + TypeScript (Vite)"] --> GW["NGINX Gateway /api/v1"]
    GW --> I["Identity :8001"]
    GW --> E["Events :8002"]
    GW --> T["Ticketing :8003"]
    GW --> R["Recomendaciones :8004"]
    R --> RDB[("Recomendaciones PostgreSQL + pgvector")]
    R --> C[("Redis")]
    R --> I
    R --> E
    R --> T
    I --> IDB[("Identity PostgreSQL")]
    E --> EDB[("Events PostgreSQL")]
    T --> TDB[("Ticketing PostgreSQL")]
    E -->|"HTTP interno autenticado: publicación / cierre"| T
    E -->|"Introspección / autorización"| I
    T -->|"Introspección de cliente"| I
```

| Componente | Responsabilidades |
| --- | --- |
| **Identity** | Usuarios, roles, login/logout, sesiones e introspección interna |
| **Events** | Metadatos, borradores, propietario, publicación y despublicación |
| **Ticketing** | Zonas, asientos, inventario, órdenes, tickets, claves idempotentes y puerta de ventas |
| **Gateway** | Enrutamiento por ruta pública, caché pública, rechazo de rutas internas, propagación de headers y bitácora HTTP |
| **Recomendaciones** | Preferencias e historial, ranking híbrido y caché distribuida en Redis |

**Patrones utilizados:** separación por capacidades de negocio y *database per service*; Gateway; puertos y adaptadores/hexagonal en componentes clave (no uniformemente en todos los módulos); *Unit of Work* transaccional en compras; bloqueos PostgreSQL y control de versiones; idempotencia de órdenes y comandos; coordinación recuperable de publicación/despublicación sin transacciones SQL distribuidas; RBAC, *fail-closed* y correlación mediante `X-Request-ID`.

Ticketing mantiene el descuento de stock, la orden y la emisión de tickets en **una única transacción local**. Events coordina apertura/cierre con comandos versionados y persistentes en Ticketing. Un reintento con la misma clave recupera el resultado original sin duplicar la compra.

Más detalles: [decisiones arquitectónicas](docs/ADR-0005-microservices-hexagonal.md), [compras y Unit of Work](docs/ADR-0006-ticketing-hexagonal-purchase.md), [protocolo de puerta de ventas](docs/ADR-0013-events-ticketing-sale-gate.md), [matriz React–OpenAPI](docs/H5-FRONTEND-OPENAPI-CONTRACTS.md).

## Ejecutar Legacy en local (Docker Desktop)

Estas instrucciones **no** arrancan los tres microservicios H5:

```bash
cp .env.example .env
docker compose up --build -d
docker compose exec backend alembic upgrade head
```

En PowerShell, usar `Copy-Item .env.example .env` en lugar de `cp` si se prefiere el comando nativo.

| Recurso Legacy | Dirección local |
| --- | --- |
| Frontend | http://localhost:5173 |
| API | http://localhost:8000/api/v1 |
| Swagger | http://localhost:8000/docs |
| Salud | http://localhost:8000/health |
| PostgreSQL | 127.0.0.1:5433 |

### Verificaciones Legacy

```bash
docker compose exec backend ruff check .
docker compose exec backend mypy app
docker compose exec -e TEST_POSTGRES_URL=postgresql+psycopg://ticketing:local-dev-only@db:5432/ticketing backend pytest -q
docker compose exec frontend npm run lint
docker compose exec frontend npx tsc --noEmit
docker compose exec frontend npm test
```

La URL del test usa las credenciales **exclusivas del entorno local** definidas en Compose. Ajustar si fueron modificadas. No usar credenciales productivas.

## Ejecutar H5 como UAT descartable

**En Linux o macOS (bash o zsh):** seguir la [guía de demo de H5](docs/H5-DEMO-GUIA.md). Trae la misma receta, React en el puerto 5174 junto al Legacy y un guion para mostrar en vivo cada aspecto de la arquitectura de microservicios.

**No combinar estos overlays con `docker-compose.yml`, bases o volúmenes Legacy.** Las bases H5 usan `tmpfs` y se pierden al destruir sus contenedores. En Windows, abrir PowerShell en la raíz del repositorio y configurar cuatro secretos **aleatorios de prueba**, no credenciales reales:

```powershell
$env:H3_INTERNAL_TOKEN = "<valor aleatorio de 32+ caracteres>"
$env:H4_SALES_TOKEN = "<otro valor aleatorio de 32+ caracteres>"
$env:H5_SIGNALS_TOKEN = "<otro valor aleatorio de 32+ caracteres>"
$env:H3_TEST_PASSWORD = "<contrasena aleatoria solo para UAT>"
$files = @(
  "-f", "docker-compose.h3-contract.yml",
  "-f", "docker-compose.h4-live.yml",
  "-f", "docker-compose.h5-gateway-preview.yml"
)
docker compose -p h5-gateway-uat @files config
docker compose -p h5-gateway-uat @files build h3-identity h3-events h4-ticketing h5-recommendations h5-gateway-smoke
docker compose -p h5-gateway-uat @files up -d --wait h3-identity-db h3-events-db h4-ticketing-db h5-recommendations-db h5-redis
foreach ($service in @("h3-identity", "h3-events", "h4-ticketing")) {
  docker compose -p h5-gateway-uat @files run --rm --no-deps $service alembic upgrade head
}
docker compose -p h5-gateway-uat @files run --rm --no-deps h3-identity python -m identity.h3_contract_seed
docker compose -p h5-gateway-uat @files run --rm --no-deps h3-identity python -m identity.h5_admin_seed
docker compose -p h5-gateway-uat @files up -d --wait h3-identity h3-events h4-ticketing h5-recommendations h5-gateway
curl.exe -i http://127.0.0.1:8091/health
docker compose -p h5-gateway-uat @files run --rm --no-deps h5-gateway-smoke
```

Recomendaciones migra su propia base al arrancar, por eso el bucle de `alembic` no la incluye. Todo comando de Compose sobre este stack (también `ps` y `down`) exige `H5_SIGNALS_TOKEN`. El recorrido completo de la Etapa II (seed, recomendaciones, cachés, smoke y fallos inyectados) está en la [guía de demo de Etapa II](docs/ETAPA-II-DEMO-GUIA.md).

La puerta HTTP H5 se publica **solo en loopback**, `http://127.0.0.1:8091`. El Frontend de la UAT completa utiliza un proxy Vite hacia ese Gateway; véase el job `h5-gateway-stage-i` de [GitHub Actions](.github/workflows/ci.yml), que también ejecuta Chromium, recuperación tras reinicio, restauración aislada y pruebas de aborto seguro.

Al finalizar, bajar **únicamente** este proyecto descartable:

```powershell
docker compose -p h5-gateway-uat @files down
```

No ejecutar `down -v` ni comandos de restauración destructiva sobre otros proyectos.

## Calidad, pruebas y evidencias

CI en GitHub Actions comprueba backend y frontend Legacy, servicios Identity/Events/Ticketing, contratos H3, HTTP H4 (incluida concurrencia y pérdida de ACK simulada), Gateway H5, React real en Chromium, restauración aislada y validaciones OpenSpec.

- [Evidencias de H5 y runs CI comprobados](docs/H5-FINAL-ACCEPTANCE-EVIDENCE.md)
- [Acta de aceptación del prototipo académico](docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md)
- [Guía de demo original de Etapa I](docs/ETAPA-I-DEMO-GUIA.md)
- [Entrega de Etapa II (recomendaciones y caché)](docs/ENTREGA-ETAPA-II.md)
- [Guía de demo de Etapa II](docs/ETAPA-II-DEMO-GUIA.md)
- [Plan del equipo](docs/PLAN-EQUIPO.md)
- [Bitácora del proyecto](docs/BITACORA.md)
- [Contribución](CONTRIBUTE.md)

**Limitaciones verificadas:** las pruebas de `pg_restore` no demuestran paridad fila por fila de un clúster recuperado; la pérdida de ACK se simula con HTTP 503 después del commit, no con una caída real del proceso; el rollback se ensayó con datos sintéticos en bases descartables ([evidencia](docs/evidencias/2026-12-14-legacy-rehearsal-automated.md)). No se implementó un broker, *transactional outbox* ni un cutover productivo.

## Etapas de trabajo y OpenSpec

- **Etapa I:** funciones de ticketera, UI React, autenticación, eventos, inventario y compra simulada.
- **H1–H5:** migración incremental a componentes hexagonales y tres microservicios independientes, con Gateway y aceptación de alcance académico.
- **Etapa II (cerrada, [PR #117](https://github.com/CipollaLucas/ticketing-tp/pull/117)):** recomendación y caché. Implementada y verificada localmente y con el modelo de embeddings real, con la CI de GitHub en verde y las revisiones de agentes de IA hechas; mergeada el 13/12/2026 y archivada en OpenSpec. El chat de eventos opcional se integró y archivó en el [PR #121](https://github.com/CipollaLucas/ticketing-tp/pull/121). Ver [entrega de Etapa II](docs/ENTREGA-ETAPA-II.md) y la [guía de demo](docs/ETAPA-II-DEMO-GUIA.md).
- **Etapa III (pendiente):** colas, devoluciones, búsqueda avanzada y *stress tests*.

El change [`h5-gateway-stage-i-cutover`](openspec/changes/archive/2026-12-04-h5-gateway-stage-i-cutover/tasks.md) está **archivado** desde [PR #115](https://github.com/CipollaLucas/ticketing-tp/pull/115), después de la aceptación de las revisiones técnica y QA ([decisión](docs/H5-TECHNICAL-ACCEPTANCE-DECISION.md)). La aceptación original fue académica; la decisión posterior autoriza el despliegue del TP con datos sintéticos.

**Cierre OpenSpec (2026-12-04, [PR #110](https://github.com/CipollaLucas/ticketing-tp/pull/110)):** los otros 22 changes de Etapa I y H1–H4 están conciliados con evidencia y archivados en [`openspec/changes/archive/`](openspec/changes/archive/). Sus specs están en [`openspec/specs/`](openspec/specs/). El paraguas `microservices-hexagonal-migration` y `h5-gateway-stage-i-cutover` se archivaron después, en [PR #115](https://github.com/CipollaLucas/ticketing-tp/pull/115), una vez aceptado H5. La CI valida en modo estricto los changes activos, las specs y las tasks de los changes archivados.

El [PR #127](https://github.com/CipollaLucas/ticketing-tp/pull/127) concilia el archivo de cuatro changes ya mergeados. La [bitácora](docs/BITACORA.md#cierre-openspec-de-la-entrega-de-etapa-ii) registra el desvío de archivo posmerge y enlaza las aprobaciones y la CI. `legacy-http-audit-health` (#122) sigue activo, con CI verde y una revisión de tipo comentario. El change [etapa-ii-entrega](openspec/changes/archive/2026-12-14-etapa-ii-entrega/tasks.md) se archivó como último commit del mismo PR #127 tras la aprobación y la CI verde de la implementación. La CI del commit de archivo es el último control antes del merge.

## Advertencia operativa

**PRODUCTION CUTOVER = GO para el TP con datos sintéticos**, por decisión del responsable del 14/12/2026. El ensayo de migración y rollback pasó en un entorno descartable; sus [limitaciones](docs/evidencias/2026-12-14-legacy-rehearsal-automated.md) siguen vigentes. No se comprobó el corte con datos reales ni hay pagos reales. La decisión no afirma que se haya ejecutado un despliegue.
