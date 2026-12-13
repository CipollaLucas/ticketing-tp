"""PurchaseSignalsPort adapter on real PostgreSQL: two customers, several events, a time window."""

import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

from alembic import command
from ticketing_service.application import CustomerPurchase, EventPopularity
from ticketing_service.main import app
from ticketing_service.persistence import OrderItemRow, OrderRow, TicketRow, ZoneRow
from ticketing_service.purchase_signals_persistence import SqlAlchemyPurchaseSignals
from ticketing_service.recommendation_signals_http import purchase_signals
from ticketing_service.settings import settings

DB_URL = os.getenv("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="Disposable PostgreSQL not configured")


@pytest.fixture(scope="module")
def engine():
    assert DB_URL is not None
    command.upgrade(Config("alembic.ini"), "head")
    db_engine = create_engine(DB_URL)
    yield db_engine
    db_engine.dispose()


def add_order(db: Session, customer: UUID, event: UUID, zone: UUID, tickets: int, when: datetime):
    order_id, item_id = uuid4(), uuid4()
    db.add(
        OrderRow(
            id=order_id,
            customer_id=customer,
            event_id=event,
            idempotency_key=str(uuid4()),
            request_hash="0" * 64,
            total_minor=1000 * tickets,
            currency="ARS",
            status="confirmed",
            created_at=when,
        )
    )
    db.flush()
    db.add(
        OrderItemRow(
            id=item_id,
            order_id=order_id,
            zone_id=zone,
            quantity=tickets,
            unit_price_minor=1000,
            subtotal_minor=1000 * tickets,
        )
    )
    db.flush()
    for _ in range(tickets):
        db.add(TicketRow(id=uuid4(), order_item_id=item_id, zone_id=zone, status="valid"))
    db.flush()


ERA = datetime(2500, 1, 1, tzinfo=UTC)


def purge_era(db: Session) -> None:
    """Remove this module's rows. Orders live in year 2500, far from every other test's rows."""
    orders = select(OrderRow.id).where(OrderRow.created_at >= ERA - timedelta(days=1000))
    items = select(OrderItemRow.id).where(OrderItemRow.order_id.in_(orders))
    db.execute(delete(TicketRow).where(TicketRow.order_item_id.in_(items)))
    db.execute(delete(OrderItemRow).where(OrderItemRow.order_id.in_(orders)))
    db.execute(delete(OrderRow).where(OrderRow.id.in_(orders)))


@pytest.fixture
def world(engine):
    """Orders carry year-2500 timestamps, so the window never reaches other tests' rows."""
    now = ERA
    with Session(engine) as db:
        purge_era(db)
        db.commit()
    ann, ben, nobody = uuid4(), uuid4(), uuid4()
    e1, e2, e3, e4 = uuid4(), uuid4(), uuid4(), uuid4()
    zones = {e: uuid4() for e in (e1, e2, e3, e4)}
    with Session(engine) as db:
        for event, zone in zones.items():
            db.add(
                ZoneRow(
                    id=zone,
                    event_id=event,
                    name="General",
                    mode="general",
                    price_minor=1000,
                    currency="ARS",
                    capacity=1000,
                    available=1000,
                )
            )
        db.flush()
        # Ann: 2 tickets for e1 (two orders), 1 for e2 last month, 3 for e3 long ago.
        add_order(db, ann, e1, zones[e1], 1, now - timedelta(days=3))
        add_order(db, ann, e1, zones[e1], 1, now - timedelta(days=1))
        add_order(db, ann, e2, zones[e2], 1, now - timedelta(days=30))
        add_order(db, ann, e3, zones[e3], 3, now - timedelta(days=100))
        # Ben: 4 tickets for e1 two days ago, 5 for e2 outside any 90 day window.
        add_order(db, ben, e1, zones[e1], 4, now - timedelta(days=2))
        add_order(db, ben, e2, zones[e2], 5, now - timedelta(days=200))
        db.commit()
    try:
        yield engine, now, ann, ben, nobody, (e1, e2, e3, e4)
    finally:
        with Session(engine) as db:
            purge_era(db)
            db.execute(delete(ZoneRow).where(ZoneRow.id.in_(list(zones.values()))))
            db.commit()


def test_customer_purchases_count_tickets_newest_first(world):
    engine, now, ann, ben, _, (e1, e2, e3, _) = world
    with Session(engine) as db:
        port = SqlAlchemyPurchaseSignals(db)
        assert port.customer_purchases(ann, 50) == [
            CustomerPurchase(e1, 2, now - timedelta(days=1)),
            CustomerPurchase(e2, 1, now - timedelta(days=30)),
            CustomerPurchase(e3, 3, now - timedelta(days=100)),
        ]
        assert port.customer_purchases(ben, 50) == [
            CustomerPurchase(e1, 4, now - timedelta(days=2)),
            CustomerPurchase(e2, 5, now - timedelta(days=200)),
        ]


def test_customer_purchases_limit_and_unknown_customer(world):
    engine, _, ann, _, nobody, (e1, e2, *_) = world
    with Session(engine) as db:
        port = SqlAlchemyPurchaseSignals(db)
        assert [p.event_id for p in port.customer_purchases(ann, 2)] == [e1, e2]
        assert port.customer_purchases(nobody, 50) == []


def test_popularity_counts_only_orders_inside_the_window_most_sold_first(world):
    engine, now, _, _, _, (e1, e2, e3, _) = world
    with Session(engine) as db:
        port = SqlAlchemyPurchaseSignals(db)
        window = port.popularity(now - timedelta(days=90), 500)
        # e1: 1 + 1 + 4 = 6; e2: only Ann's 30 day old ticket; e3 and e4 have none inside.
        assert window == [EventPopularity(e1, 6), EventPopularity(e2, 1)]
        # A wider window adds Ben's 5 old tickets: e1 and e2 tie at 6, broken by event id.
        wide = port.popularity(now - timedelta(days=400), 500)
        first, second = sorted([e1, e2])
        assert wide == [
            EventPopularity(first, 6),
            EventPopularity(second, 6),
            EventPopularity(e3, 3),
        ]
        assert port.popularity(now - timedelta(days=90), 1) == [EventPopularity(e1, 6)]


def test_routes_serve_real_postgres_rows_end_to_end(world, monkeypatch):
    engine, _, ann, _, _, (e1, e2, e3, _) = world
    token = "test-only-recommendations-signals-secret-123456"
    monkeypatch.setattr(settings, "recommendation_signals_enabled", True)
    monkeypatch.setattr(settings, "recommendations_internal_token", token)

    def real_port():
        with Session(engine) as db:
            yield SqlAlchemyPurchaseSignals(db)

    app.dependency_overrides[purchase_signals] = real_port
    headers = {"X-Internal-Service-Token": token}
    try:
        with TestClient(app) as client:
            response = client.get(
                f"/api/v1/internal/recommendation-signals/customers/{ann}/purchases",
                headers=headers,
            )
            assert response.status_code == 200, response.text
            assert response.headers["cache-control"] == "no-store"
            assert [(row["event_id"], row["tickets"]) for row in response.json()] == [
                (str(e1), 2),
                (str(e2), 1),
                (str(e3), 3),
            ]
            assert all(
                set(row) == {"event_id", "tickets", "last_purchased_at"} for row in response.json()
            )
    finally:
        app.dependency_overrides.clear()
