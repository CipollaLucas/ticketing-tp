# Tasks — Issue #19

- [x] Leer contrato de API real de eventos del PR #18 y frontend PR #17.
- [x] Implementar cliente de API de lectura pública, paginación y detalle.
- [x] Conservar modo de demostración explícito y evitar compras/precios en modo real.
- [x] Implementar loading/empty/error y detalles 404.
- [x] Configurar proxy Vite para Docker/local.
- [x] Añadir pruebas de contratos, HTTP fallido y fechas.
- [x] Ejecutar CI y `openspec validate frontend-live-catalog --strict`. Evidence: CI green on [#20](https://github.com/CipollaLucas/ticketing-tp/pull/20) (3/3) and on [#26](https://github.com/CipollaLucas/ticketing-tp/pull/26) (4/4), which integrated it on 2026-11-24. Strict validation is recorded as valid in [docs/ENTREGA-ETAPA-I.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/ENTREGA-ETAPA-I.md) and was re-run with 2.1.1 on 2026-12-04 (pass).
- [x] Verificar visualmente catálogo vacío y con al menos un evento publicado de prueba. Evidence: visual check on 2026-12-04 at desktop and mobile widths, with one published event and with an empty catalog (stubbed API response), [docs/evidencias/2026-12-04-stage-i-visual-check](https://github.com/CipollaLucas/ticketing-tp/tree/main/docs/evidencias/2026-12-04-stage-i-visual-check).
- [ ] Revisar PR y documentar evidencia; archivar al aceptar.
