# Entrega Etapa II — Recomendaciones y caché (Tópicos II 2026)

Estado al 13/12/2026: **Etapa II implementada, verificada y mergeada en `main`**. El PR [#117](https://github.com/CipollaLucas/ticketing-tp/pull/117) se mergeó el 13/12/2026 (squash `1dcc948`), después de reabasarlo sobre `main` tras el merge de #115 y #116, y el change se archivó en un PR aparte (`chore/openspec-archive-stage-ii`). La CI de GitHub pasó en verde (13 de 13 jobs) sobre la cabeza final `b9183de` ([corrida 49152293757](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49152293757)), sobre `515fdbb` ([corrida 49140184568](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49140184568)) y, después del rebase, sobre `bb59c6c` ([corrida 49150658974](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49150658974)), que incluye 10.1, el endurecimiento y los arreglos de las revisiones; la primera corrida ([49130394805](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49130394805)) también fue verde sobre `4182dd3`. El merge lo hizo CipollaLucas, que no es el autor del PR; según el equipo, lo aprobó, pero GitHub registra el merge y no una review formal. Este documento no afirma ninguna aprobación, ninguna corrida de CI ni ningún resultado con un modelo de embeddings real que no exista (el único resultado con un modelo real es el del 13/12/2026 descrito más abajo, con sus salvedades). La fecha de entrega usada por el equipo es el 14/12/2026. El chat de eventos (change `stage-ii-event-chat`, opcional) va en su propio PR contra `main`, el [#121](https://github.com/CipollaLucas/ticketing-tp/pull/121), desde la rama `feat/stage-ii-event-chat`: todavía **no está mergeado**. CipollaLucas lo aprobó y la CI de GitHub pasó en verde (13 de 13 jobs) sobre su cabeza `fe694d3` ([corrida 49205530544](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49205530544)); el commit de archivo del change, el último del PR, se agregó después y su CI no se registra acá. El ADR-0017 está en Accepted desde ese commit; sus filas de abajo lo dicen. No se incluye pago real. El 14/12/2026 el responsable decidió **GO para el despliegue del TP con datos sintéticos**, después del [ensayo descartable](evidencias/2026-12-14-legacy-rehearsal-automated.md); no se afirma que el despliegue se haya ejecutado.

## Alcance previsto por el enunciado
El enunciado pide, para la Etapa II, la integración con un sistema de recomendación y caché:
- **Funcional:** generar recomendaciones personalizadas de eventos según el historial y las preferencias del cliente.
- **Técnico:** definir qué cachear, dónde (cliente, CDN, servicio, distribuido), la política de invalidación y el TTL según el tipo de dato.

Cada etapa se gestiona como un change OpenSpec: `stage-ii-recommendations-cache` (proposal, cuatro capacidades nuevas y tres modificadas, design con las decisiones D1 a D14, tasks). No incluye colas masivas, devoluciones, búsqueda multicriterio ni pruebas de estrés (Etapa III) ni categorías de eventos.

## Qué entrega la Etapa II

| Entregable | Qué es |
| --- | --- |
| Servicio Recomendaciones (`services/recommendations`) | Cuarto servicio de H5, con su propia base PostgreSQL con pgvector, migraciones Alembic, `/health`, bitácora HTTP e introspección contra Identity que falla cerrada. Mismo diseño hexagonal que Identity, Events y Ticketing (`domain/` puro, con un test de arquitectura) |
| Ranking híbrido y explicable | Tres rankings (denso por embeddings, léxico TF-IDF y popularidad por tickets vendidos) fusionados con RRF ponderado y diversificados con MMR. Cada ítem trae sus razones. Sin modelo generativo en el camino de la request. Arranque en frío: eventos más populares. Si el proveedor de embeddings cae, se omite el ranking denso y la respuesta lo marca como degradada |
| Preferencias del cliente | `GET/PUT /api/v1/me/preferences` (texto libre de hasta 500 caracteres), guardadas por Recomendaciones; al guardar, la siguiente recomendación las usa |
| Señales de compra en Ticketing | Rutas privadas bajo `/api/v1/internal/` (compras por cliente y tickets vendidos por evento), sin identificadores de ticket, asiento ni orden; apagadas por defecto con `RECOMMENDATION_SIGNALS_ENABLED` y con credencial de servicio |
| Estrategia de caché por tipo de dato | Tres capas: navegador (`Cache-Control` y `ETag` en Events, 304), Gateway NGINX como rol de CDN (`proxy_cache` solo para lecturas públicas de Events, sin `Authorization`, `STALE` si Events cae, cabecera `X-Cache-Status`) y Redis distribuido con cache-aside en Recomendaciones. Lo que nunca se cachea: stock, compras, órdenes, tickets e introspección de Identity |
| React | Carrusel de recomendaciones y panel de preferencias para el cliente autenticado, por el mismo `/api/v1`; se ocultan si la ruta no existe (Legacy) |
| ADR-0015 y ADR-0016 | Estrategia de caché por tipo de dato; recomendador híbrido y proveedores de embeddings |
| Datos y guía de demo | Conjunto de datos **sintético** (24 eventos, 7 usuarios, 10 compras) y [guía de demo en español](ETAPA-II-DEMO-GUIA.md) |
| Chat de eventos (opcional; PR #121 aprobado, sin mergear) | `POST /api/v1/me/chat` y un panel lateral en React: el cliente describe con sus palabras qué busca y recibe una respuesta corta con hasta 3 eventos del catálogo. Cada página de 5 eventos sale del ranking de ADR-0016; el modelo solo puede citar esos eventos, el texto se controla mientras llega y se valida entero al final (las tarjetas aparecen recién entonces) y, si el modelo falla o tarda, el cliente recibe una respuesta fija con eventos. Respuesta en JSON o en stream por el Gateway, sin caché, con un límite de 20 mensajes por cliente cada 10 minutos. Proveedor `ollama` (`gemma4:e4b`) por defecto, `openai_compat` opcional y `disabled` en CI. Verificado localmente, también con el modelo real en GPU ([evidencias del chat](evidencias/2026-12-13-stage-ii-event-chat/README.md)); [ADR-0017](ADR-0017-grounded-chat.md) en Accepted |

## Cómo responde al enunciado

| Pedido del enunciado | Respuesta | Dónde verlo |
| --- | --- | --- |
| Recomendaciones según historial y preferencias | Perfil = compras (las recientes pesan más) + preferencias en texto libre; ranking híbrido con razones | [ADR-0016](ADR-0016-hybrid-recommender.md), design D4 a D6, spec `event-recommendations` |
| Qué cachear y dónde (cliente, CDN, servicio, distribuido) | Navegador, Gateway (CDN), Redis de Recomendaciones (servicio y distribuido); tabla por tipo de dato | [ADR-0015](ADR-0015-caching-strategy.md), design D7 a D10, spec `caching-policy` |
| Política de invalidación | TTL donde el dueño del dato no puede avisar (Events, Ticketing); borrado explícito donde Recomendaciones escribe (preferencias); direccionamiento por contenido en embeddings | ADR-0015 |
| TTL según el tipo de dato | Catálogo: 10 s en el navegador y 30 s en el Gateway (peor caso 40 s); detalle 15 s y 30 s (45 s); popularidad 5 min; lista del cliente 2 min; preferencias nunca | Tabla de ADR-0015 |
| Integración con un sistema de recomendación | Servicio propio detrás del Gateway, con su base; se lee a los otros servicios por sus APIs y no se replica nada | Design D1 y D2 |
| Recomendaciones según preferencias, pedidas en lenguaje natural (agregado opcional, más allá de lo pedido) | El chat de eventos usa el mismo ranking y solo muestra eventos del catálogo; no cambia el carrusel ni la política de caché (sus respuestas son `no-store`). Va en un PR aparte, todavía sin mergear | [ADR-0017](ADR-0017-grounded-chat.md), change `stage-ii-event-chat`, spec `event-chat` |

## Arquitectura

```mermaid
flowchart LR
    B[Navegador React] -->|/api/v1| G[Gateway NGINX\nproxy_cache solo Events público]
    G --> I[Identity]
    G --> E[Events]
    G --> T[Ticketing]
    G -->|/api/v1/me/recommendations\n/api/v1/me/preferences| R[Recomendaciones]
    R -->|introspección, nunca cacheada| I
    R -->|catálogo, 2 s| E
    R -->|señales internas con credencial| T
    R --> X[(Redis cache-aside)]
    R --> V[(PostgreSQL + pgvector)]
    R -.->|opcional| M[Proveedor de embeddings\nOllama u OpenAI compatible]
```

El Gateway sigue respondiendo 404 a `/api/v1/internal/` desde el navegador. Los diagramas de secuencia (recomendación con caché vacía y con HIT, guardado de preferencias, caídas de Redis y de Events) están en la sección *Sequence diagrams* del [design](../openspec/changes/archive/2026-12-13-stage-ii-recommendations-cache/design.md).

## Decisiones

- [ADR-0015](ADR-0015-caching-strategy.md): estrategia de caché por tipo de dato (design D7 a D9).
- [ADR-0016](ADR-0016-hybrid-recommender.md): recomendador híbrido por contenido y proveedores de embeddings (design D4 a D6).
- Estado de ambos ADR: **Accepted** desde el 13/12/2026, en el archivo del change, después del merge de #117 y de la CI en verde sobre su cabeza `b9183de`.
- [ADR-0017](ADR-0017-grounded-chat.md): chat de eventos con citas validadas y proveedores de chat (change `stage-ii-event-chat`, design D1 a D16). Estado **Accepted** desde el commit de archivo de ese change, después de aprobar su PR (#121) y con la CI en verde sobre `fe694d3`.
- [Design](../openspec/changes/archive/2026-12-13-stage-ii-recommendations-cache/design.md), D1 a D14: cuarto servicio H5 (D1), lectura por API sin replicar (D2), señales de Ticketing tras un puerto (D3), ranking híbrido (D4), proveedor de embeddings con `embeddinggemma` por defecto (D5), vectores en pgvector por contenido (D6), política de caché (D7), `proxy_cache` del Gateway en dos locations (D8), Redis cache-aside que se omite si cae (D9), cabeceras y 304 en Events (D10), Compose, Ollama y CI (D11), React (D12), datos de demo y evaluación opcional (D13), panel conversacional como extra fuera de las specs (D14, **no está en este change**: pasó a su propio change, `stage-ii-event-chat`, con PR aparte).
- Dos cambios deliberados a specs durante la implementación: un escenario del requisito de diversidad MMR se reescribió y se agregó el de "evento débilmente relevante", y la spec `caching-policy` se enmendó para que una lista degradada nunca se cachee (por eso, sin modelo, una request repetida es `MISS` y no `HIT`).

## Evidencias y trazabilidad

El índice completo, con cada comando y su resultado real, es el [README de evidencias](evidencias/2026-12-12-stage-ii-recommendations-cache/README.md). Todos los números siguientes están copiados de ahí y de los archivos que enlaza.

| Componente | Evidencia | Estado |
| --- | --- | --- |
| Andamiaje y migración de Recomendaciones | [1.3](evidencias/2026-12-12-stage-ii-recommendations-cache/1.3-scaffold.md), [1.4](evidencias/2026-12-12-stage-ii-recommendations-cache/1.4-migration.md) | Implementado y comprobado (migración `0001_recommendations`, upgrade y downgrade) |
| Puerto de embeddings y adaptadores | [2.2](evidencias/2026-12-12-stage-ii-recommendations-cache/2.2-embedding-port.md) | Implementado; `36 passed` con transporte simulado, sin red ni modelo |
| Señales de Ticketing | [3](evidencias/2026-12-12-stage-ii-recommendations-cache/3-ticketing-signals.md) | Implementado; suite de Ticketing `164 passed` con PG y `142 passed, 22 skipped` sin PG |
| Dominio de ranking | [4](evidencias/2026-12-12-stage-ii-recommendations-cache/4-ranking-domain.md) | Implementado, con tres rondas de corrección y mutantes M1 a M7 detectados |
| Adaptadores, almacén PG, casos de uso, rutas HTTP, reindex | [5.1](evidencias/2026-12-12-stage-ii-recommendations-cache/5.1-adapters.md), [5.2](evidencias/2026-12-12-stage-ii-recommendations-cache/5.2-pg-store.md), [5.3](evidencias/2026-12-12-stage-ii-recommendations-cache/5.3-use-cases.md), [5.4](evidencias/2026-12-12-stage-ii-recommendations-cache/5.4-http-routes.md), [5.5](evidencias/2026-12-12-stage-ii-recommendations-cache/5.5-reindex.md) | Implementado; coseno SQL contra NumPy con diferencia máxima `2.5e-8` |
| Cabeceras de caché en Events | [6.1](evidencias/2026-12-12-stage-ii-recommendations-cache/6.1-events-cache-headers.md) | Implementado; RED `32 failed, 1 passed`, GREEN `33 passed`; Events `191 passed` con PG |
| Caché Redis | [6.2](evidencias/2026-12-12-stage-ii-recommendations-cache/6.2-redis-cache.md) | Implementado; `570 passed, 24 skipped` con Redis real |
| Caché del Gateway | [6.3](evidencias/2026-12-12-stage-ii-recommendations-cache/6.3-gateway.md) | Implementado; verificador de contrato 25 tests OK, `nginx -t` OK, MISS/HIT/BYPASS/EXPIRED/STALE contra un upstream de prueba |
| Composición H5 con el servicio nuevo | [7.1 y 7.2](evidencias/2026-12-12-stage-ii-recommendations-cache/7.1-7.2-compose.md) | Comprobado en vivo sin Ollama: 9 servicios sanos más el Gateway. Con Ollama real (13/12/2026, solo archivos del repositorio, imagen `0.32.5` por defecto): `reindex` embebió 24 de 24 eventos y la segunda corrida 0 |
| Datos de demo | [7.3](evidencias/2026-12-12-stage-ii-recommendations-cache/7.3-demo-seed.md) | `users created 7, organizers promoted 3, events created 24, purchases placed 10`; la segunda corrida no crea nada |
| Smoke de Etapa II | [7.4](evidencias/2026-12-12-stage-ii-recommendations-cache/7.4-smoke.md) | Sin modelo: `PASS: all 48 Stage II recommendation and cache checks`, exit 0. Con Ollama real (`H5_EXPECT_SEMANTIC=ok`): `PASS: all 50 Stage II recommendation and cache checks`, `H5_RECOMMENDATIONS_HIT_OBSERVED=true`, exit 0 (se repitió con la superposición del repositorio, sin archivo adicional) |
| Fallos inyectados (Redis y Events) | [7.5](evidencias/2026-12-12-stage-ii-recommendations-cache/7.5-faults.md) | `PASS: all 26 Stage II fault-injection checks`, exit 0, en dos stacks nuevos |
| Correlación entre servicios | [7.6](evidencias/2026-12-12-stage-ii-recommendations-cache/7.6-correlation.md) | El mismo ID de request aparece en los logs de Gateway, Recomendaciones, Identity, Events y Ticketing |
| CI (simulación local) | [7.7](evidencias/2026-12-12-stage-ii-recommendations-cache/7.7-ci.md) | Job `recommendations`: ruff limpio, mypy sin problemas en 61 archivos, `697 passed` con PG y Redis sin skips; los 14 pasos del job `h5-gateway-stage-i` ampliado terminaron con `exit=0`. **Solo simulado, no corrió en GitHub** |
| React | [8.1 a 8.3](evidencias/2026-12-12-stage-ii-recommendations-cache/8.1-8.3-react.md) | `67 passed` en 9 archivos de vitest; `tsc`, `eslint` y `vite build` limpios |
| OpenAPI y UAT en navegador | [8.4](evidencias/2026-12-12-stage-ii-recommendations-cache/8.4-browser-uat.md), capturas [carrusel](evidencias/2026-12-12-stage-ii-recommendations-cache/8.4-carousel.png) y [foco](evidencias/2026-12-12-stage-ii-recommendations-cache/8.4-focus-ring.png) | Hecho localmente, con salvedades: el verificador de OpenAPI cubre ahora Recomendaciones (15 operaciones de React contra métodos de OpenAPI de dueño único); UAT en Chromium real (Playwright 1.62 local), exit 0, con carrusel, teclado, preferencias, ETag/304 y banner 401; dos capturas. Salvedades: la CI fija Playwright 1.56 y no corrió en GitHub; el ocultamiento por 404/503 a través del Gateway, el modo demo y un 422 del servidor no se comprobaron en el navegador; la sonda del build de producción se hizo con un script descartable fuera del repositorio |
| Spike de embeddings con `embeddinggemma:300m` | [2.1](evidencias/2026-12-12-stage-ii-recommendations-cache/spike-embeddings.md) | 768 dimensiones; en cada una de tres consultas los eventos relacionados quedan por encima de todos los no relacionados (márgenes de coseno +0.236, +0.266, +0.115); latencia en caliente 0,3 s por texto en CPU y en GPU, arranque en frío 1,7 s (CPU) y 26 s (GPU, por encima del tiempo límite de 3 s del adaptador). `embeddinggemma-2:270m` se intentó y no corre en esta máquina (falta el runtime MLX; 512 dimensiones). Datos sintéticos y muestra pequeña |
| Correcciones tras las revisiones de agentes de IA | [11](evidencias/2026-12-12-stage-ii-recommendations-cache/11-hardening.md), [12](evidencias/2026-12-12-stage-ii-recommendations-cache/12-qa-frontend-fixes.md), [13](evidencias/2026-12-12-stage-ii-recommendations-cache/13-review-fixes.md), [registro de las revisiones](evidencias/2026-12-13-stage-ii-agent-review/README.md) | Siete hallazgos LOW corregidos (id de request en `HIT` del Gateway, `no-store` en Identity, timeout propio del `reindex`, límite de 50 compras calificado en el spec, test de la huella con el modelo, y los dos del frontend), más los de las revisiones de tarea de 10.1 y del hardening. Cifras reales en [13](evidencias/2026-12-12-stage-ii-recommendations-cache/13-review-fixes.md). La re-revisión acotada (agente de IA, 13/12/2026) las verificó, también en el stack H5 en vivo (smoke de Etapa II 48/48 sin modelo, fallos 26/26, correlación en cinco logs, `no-store` de Identity y tres `HIT` con tres `X-Request-ID` distintos a través del Gateway) |
| Guía de demo en español | [9.4](evidencias/2026-12-12-stage-ii-recommendations-cache/9.4-guide-run.md) | Los 21 bloques `bash` de la [guía](ETAPA-II-DEMO-GUIA.md) se ejecutaron tal como están escritos en un stack nuevo, sin Ollama; el run imprimió 0 ocurrencias de cada secreto |
| Documentos de entrega | [9.5](evidencias/2026-12-12-stage-ii-recommendations-cache/9.5-delivery-docs.md) | Este documento, la línea del README, la fila de la bitácora y el estado de los ADR; verificación de enlaces |

### Resumen de verificación

- **Tests por capa (reales, de los archivos de evidencia):** Recomendaciones `697 passed` con PG y Redis y sin skips (simulación del job de CI); Ticketing `164 passed` con PG; Events `191 passed` con PG; frontend `67 passed`; verificador del Gateway 25 tests OK; scripts de `scripts/` `Ran 108 tests ... OK` ([8.4](evidencias/2026-12-12-stage-ii-recommendations-cache/8.4-browser-uat.md)); tras la corrección final de `StopGuard` (dos tests nuevos) `python3 -m unittest` en `scripts/` da `Ran 110 tests ... OK`.
- **Stack en vivo, sin modelo (proyecto descartable `h5-gateway-uat`):** smoke `all 48 ... checks`; fallos inyectados `all 26 ... checks`; correlación en cinco procesos.
- **Cabeceras observadas en vivo:** catálogo `cache-control: public, max-age=10, s-maxage=30` con `ETag`; Gateway `X-Cache-Status` en `MISS`, `HIT`, `BYPASS`, `STALE` y `REVALIDATED`; lista de recomendaciones `private, no-cache` con `Vary: Authorization`; con Redis caído `X-Recommendations-Cache: BYPASS` y la respuesta sigue siendo 200. Ninguna respuesta `/api/v1/me/*` fue un `HIT` del Gateway (23 vistas en una corrida).
- **Corrida con el modelo real (13/12/2026, `embeddinggemma:300m` por Ollama, volumen `ollama` montado en solo lectura, imagen `ollama/ollama:0.32.5`, solo archivos del repositorio):** `reindex` 24 de 24 y luego 0; smoke con `H5_EXPECT_SEMANTIC=ok`: `all 50 ... checks`, `H5_RECOMMENDATIONS_HIT_OBSERVED=true`, exit 0; `MISS` y luego `HIT` de la lista y tras guardar una preferencia; el ID de correlación en los cinco logs ([7.4](evidencias/2026-12-12-stage-ii-recommendations-cache/7.4-smoke.md), [7.1 y 7.2](evidencias/2026-12-12-stage-ii-recommendations-cache/7.1-7.2-compose.md)). Antes hubo una corrida con un proveedor de reemplazo (stub descartable, fuera del repositorio) que no dice nada de la calidad de `embeddinggemma`.
- **Escaneo de secretos** de la carpeta de evidencias: 22 coincidencias, todas leídas y ninguna es un secreto (detalle en el README de evidencias).

Los datos de la demo son inventados: sirven para comprobar que el recorrido funciona (seed, Gateway, señales, ranking y cachés), no para medir la calidad de recomendaciones reales.

## No verificado o pendiente

| Pendiente | Estado |
| --- | --- |
| Tarea 2.1: spike con un modelo de embeddings real (Ollama, `embeddinggemma`) | **Hecha** (13/12/2026, con la aprobación del usuario para montar el volumen `ollama` en solo lectura). Texto de la tarea ajustado a lo ocurrido: `embeddinggemma:300m` medido en CPU y GPU; `embeddinggemma-2:270m` intentado, no corre aquí. Salvedades: datos sintéticos, muestra pequeña y arranque en frío de GPU de 26 s (más que el límite de 3 s). La imagen fijada antes (`0.40.5`) no encontraba el modelo de ese volumen; el archivo usa ahora `0.32.5` por defecto (`H5_OLLAMA_IMAGE` la reemplaza) |
| Calidad del ranking semántico (señal `dense`) con un modelo real | **Medida solo con datos sintéticos**: 10 textos, 3 consultas y 24 eventos de demo; los eventos relacionados suben y se vieron listas distintas por perfil. No es la calidad con datos reales; la evaluación hit-rate@5 (tarea 10.1) se hizo sobre una población simulada y sintética (ver su fila). Con el modelo activo, los motivos `similar_to_purchase` (casi siempre presente) y `matches_preferences` (solo por palabras compartidas) son orientativos |
| `HIT` de una lista de recomendaciones con Ollama | **Observado** el 13/12/2026 (smoke con `H5_RECOMMENDATIONS_HIT_OBSERVED=true`; `MISS` y luego `HIT`), también con los archivos del repositorio sin cambios locales. La sección 10 de la guía está actualizada con esto |
| CI en GitHub | [Corrida 49152293757](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49152293757): 13 de 13 jobs en verde sobre `b9183de`, la cabeza final de #117. Antes: [corrida 49150658974](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49150658974) sobre `bb59c6c` (después del rebase) y [corrida 49140184568](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49140184568) sobre `515fdbb` |
| Tarea 8.4: UAT en Chromium y verificación del OpenAPI de Recomendaciones | **Hecha localmente, con salvedades** (ver la fila 8.4 de la tabla de evidencias): Playwright 1.56 de la CI sin correr, 404/503 a través del Gateway, modo demo y 422 del servidor sin comprobar en el navegador |
| Tarea 9.3: revisiones técnica y QA de agentes de IA (roles `critic` y `qa` de orq-lite) sobre la cabeza del PR | **Hecha**. Primera pasada hecha sobre `4182dd3`: ambos ACCEPT WITH CONDITIONS, sin hallazgos críticos, altos ni medios, 3 + 4 LOW, todos corregidos ([registro](evidencias/2026-12-13-stage-ii-agent-review/README.md), [correcciones](evidencias/2026-12-12-stage-ii-recommendations-cache/13-review-fixes.md)). Re-revisión acotada hecha (agente de IA, rango `4182dd3..a3dc7e5`, con stack H5 en vivo): su único hallazgo fue de documentación (ubicación de la sección 11 en tasks.md), corregido; confirmado por la coordinación |
| Revisión de revisores humanos | CipollaLucas mergeó #117 el 13/12/2026 y, según el equipo, lo aprobó. GitHub no registra una review formal (tabla siguiente) |
| Evaluación offline hit-rate@5 (tarea 10.1) | **Hecha**, solo con datos sintéticos generados con reglas del mismo autor: mide si el pipeline recupera esas reglas, no la calidad con usuarios reales. 200 clientes simulados con la última compra retenida: popularidad 36,5 % [30,0 %; 43,0 %], léxico más popularidad 65,5 % [58,5 %; 72,0 %], híbrido 65,0 % [58,5 %; 71,5 %] (no se detectó diferencia entre el híbrido y el léxico en estos datos; es poco probable una diferencia mayor a unos 5 puntos). Evidencia: [10.1](evidencias/2026-12-12-stage-ii-recommendations-cache/10.1-evaluation.md) |
| Panel conversacional (D14, tarea 10.2) | Opcional: fuera de este change. Implementado en el change `stage-ii-event-chat` (rama `feat/stage-ii-event-chat`) y verificado localmente: sin modelo en el stack H5 (smoke de Etapa II con 64 comprobaciones, correlación y UAT en el navegador) y con el modelo real `gemma4:e4b` en GPU por los dos proveedores (`ollama` y `openai_compat` contra el `/v1` de Ollama), más el smoke con modelo, con el proveedor `ollama` (66 comprobaciones). El PR aparte contra `main` (#121) está aprobado y con la CI en GitHub en verde sobre `fe694d3`; falta su merge. ADR-0017 en Accepted. Ningún proveedor pago se probó y el chat en CPU no se ejecutó por el servicio. Evidencia: [README de evidencias del chat](evidencias/2026-12-13-stage-ii-event-chat/README.md) |
| Despliegue del TP con datos sintéticos | **GO** por decisión del responsable el 14/12/2026, con los límites del [ensayo](evidencias/2026-12-14-legacy-rehearsal-automated.md). |

## Revisores

GitHub no registra reviews formales en #117: registra el merge del 13/12/2026, hecho por CipollaLucas.

| Revisor | Tipo | Estado |
| --- | --- | --- |
| Lucas | Humano | Sin revisión registrada en GitHub |
| CipollaLucas | Humano | Mergeó #117 el 13/12/2026 (`1dcc948`); según el equipo, lo aprobó. Sin review formal en GitHub |
| karmanino | Humano | Sin revisión registrada en GitHub |
| Agente `critic` (orq-lite, Claude Opus 5.5) | IA, revisión técnica | Hecha (tarea 9.3). Primera pasada sobre `4182dd3`: ACCEPT WITH CONDITIONS, 3 LOW corregidos; la re-revisión acotada los verificó |
| Agente `qa` (orq-lite, Claude Opus 5.5) | IA, revisión de QA | Hecha (tarea 9.3). Primera pasada sobre `4182dd3`: ACCEPT WITH CONDITIONS, 4 LOW corregidos; la re-revisión acotada los verificó. Las latencias con Ollama se midieron con la CPU ocupada por otro proceso |

Las revisiones de agentes de IA cuentan como revisión independiente según la decisión del equipo registrada en la [bitácora](BITACORA.md), pero no reemplazan las humanas que pida la cátedra.

## Plan de reversión

La Etapa II es **aditiva**: no borra ni cambia el esquema de ningún otro servicio.

1. **Señales de Ticketing:** poner `RECOMMENDATION_SIGNALS_ENABLED` en `false` (el valor por defecto): las rutas privadas responden 404 y Recomendaciones sirve resultados solo por preferencias o por fecha, marcados como degradados. No hay cambios de esquema en Ticketing.
2. **Proveedor de embeddings:** `EMBEDDING_PROVIDER=disabled` apaga el ranking denso; el servicio sigue con los rankings léxico y de popularidad.
3. **Redis:** es opcional en ejecución; si no responde, Recomendaciones calcula cada request (`X-Recommendations-Cache: BYPASS`).
4. **Gateway:** quitar el bloque `proxy_cache` y las rutas de Recomendaciones de `gateway/three-service-preview.conf` y recrear el contenedor del Gateway (la caché vive en el contenedor, así que recrearlo también la vacía).
5. **Events:** las cabeceras de caché son solo cabeceras; revertir el commit restaura las respuestas anteriores. Los clientes que las ignoran no cambian.
6. **Servicios nuevos:** revertir el PR elimina `h5-recommendations`, `h5-recommendations-db` y `h5-redis` del Compose. La base está en tmpfs, así que no hay datos que migrar. No se borra nada en Identity, Events ni Ticketing.
7. **OpenSpec:** si el change no se aprueba no se archiva; si se revierte el archivo, `openspec validate --all --strict` debe seguir pasando.

Detalle en la sección *Rollback plan* del [proposal](../openspec/changes/archive/2026-12-13-stage-ii-recommendations-cache/proposal.md).

## Comandos de reproducción

El recorrido completo (secretos descartables, build, migraciones, seed, guion, cachés, smoke, fallos y apagado) está en la [guía de demo de Etapa II](ETAPA-II-DEMO-GUIA.md); no se repite aquí. Resumen de las pruebas automáticas de la capa nueva, desde `services/recommendations` con un virtualenv de Python 3.12 y, para los tests con PostgreSQL y Redis, `TEST_POSTGRES_URL` y `TEST_REDIS_URL` apuntando a contenedores descartables:

```bash
pip install -e '.[dev]'
ruff check .
mypy recommendations_service tests demo h5_recommendations_smoke.py
pytest -q -rs
```

Frontend, desde `frontend/`: `npx vitest run`. Apagar el stack: `docker compose -p h5-gateway-uat ... down --remove-orphans` (nunca `down -v` ni comandos sobre volúmenes de otros proyectos). Ejecutar solo contra entornos descartables.

## Interfaz funcional en Etapa II

Un cliente autenticado ve, en la vista del catálogo después de iniciar sesión, el carrusel de recomendaciones (tarjetas enfocables que se mueven con las flechas; Enter abre el detalle) y el panel de preferencias. Los propietarios y administradores no los ven ni hacen esas requests. Una respuesta 404 o 503 oculta la sección, un 401 reutiliza el mensaje de sesión vencida y `degraded` muestra un aviso corto. Los componentes se verificaron con vitest y, en la tarea 8.4, con un UAT en Chromium real (foco, teclado, ETag/304 y banner 401), hecho localmente y con las salvedades indicadas arriba.

## Limitaciones conocidas

- **Escala:** no hay índice sobre `orders.created_at` y la consulta de popularidad filtra por una ventana de 90 días: bien para la demo, un recorrido de tabla en volúmenes grandes. Recomendaciones lee hasta 500 vectores candidatos por request sin caché.
- **Exclusión de eventos ya comprados:** solo se piden y excluyen las últimas 50 compras (`PURCHASES_LIMIT = 50`). Un cliente con tickets de más de 50 eventos distintos puede recibir como recomendación uno que ya tiene. Está documentado en el design D4, en el spec `event-recommendations` (calificado: la exclusión cubre las 50 compras más recientes), en ADR-0016 y en la lista de diferidos de tasks.md, y no se cambió el código; pedir 200 (el máximo de Ticketing) manteniendo el perfil en 50 es un cambio de una línea que queda como seguimiento.
- **Cambio de proveedor y `HIT`:** la huella de la lista no incluye el estado del proveedor. Al pasar a `EMBEDDING_PROVIDER=disabled`, una lista que sea `HIT` puede seguir informando `semantic: ok` hasta 120 s (el TTL de la lista); un `MISS` informa `disabled` de inmediato.
- **Plazo global por request (límite cerrado en el hardening):** `GET /api/v1/me/recommendations` corre ahora bajo un plazo de 4 s (por debajo de los 5 s de `proxy_read_timeout`) que acota cada llamada saliente, y la llamada opcional a Ticketing deja 1 s de reserva para el catálogo, que es obligatorio ([11-hardening.md](evidencias/2026-12-12-stage-ii-recommendations-cache/11-hardening.md)). Siguen abiertos: una consulta a PostgreSQL que no termina no se acota, y el plazo no se probó a través del Gateway.
- **Proveedor compatible con OpenAI:** el almacén es `vector(768)` y el adaptador no envía `dimensions`; el proveedor debe devolver 768 dimensiones o la señal semántica queda siempre `unavailable`. El caso OpenAI nunca se ejecutó.
- **Términos de las razones en Redis:** el valor de la lista guardada en Redis incluye `reasons[].terms`, palabras derivadas del texto de preferencias (aceptado en `application/cache.py`). Son palabras que también aparecen en el texto público de los eventos; el texto completo de las preferencias nunca se guarda en Redis.
- **Listas degradadas:** nunca se cachean (cambio de spec deliberado); sin modelo, una request repetida es siempre `MISS`.
- **Pesos del ranking:** `1.0 / 0.7 / 0.3` (denso, léxico, popularidad) son valores iniciales. En la demo, el mejor vendido de otra persona aparece en el top 3 como `popular`; es una observación de calibración, no un defecto de contrato.
- **Privacidad:** el texto de preferencias no va a errores del almacén ni a claves de caché; si un rastreador de errores capturara variables locales, podría verlo (ninguno está configurado).
- **Stub no reproducible:** el proveedor de reemplazo de la corrida con 50 checks vive fuera del repositorio.
- **Menores diferidos** (verificador de contrato del Gateway evadible de algunas formas, OpenAPI de Events sin `304`, mensajes mixtos de idioma en React, entre otros): listados en el README de evidencias; ninguno rompe un escenario de las specs.

## Próximas etapas
- Etapa III: colas/backpressure, devoluciones, búsqueda multicriterio (incluye categorías de eventos), pruebas de carga y validación de arquitectura de microservicios/fallos parciales.
- Etapa II cerrada el 13/12/2026: #117 mergeado con la CI en verde y el change archivado. El chat de eventos sigue en su propio change, `stage-ii-event-chat`.
