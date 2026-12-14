## Decisions

Exercise the existing Legacy use case and SQLAlchemy adapter on separate database connections. Observe the actual blocker PID through PostgreSQL to order competing operations. Hold an event row to pause a purchase after its user lock, then queue a role update. For rollback, flush a stock write in the purchase transaction before authorization and inspect the same session after denial, before closing it. Record both implemented authority models and the remaining cross-service ordering limitation in ADR-0014.
