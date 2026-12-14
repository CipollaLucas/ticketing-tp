# ticket-inventory Specification

## Purpose

Lets event owners configure general-admission zones with capacity and numbered zones with seats, and exposes accurate availability once an event is published.

## Requirements

### Requirement: Configuración autorizada de inventario
El sistema SHALL permitir crear zonas únicamente al owner del evento o administrador,
en borrador futuro, con precio entero no negativo y moneda ISO soportada.
#### Scenario: Propietario configura zona general
- **WHEN** el owner crea una zona general con capacity 2, price_minor 1500 y ARS
- **THEN** persiste capacity=available=2 y responde 201
#### Scenario: Usuario sin propiedad
- **WHEN** otro owner intenta configurar la zona
- **THEN** responde 403 sin mutación

### Requirement: Modalidades y constraints
El sistema SHALL impedir cupos inválidos, asientos en zona general y duplicados.
#### Scenario: Numerada con etiquetas repetidas
- **WHEN** el payload repite una etiqueta en una zona numerada
- **THEN** responde 422 y no persiste zona ni asientos
#### Scenario: Creación concurrente
- **WHEN** dos requests PostgreSQL crean el mismo nombre de zona en un evento
- **THEN** una confirma y otra obtiene 409, sin filas parciales

### Requirement: Publicación y disponibilidad
El sistema SHALL conservar publicación independiente del inventario y exponer
inventario público solo para eventos publicados.
#### Scenario: Evento publicado sin zonas
- **WHEN** se consulta inventario de un evento publicado sin zonas
- **THEN** responde 200 con lista vacía sin prometer disponibilidad
#### Scenario: Consulta de borrador
- **WHEN** un visitante consulta inventario de un borrador
- **THEN** responde 404

### Requirement: Atomic zone configuration port

Ticketing SHALL validate zone creation in a framework-independent use case and persist the zone and its seats through a single atomic operation that locks the event sale gate.

#### Scenario: A draft owner creates a zone

- **GIVEN** Events verifies draft ownership and the sale gate is absent or closed
- **WHEN** the owner submits a valid zone
- **THEN** Ticketing commits the zone and seats together and returns the existing creation response.

#### Scenario: Publication opens the gate first

- **GIVEN** a concurrent publication holds the gate row lock
- **WHEN** it commits the open state before the zone writer obtains the lock
- **THEN** Ticketing returns the existing conflict response and writes no inventory.
