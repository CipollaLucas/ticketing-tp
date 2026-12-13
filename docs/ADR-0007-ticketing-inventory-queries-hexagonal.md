# ADR-0007 — Hexagonal configuration and query side of Ticketing

Status: Proposed implementation pending CI.

**Status update (2026-12-04, stage-i-openspec-closure):** implemented: merged in [#36](https://github.com/CipollaLucas/ticketing-tp/pull/36) on 2026-11-24 with CI 4/4 green.

Inventory configuration uses an application use case and InventoryPort. SQLAlchemyInventoryAdapter retains the database row lock on the owning Event, authorization rechecks, PostgreSQL constraints, and transaction commit/rollback. Inventory reads use immutable views independent of ORM models. Orders and tickets use a TicketQueriesPort with SQLAlchemyTicketQueries as an outbound adapter.

Together with ADR-0006 (purchase), this moves Ticketing API operations through application ports. Authorization still relies on shared in-process Identity/Events entities. **This is not yet three microservices**: the next increments must isolate databases, APIs, service-to-service identity/state communication, and verify race safety.

Preserve all existing external API paths and use the current PostgreSQL regression suite as the validation gate.
