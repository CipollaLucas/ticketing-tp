"""PostgreSQL contract for role changes and Legacy purchases."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from queue import Queue
from time import monotonic, sleep

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session
from test_postgres import postgres_engine as postgres_engine  # noqa: PLC0414

from app.database import Base
from app.models import Event, Order, Role, Ticket, User, Zone
from app.ticketing_core.adapters.outbound.sqlalchemy_purchase import SqlAlchemyPurchaseUnitOfWork
from app.ticketing_core.application.ports import PurchaseError
from app.ticketing_core.application.purchase_tickets import purchase_tickets
from app.ticketing_core.domain.purchase import PurchaseIntent, TicketSelection


def setup_purchase(engine):
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        customer = User(
            username="authority_buyer", display_name="Buyer",
            password_hash="unused", role=Role.CUSTOMER.value,
        )
        owner = User(
            username="authority_owner", display_name="Owner",
            password_hash="unused", role=Role.EVENT_OWNER.value,
        )
        db.add_all([customer, owner])
        db.flush()
        start = datetime.now(UTC) + timedelta(days=5)
        event = Event(
            owner_id=owner.id, name="Authority Test", description="Test event",
            venue="Venue", start_at=start, end_at=start + timedelta(hours=2),
            status="published",
        )
        db.add(event)
        db.flush()
        zone = Zone(
            event_id=event.id, name="General", mode="general",
            price_minor=500, currency="ARS", capacity=2, available=2,
        )
        db.add(zone)
        db.flush()
        customer_id, zone_id, event_id = customer.id, zone.id, event.id
        db.commit()
    intent = PurchaseIntent(
        event_id=event_id,
        items=(TicketSelection(zone_id, 1, ()),),
    )
    return customer_id, zone_id, intent


def run_purchase(engine, customer_id, intent, key, pids=None):
    with Session(engine) as db:
        if pids is not None:
            pids.put(db.scalar(text("SELECT pg_backend_pid()")))
        return purchase_tickets(intent, customer_id, key, SqlAlchemyPurchaseUnitOfWork(db))


def assert_waiting_on(engine, waiter_pid, blocker_pid):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        with engine.connect() as observer:
            waiting = observer.scalar(text(
                "SELECT EXISTS (SELECT 1 FROM pg_stat_activity "
                "WHERE pid = :waiter AND wait_event_type = 'Lock' "
                "AND :blocker = ANY(pg_blocking_pids(pid)))"
            ), {"waiter": waiter_pid, "blocker": blocker_pid})
        if waiting:
            return
        sleep(0.02)
    pytest.fail(f"Backend {waiter_pid} did not wait on {blocker_pid}")


def test_revoke_before_acquiring_customer_lock_blocks_purchase(postgres_engine):
    customer_id, zone_id, intent = setup_purchase(postgres_engine)
    pids = Queue()

    with ThreadPoolExecutor(max_workers=1) as pool, Session(postgres_engine) as revoker:
        blocker = revoker.scalar(text("SELECT pg_backend_pid()"))
        user = revoker.scalar(select(User).where(User.id == customer_id).with_for_update())
        future = pool.submit(run_purchase, postgres_engine, customer_id, intent, "same-key", pids)
        try:
            assert_waiting_on(postgres_engine, pids.get(timeout=5), blocker)
            user.role = Role.EVENT_OWNER.value
            revoker.commit()
            with pytest.raises(PurchaseError) as denied:
                future.result(timeout=5)
            assert denied.value.status == 403
        finally:
            revoker.rollback()

    with Session(postgres_engine) as db:
        assert db.scalar(select(func.count()).select_from(Order)) == 0
        assert db.scalar(select(func.count()).select_from(Ticket)) == 0
        assert db.get(Zone, zone_id).available == 2
        # Restoring role is an explicit new transaction. A rejected key is reusable.
        db.get(User, customer_id).role = Role.CUSTOMER.value
        db.commit()
    first = run_purchase(postgres_engine, customer_id, intent, "same-key")
    assert first.replayed is False
    replay = run_purchase(postgres_engine, customer_id, intent, "same-key")
    assert replay.replayed is True
    assert replay.order.id == first.order.id
    with Session(postgres_engine) as db:
        assert db.scalar(select(func.count()).select_from(Order)) == 1
        assert db.scalar(select(func.count()).select_from(Ticket)) == 1
        assert db.get(Zone, zone_id).available == 1


def test_role_revocation_denies_even_an_idempotent_replay(postgres_engine):
    customer_id, zone_id, intent = setup_purchase(postgres_engine)
    first = run_purchase(postgres_engine, customer_id, intent, "replay-key")
    assert first.replayed is False
    with Session(postgres_engine) as db:
        db.get(User, customer_id).role = Role.EVENT_OWNER.value
        db.commit()
    with pytest.raises(PurchaseError) as denied:
        run_purchase(postgres_engine, customer_id, intent, "replay-key")
    assert denied.value.status == 403
    with Session(postgres_engine) as db:
        assert db.scalar(select(func.count()).select_from(Order)) == 1
        assert db.scalar(select(func.count()).select_from(Ticket)) == 1
        assert db.get(Zone, zone_id).available == 1

    with Session(postgres_engine) as db:
        db.get(User, customer_id).role = Role.CUSTOMER.value
        db.commit()
    replay = run_purchase(postgres_engine, customer_id, intent, "replay-key")
    assert replay.replayed and replay.order.id == first.order.id
    with Session(postgres_engine) as db:
        assert db.scalar(select(func.count()).select_from(Order)) == 1
        assert db.scalar(select(func.count()).select_from(Ticket)) == 1
        assert db.get(Zone, zone_id).available == 1


def test_denied_purchase_rolls_back_prior_stock_write(postgres_engine):
    customer_id, zone_id, intent = setup_purchase(postgres_engine)
    with Session(postgres_engine) as db:
        db.get(User, customer_id).role = Role.EVENT_OWNER.value
        db.commit()
        # Seed a real write in the transaction owned by the use case.
        db.execute(update(Zone).where(Zone.id == zone_id).values(available=1))
        assert db.get(Zone, zone_id).available == 1
        with pytest.raises(PurchaseError) as denied:
            purchase_tickets(intent, customer_id, "rollback", SqlAlchemyPurchaseUnitOfWork(db))
        assert denied.value.status == 403
        # Check before Session.close() can perform an implicit rollback.
        assert not db.in_transaction()
        assert db.get(Zone, zone_id).available == 2
        assert db.scalar(select(func.count()).select_from(Order)) == 0
        assert db.scalar(select(func.count()).select_from(Ticket)) == 0


def test_purchase_holding_customer_lock_commits_before_revocation(postgres_engine):
    customer_id, zone_id, intent = setup_purchase(postgres_engine)
    purchase_pids, revoker_pids = Queue(), Queue()

    def revoke():
        with Session(postgres_engine) as db:
            revoker_pids.put(db.scalar(text("SELECT pg_backend_pid()")))
            db.execute(update(User).where(User.id == customer_id).values(role=Role.EVENT_OWNER))
            # Once the UPDATE proceeds the purchase must already be visible.
            order_id = db.scalar(select(Order.id).where(Order.customer_id == customer_id))
            db.commit()
            return order_id

    with ThreadPoolExecutor(max_workers=2) as pool, Session(postgres_engine) as gate:
        # Delay allocation after lock_customer without replacing any production method.
        gate.scalar(select(Event.id).where(Event.id == intent.event_id).with_for_update())
        gate_pid = gate.scalar(text("SELECT pg_backend_pid()"))
        purchase = pool.submit(run_purchase, postgres_engine, customer_id, intent,
                               "purchase-first", purchase_pids)
        purchase_pid = purchase_pids.get(timeout=5)
        assert_waiting_on(postgres_engine, purchase_pid, gate_pid)
        revocation = pool.submit(revoke)
        assert_waiting_on(postgres_engine, revoker_pids.get(timeout=5), purchase_pid)
        gate.rollback()
        outcome = purchase.result(timeout=5)
        assert not outcome.replayed
        assert revocation.result(timeout=5) == outcome.order.id

    with Session(postgres_engine) as db:
        assert db.get(User, customer_id).role == Role.EVENT_OWNER
        assert db.get(Zone, zone_id).available == 1
        assert db.scalar(select(func.count()).select_from(Ticket)) == 1
