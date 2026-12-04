# Tasks — project-bootstrap

- [x] Crear estructura base backend/frontend/infra/documentación.
- [x] Agregar endpoint raíz y health de PostgreSQL.
- [x] Preparar Docker Compose y Dockerfiles.
- [x] Agregar tests básicos y reglas de lint/types.
- [x] Preparar GitHub Actions.
- [x] Documentar flujo Git, PR, roles del equipo y bitácora.
- [x] Ejecutar `docker compose up --build` en una máquina del equipo.
- [x] Ejecutar todos los checks locales y registrar resultados (backend 2/2, Ruff y mypy OK; frontend validado, ver bitácora).
- [x] Publicar repositorio remoto, abrir PR #1 de corrección y verificar CI (3/3).
- [x] Validar el change con la CLI de OpenSpec. Evidence (2026-12-04): `skip_specs: true` added and `npx @fission-ai/openspec@2.1.1 validate project-bootstrap --strict` passes (stage-i-openspec-closure, task 2.3).
- [ ] Archivar change tras aprobar y mergear.
