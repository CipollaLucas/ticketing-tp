# Ensayo automatizado de migración — 14/12/2026

**Actualización posterior:** el responsable autorizó GO para el despliegue del TP con datos sintéticos. Las expresiones de este registro sobre ausencia de autorización reflejan el momento en que se ejecutó el ensayo; sus límites técnicos siguen vigentes. Ver [decisión actual](../H5-TECHNICAL-ACCEPTANCE-DECISION.md).

**Resultado: GO para el ensayo académico descartable. No autoriza corte productivo.** Se ejecutó `bash scripts/legacy_rehearsal/run.sh` desde el change del PR #123 sobre `main` `cbaef63`. El script construye imágenes propias y crea cinco contenedores PostgreSQL con almacenamiento temporal, una red privada y servicios aislados, sin publicar puertos. Usa datos y credenciales sintéticas, y elimina sus contenedores y red al terminar.

Resultado real de la última ejecución, exit 0:

```text
PASS synthetic fixture
PASS source-api writer unreachable
PASS source frozen, snapshot 416f117929c4b561b6847eae9ac45ba42e3a87ea10afdfaa46c00b7a73fdeec0 restored
PASS first target committed; migration process exits before remaining targets
PASS interrupted migration resumed, repeated; sessions invalidated
PASS HTTP numbered and general purchase and idempotent replay
PASS ticketing-api writer unreachable
PASS target purchase writer stopped before reconciliation
PASS discrepancy rejected without writes to restored Legacy
PASS purchase reconciled into restored copy twice; stock and seat preserved
PASS Legacy replay, ticket ownership and sold-seat protection
PASS disposable rehearsal completed; not production authorization
```

El origen contiene tres roles, una sesión, evento publicado, zona general, zona numerada, asiento y una compra previa. El ejercicio detiene la aplicación fuente antes del respaldo y comprueba que ya no acepta conexiones. Restaura el respaldo en una quinta base, copia desde esa restauración hacia Identity, Events y Ticketing, interrumpe **entre** transacciones de servicios y repite la operación. No copia las sesiones: los usuarios deben volver a iniciar sesión. Las comprobaciones de copia rechazan registros extra o diferencias en las columnas compartidas.

Después inicia los tres servicios, crea por HTTP una compra con entrada general y asiento numerado, y verifica su replay. Detiene Ticketing, comprueba que dejó de aceptar conexiones y prueba que una diferencia deliberada de stock se rechaza sin escribir en la copia restaurada. Reconciliando sobre esa copia conserva la orden, tickets, asiento y stock; comparar nuevamente todas las columnas compartidas de las tablas comerciales no detecta diferencias. Legacy reiniciado sobre la copia restaurada responde al mismo pedido como replay, devuelve los tickets al cliente y rechaza vender otra vez el asiento.

Una prueba con Docker simulado devolviendo código 42 confirmó que el script conserva ese código de fallo tras la limpieza. Además: cuatro tests unitarios pasaron, `ruff check .` pasó y `bash -n scripts/legacy_rehearsal/run.sh` pasó. Una ejecución anterior falló en macOS por expansión de un array vacío en bash; se corrigió y las ejecuciones posteriores finalizaron con exit 0.

## Límites

La detención del proceso de aplicación solo congela los escritores creados para este ensayo; no demuestra bloqueo de conexiones SQL externas ni coordinación operacional de un despliegue real. La interrupción fue entre transacciones, no una caída durante un commit. No se ejercitaron Gateway, navegador, datos reales, carga concurrente durante el corte, todos los estados o un despliegue persistente. El respaldo es sintético y se elimina al finalizar. El prototipo no es una herramienta validada para producción. Falta revisión del PR y CI; el ensayo no sustituye una decisión separada de corte productivo.
