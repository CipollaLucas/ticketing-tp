# Tasks — Issue #16

- [x] Revisar mockups HTML del Issue #3 y frontend React existente.
- [x] Implementar catálogo React y navegación por vistas.
- [x] Implementar detalle, acceso, checkout y vistas cliente/organizador/admin demostrativas.
- [x] Aplicar CSS responsive, etiquetas y avisos de datos ficticios.
- [x] Añadir tests de renderizado y estados de catálogo.
- [x] Ejecutar en CI lint, typecheck, tests, build y Docker; registrar resultados. Evidence: CI green on [#17](https://github.com/CipollaLucas/ticketing-tp/pull/17): `frontend` job (`npm run lint`, `npx tsc --noEmit`, `npm test`, `npm run build`) and `docker` job; merged 2026-11-23. Recorded here on 2026-12-04.
- [x] Ejecutar revisión visual manual en desktop y móvil. Evidence: re-run on 2026-12-04 against the current `main` frontend at desktop and mobile widths, [docs/evidencias/2026-12-04-stage-i-visual-check](https://github.com/CipollaLucas/ticketing-tp/tree/main/docs/evidencias/2026-12-04-stage-i-visual-check). The original 2026-11-23 review was not recorded.
- [x] Abrir y revisar PR de integración; archivar change luego de aceptación. Evidence: [#17](https://github.com/CipollaLucas/ticketing-tp/pull/17) merged with green CI, with no GitHub review recorded; the UI was accepted in the Stage I acceptance record ([docs/ENTREGA-ETAPA-I.md](https://github.com/CipollaLucas/ticketing-tp/blob/main/docs/ENTREGA-ETAPA-I.md)); archived on 2026-12-04 via stage-i-openspec-closure ([#110](https://github.com/CipollaLucas/ticketing-tp/pull/110)); the archive reaches `main` only when that PR is approved and merged.
