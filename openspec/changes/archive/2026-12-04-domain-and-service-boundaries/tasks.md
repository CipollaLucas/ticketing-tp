# Tasks — issue #4

- [x] Delimitar change documental independiente de event-management.
- [x] Definir entidades, cardinalidades y ciclos de vida en docs/DOMINIO.md.
- [x] Diferenciar inventario numerado/general y documentar no doble venta.
- [x] Documentar atomicidad, idempotencia, reintentos y devoluciones.
- [x] Registrar ADR-0002 con alternativas y límites sync/async sin infraestructura nueva.
- [x] Escribir specs verificables y matriz de pruebas futuras.
- [x] Validar OpenSpec estricto y registrar evidencia real.
- [x] Publicar rama y abrir PR vinculado al issue #4 cuando haya acceso. Evidence: [#8](https://github.com/CipollaLucas/ticketing-tp/pull/8), merged 2026-11-23.
- [x] Obtener revisión cruzada y verificar CI. Evidence: [cross review on #8](https://github.com/CipollaLucas/ticketing-tp/pull/8#pullrequestreview-6029367520) by a non-author (2026-11-23); CI 3/3 green (backend, frontend, docker).
- [x] Archivar en PR posterior a aceptación; no archivar ahora. Evidence: accepted through the cross review on [#8](https://github.com/CipollaLucas/ticketing-tp/pull/8); archived on 2026-12-04 via stage-i-openspec-closure ([#110](https://github.com/CipollaLucas/ticketing-tp/pull/110)); the archive reaches `main` only when that PR is approved and merged.

- [x] Corregir devolución conforme al enunciado: solicitud del cliente y decisión administrativa; sin liberación anticipada de inventario. Validar escenarios de propuesta, aprobación, rechazo y concurrencia.
