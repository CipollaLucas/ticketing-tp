"""Signals count tickets with status 'valid' only (Stage III will add other statuses)."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from sqlalchemy import CheckConstraint, MetaData, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from ticketing_service.persistence import Base, OrderItemRow, OrderRow, TicketRow, ZoneRow
from ticketing_service.purchase_signals_persistence import SqlAlchemyPurchaseSignals


def relaxed_engine():
    """Schema copy without the single-status CHECK so a non-valid ticket can be stored."""
    metadata = MetaData()
    for table in Base.metadata.sorted_tables:
        table.to_metadata(metadata)
    tickets = metadata.tables["tickets"]
    for constraint in list(tickets.constraints):
        if isinstance(constraint, CheckConstraint) and constraint.name == "valid_ticket_status":
            tickets.constraints.discard(constraint)
    db_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata.create_all(db_engine)
    return db_engine


def test_only_valid_tickets_are_counted():
    db_engine = relaxed_engine()
    customer, event, zone, order, item = (uuid4() for _ in range(5))
    when = datetime.now(UTC) - timedelta(days=1)
    with Session(db_engine) as db:
        db.add(
            ZoneRow(
                id=zone,
                event_id=event,
                name="General",
                mode="general",
                price_minor=1,
                currency="ARS",
                capacity=10,
                available=7,
            )
        )
        db.add(
            OrderRow(
                id=order,
                customer_id=customer,
                event_id=event,
                idempotency_key="k",
                request_hash="0" * 64,
                total_minor=3,
                currency="ARS",
                status="confirmed",
                created_at=when,
            )
        )
        db.flush()
        db.add(
            OrderItemRow(
                id=item,
                order_id=order,
                zone_id=zone,
                quantity=3,
                unit_price_minor=1,
                subtotal_minor=3,
            )
        )
        db.flush()
        for status in ("valid", "valid", "refunded"):
            db.add(TicketRow(id=uuid4(), order_item_id=item, zone_id=zone, status=status))
        db.commit()
        port = SqlAlchemyPurchaseSignals(db)
        assert [(p.event_id, p.tickets) for p in port.customer_purchases(customer, 50)] == [
            (event, 2)
        ]
        since = datetime.now(UTC) - timedelta(days=90)
        assert [(p.event_id, p.tickets) for p in port.popularity(since, 500)] == [(event, 2)]
    db_engine.dispose()
