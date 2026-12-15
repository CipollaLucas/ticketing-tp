# Verificación de la entrega de Etapa II — 14/12/2026

Base: `main` `79f0669d31c3091524534cf29d93a7fd2b13356a`. La [CI de main 49370139455](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49370139455) terminó en verde. Este registro no atribuye esa corrida a los cambios posteriores de este PR.

## Demo descartable en macOS

Se levantaron los tres overlays H3/H4/H5 del repositorio con Docker Compose v2.40.3 en el proyecto aislado `etapa2-entrega-check`, secretos sintéticos generados en memoria y `H5_CHAT_RATE_LIMIT=5`. Se construyeron las imágenes, se migraron las bases, se sembraron las identidades iniciales y se iniciaron Identity, Events, Ticketing, Recomendaciones, Redis y Gateway. El proyecto se bajó al terminar con `docker compose down`, sin borrar volúmenes ni usar `--remove-orphans`.

- El smoke de H5 pasó sus ocho comprobaciones, incluyendo roles, publicación, compra y replay.
- El seed de Etapa II informó 7 usuarios, 3 organizadores, 24 eventos y 10 compras; su repetición indicó que ya existían y no duplicó datos.
- El smoke de Etapa II terminó con `PASS: all 64 Stage II recommendation, cache and chat checks` y código 0. El catálogo anónimo pasó de MISS a HIT y la lectura autorizada fue BYPASS.
- El proveedor de embeddings y el chat estaban deshabilitados: `H5_RECOMMENDATIONS_HIT_OBSERVED=false`. No se verificó un HIT de la lista personalizada ni un modelo real en esta ejecución.
- No se ejecutaron en esta pasada la guía completa, Chromium, la inyección de fallos ni las opciones de Ollama. La evidencia previa de esos recorridos permanece en los archivos existentes.
- El bloque de cinco secretos de la guía se ejecutó dos veces en un directorio temporal, sin imprimir valores: creó las variables una sola vez y el archivo quedó con permisos 600. `df -h .` devolvió el espacio del volumen del proyecto en esta Mac.

## OpenSpec

Se verificaron aprobación y CI de las cabezas finales antes de archivar #123, #124, #125 y #126; los enlaces figuran en sus tareas archivadas. `legacy-http-audit-health` (#122) sigue activo: la CI de su cabeza final pasó, pero la revisión registrada es un comentario y no una aprobación. La [bitácora](../BITACORA.md#cierre-openspec-de-la-entrega-de-etapa-ii) registra el archivo posmerge de esos cuatro changes. El [change de entrega](../../openspec/changes/archive/2026-12-14-etapa-ii-entrega/tasks.md) se archivó en el último commit del PR #127 tras la [aprobación](https://github.com/CipollaLucas/ticketing-tp/pull/127#pullrequestreview-6341871224) y la [CI del commit de implementación](https://github.com/CipollaLucas/ticketing-tp/actions/runs/49422999344) con 13 jobs exitosos. El merge requiere verificar la CI del commit de archivo.

Validación OpenSpec 2.1.1 estricta: **32 aprobados, 0 fallidos**. Validación de archivados: **33 aprobados, 0 fallidos**. La comprobación de enlaces locales de los documentos modificados y los changes archivados revisó **142 enlaces, 0 rotos**. `git diff --check` terminó sin errores.

## Verificación de las correcciones de revisión

Los cambios responden a los cinco comentarios de la [revisión del PR #127](https://github.com/CipollaLucas/ticketing-tp/pull/127#pullrequestreview-6341309514).

- Bash y Zsh generaron cinco secretos sintéticos sin duplicados y dejaron el archivo temporal con permisos 600. La nueva comprobación aceptó los valores generados y rechazó una contraseña de Identity de 12 caracteres antes del build, sin imprimirla.
- Con `pipefail`, ambas shells devolvieron código 17 al simular ese fallo de Compose en el pipeline del smoke.
- La reproducción aislada del ranking con los datos del seed, la compra de `7.2 y la preferencia de `7.3 devolvió primero `jazz-cuarteto`. Los cinco resultados incluyeron `matches_preferences`.
- Compose v2.34.0 validó la configuración base y la del volumen propio de Ollama, con y sin el overlay NVIDIA. Se comprobó el orden de los comandos de arranque, descarga, reindexado y vuelta a la configuración base con operaciones de Docker simuladas. El entorno bloqueó el acceso al daemon local. El arranque, la descarga y el smoke con el volumen nuevo quedaron sin ejecutar.
- OpenSpec 2.3.0 validó 32 elementos en modo estricto y 33 changes archivados. `git diff --check` terminó sin errores.
