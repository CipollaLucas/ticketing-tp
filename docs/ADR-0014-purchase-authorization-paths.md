# ADR-0014 — Purchase authorization in Legacy and Ticketing

Status: Accepted as a record of the implemented Stage I paths.

## Context

[ADR-0011](ADR-0011-identity-revocation-ordering.md) asks how a role revocation is ordered against a purchase. Legacy and the extracted Ticketing service answer this question differently.

## Decision

Legacy uses option C. The [purchase use case](../backend/app/ticketing_core/application/purchase_tickets.py) asks the [SQLAlchemy unit of work](../backend/app/ticketing_core/adapters/outbound/sqlalchemy_purchase.py) to lock the local customer row with `SELECT ... FOR UPDATE` and check its current role before looking up an idempotency key. If a demotion commits first, a new purchase or replay fails with 403. If a purchase obtains the lock first, a concurrent update waits until that transaction ends. Authorization, inventory, order and ticket writes share the transaction and a denial rolls it back. This ordering applies to changes of the local role.

The extracted [Ticketing purchase endpoint](../services/ticketing/ticketing_service/purchase_http.py) asks [Identity](../services/ticketing/ticketing_service/purchase_admission.py) to authenticate the bearer and confirm the customer role before it opens the local transaction for replay or allocation. An invalid bearer yields 401, a disallowed role yields 403 and unavailable introspection yields 503. A new purchase also checks the public event before allocation.

## Consequences

After successful introspection, a role or session revocation can commit at Identity before Ticketing commits the order. This resembles option B, but the implementation provides no measured upper bound for this interval. An HTTP timeout bounds an individual remote call and cannot bound the subsequent local transaction. Immediate cross-service revocation and production cutover remain separate decisions. The PostgreSQL contract tests exercise ordering within Legacy.
