# ticket-purchasing Specification

## Purpose

Lets authenticated customers buy tickets through an idempotent, atomic purchase that never oversells and respects event ownership and publication state.

## Requirements

### Requirement: Compra idempotente autenticada
El sistema SHALL aceptar compras solo de clientes autenticados con Idempotency-Key,
calcular precios desde inventario y preservar respuesta para reintentos equivalentes.
#### Scenario: Replay
- **WHEN** el mismo cliente repite key y payload canónico
- **THEN** obtiene la misma orden sin volver a descontar ni emitir
#### Scenario: Colisión
- **WHEN** el mismo cliente usa la key con otro payload
- **THEN** obtiene 409 sin mutaciones

### Requirement: Emisión atómica sin overselling
El sistema SHALL confirmar inventario, orden y todos sus tickets en una transacción
PostgreSQL, únicamente para evento publicado futuro y zonas con misma moneda.
#### Scenario: Última localidad concurrente
- **WHEN** dos clientes compran simultáneamente el último asiento o cupo
- **THEN** exactamente una orden confirma y la otra recibe 409
#### Scenario: Fallo de emisión
- **WHEN** falla una escritura tras descontar stock
- **THEN** no persiste orden, ticket, clave ni descuento y el retry puede comprar

### Requirement: Propiedad y estado de evento
El sistema SHALL restringir órdenes/tickets a su propietario o administrador y
conservar publicado un evento con ventas.
#### Scenario: Orden ajena
- **WHEN** otro cliente consulta una orden existente
- **THEN** recibe 403 y no ve tickets
#### Scenario: Despublicación tras venta
- **WHEN** el owner intenta despublicar un evento con orden confirmada
- **THEN** recibe 409 y el evento sigue publicado

### Requirement: Legacy role changes and purchases serialize on the customer row
The Legacy purchase transaction SHALL lock the local customer row and verify its role before accepting a new purchase or replay, and SHALL roll back its transaction on denial.

#### Scenario: Role change acquires the lock first
- **WHEN** a customer is demoted while a purchase waits on that row
- **THEN** the purchase returns a forbidden error and stock, orders and tickets are unchanged

#### Scenario: Purchase acquires the lock first
- **WHEN** a concurrent role change attempts to update the locked customer row
- **THEN** the purchase can complete and its order is committed before the role change proceeds

#### Scenario: Replay after a role change
- **WHEN** a former customer replays an existing key
- **THEN** the replay is denied and restoring the role permits replay without duplicate effects

#### Scenario: Denial with a prior write
- **WHEN** the transaction has written inventory before a role check denies admission
- **THEN** the failed purchase rolls back that write before returning control
