"""Critic repro: an event the customer holds tickets for can be recommended once the customer
holds tickets for more than 50 distinct events (PURCHASES_LIMIT), because only the newest 50
purchased events are fetched and excluded.

Run: python repro_purchase_limit.py <snapshot>/services/recommendations
Uses the repository's own test fakes; the only change is a Ticketing fake that honours `limit`
newest-first, as the real SQL does (purchase_signals_persistence.py: ORDER BY max(created_at) DESC LIMIT :limit).
"""
import sys
from pathlib import Path

service = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(service), str(service / "tests")]

from fakes import (  # noqa: E402
    CUSTOMER, REQUEST_ID, TOKEN, FakeCache, FakeCatalog, FakeClock, FakeEmbeddingStore,
    FakeIdentity, FakePreferences, FakeSignals, make_event, purchase,
)
from recommendations_service.adapters.embedding import DisabledEmbedding  # noqa: E402
from recommendations_service.application.ports import PurchasesResult  # noqa: E402
from recommendations_service.application.recommend import RecommendForCustomer  # noqa: E402


class TicketingLikeSignals(FakeSignals):
    """Like the real route: newest purchase first, at most `limit` events."""

    def customer_purchases(self, customer_id, request_id, limit=50):
        result = super().customer_purchases(customer_id, request_id, limit)
        if result.outcome != "ok":
            return result
        newest = sorted(result.purchases, key=lambda p: (-p.last_purchased_at.timestamp(), p.event_id))
        return PurchasesResult("ok", tuple(newest[:limit]))


clock = FakeClock()
# 51 upcoming events the customer bought; event 1 was bought first (oldest purchase).
owned = [make_event(n, f"Concierto {n}", days=20 + n) for n in range(1, 52)]
others = [make_event(100 + n, f"Otro evento {n}", days=30 + n) for n in range(1, 4)]
catalog = FakeCatalog([*owned, *others])
signals = TicketingLikeSignals()
signals.purchases[CUSTOMER] = [purchase(e, days_ago=200 - n) for n, e in enumerate(owned)]
signals.sales = {e.id: 1 for e in [*owned, *others]}
use_case = RecommendForCustomer(
    identity=FakeIdentity(), catalog=catalog, signals=signals,
    preferences=FakePreferences(clock), embeddings=DisabledEmbedding(),
    embedding_store=FakeEmbeddingStore(), cache=FakeCache(clock), model="m", clock=clock,
)
result = use_case(TOKEN, REQUEST_ID, 20)
owned_ids = {e.id for e in owned}
leaked = [i.event.name for i in result.items if i.event.id in owned_ids]
print("outcome:", result.outcome, "history signal:", result.signals.history, "items:", len(result.items))
print("limit asked of Ticketing:", signals.purchase_calls[-1][2])
print("recommended events the customer already holds tickets for:", leaked)
print("VIOLATION" if leaked else "OK")
