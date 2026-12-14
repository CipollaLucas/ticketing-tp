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

Se verificaron aprobación y CI de las cabezas finales antes de archivar #123, #124, #125 y #126; los enlaces figuran en sus tareas archivadas. `legacy-http-audit-health` (#122) sigue activo: la CI de su cabeza final pasó, pero la revisión registrada es un comentario y no una aprobación. El change de esta entrega sigue activo hasta que su propio PR sea aprobado y pase CI.

Validación OpenSpec 2.1.1 estricta: **32 aprobados, 0 fallidos**. Validación de archivados: **33 aprobados, 0 fallidos**. La comprobación de enlaces locales de los documentos modificados y los changes archivados revisó **142 enlaces, 0 rotos**. `git diff --check` terminó sin errores.
