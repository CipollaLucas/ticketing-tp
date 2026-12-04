"""Real isolated PostgreSQL purchase UoW, transactions, locking and replay."""

import os
from concurrent.futures import ThreadPoolExecutor
from queue import Queue
from threading import Event
from uuid import uuid4

import pytest
from alembic.config import Config
from lock_wait import report_pid_then_run, reported_pid, wait_until_waiting_on_lock
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from alembic import command
from ticketing_service.application import change_sale_gate
from ticketing_service.domain import GateCommand
from ticketing_service.no_sales_close import ConfirmedSalesExist, close_gate_without_sales
from ticketing_service.persistence import (
    OrderItemRow,
    OrderRow,
    SaleGateRow,
    SqlAlchemyGateUnitOfWork,
    TicketRow,
    ZoneRow,
)
from ticketing_service.purchase import (
    PurchaseError,
    PurchaseIntent,
    PurchaseKeyConflict,
    TicketSelection,
)
from ticketing_service.purchase_application import purchase_tickets, replay_confirmed_purchase
from ticketing_service.purchase_persistence import SqlAlchemyPurchaseUnitOfWork

DB_URL = os.getenv("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="Disposable PostgreSQL not configured")


def setup_event(engine, *, open_sales=True, capacity=4):
    event_id, zone_id = uuid4(), uuid4()
    with Session(engine) as db:
        db.add(
            SaleGateRow(
                event_id=event_id,
                state="open" if open_sales else "closed",
                version=1 if open_sales else 0,
                event_revision=1 if open_sales else 0,
            )
        )
        db.add(
            ZoneRow(
                id=zone_id,
                event_id=event_id,
                name="General",
                mode="general",
                price_minor=1200,
                currency="ARS",
                capacity=capacity,
                available=capacity,
            )
        )
        db.commit()
    return event_id, zone_id


def purchase(engine, intent, customer, key):
    with Session(engine) as db:
        return purchase_tickets(intent, customer, key, SqlAlchemyPurchaseUnitOfWork(db))


def close_in(db, event):
    return change_sale_gate(
        GateCommand(uuid4(), event, "close", 1, 1),
        SqlAlchemyGateUnitOfWork(db),
    )


def close(engine, event):
    with Session(engine) as db:
        return close_in(db, event)


def state(engine, event, zone):
    with Session(engine) as db:
        gate = db.get(SaleGateRow, event)
        stock = db.get(ZoneRow, zone).available
        order_count = db.scalar(
            select(func.count())
            .select_from(OrderRow)
            .where(
                OrderRow.event_id == event,
            )
        )
        ticket_count = db.scalar(
            select(func.count())
            .select_from(TicketRow)
            .join(OrderItemRow, TicketRow.order_item_id == OrderItemRow.id)
            .join(OrderRow, OrderItemRow.order_id == OrderRow.id)
            .where(OrderRow.event_id == event)
        )
        return gate.state, stock, order_count, ticket_count


def test_purchase_replay_and_rollback_on_insufficient_stock():
    assert DB_URL is not None
    command.upgrade(Config("alembic.ini"), "head")
    engine = create_engine(DB_URL)
    event, zone = setup_event(engine, capacity=2)
    customer = uuid4()
    intent = PurchaseIntent(event, (TicketSelection(zone, 2),))
    first = purchase(engine, intent, customer, "key-1")
    assert not first.replayed and len(first.order.tickets) == 2
    replay = purchase(engine, intent, customer, "key-1")
    assert replay.replayed and replay.order.id == first.order.id
    with pytest.raises(PurchaseKeyConflict):
        purchase(engine, PurchaseIntent(event, (TicketSelection(zone, 1),)), customer, "key-1")
    with pytest.raises(PurchaseError) as error:
        purchase(engine, PurchaseIntent(event, (TicketSelection(zone, 1),)), customer, "key-2")
    assert error.value.status == 409
    assert state(engine, event, zone) == ("open", 0, 1, 2)
    close(engine, event)
    assert purchase(engine, intent, customer, "key-1").replayed
    with pytest.raises(PurchaseError):
        purchase(engine, intent, uuid4(), "new-key")
    assert state(engine, event, zone) == ("closed", 0, 1, 2)
    engine.dispose()


def test_close_before_purchase_prevents_all_writes():
    assert DB_URL is not None
    engine = create_engine(DB_URL)
    event, zone = setup_event(engine)
    close(engine, event)
    with pytest.raises(PurchaseError) as error:
        purchase(engine, PurchaseIntent(event, (TicketSelection(zone, 1),)), uuid4(), "late")
    assert error.value.status == 409
    assert state(engine, event, zone) == ("closed", 4, 0, 0)
    engine.dispose()


def test_purchase_holds_same_gate_lock_until_commit_before_close():
    assert DB_URL is not None
    engine = create_engine(DB_URL, pool_size=5)
    event, zone = setup_event(engine, capacity=2)
    locked = Event()
    release = Event()
    close_pids: Queue[int] = Queue()

    def purchase_with_pause():
        # A session-level proxy pauses after the real purchase UoW gate row
        # has been acquired, before it releases its single DB transaction.
        class PausedUnit(SqlAlchemyPurchaseUnitOfWork):
            def allocate(self, customer_id, key, intent):
                result = super().allocate(customer_id, key, intent)
                locked.set()
                assert release.wait(timeout=10)
                return result

        with Session(engine) as db:
            return purchase_tickets(
                PurchaseIntent(event, (TicketSelection(zone, 1),)),
                uuid4(),
                "before-close",
                PausedUnit(db),
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            purchase_future = pool.submit(purchase_with_pause)
            try:
                assert locked.wait(timeout=10)
                close_future = pool.submit(
                    report_pid_then_run, engine, close_pids, lambda db: close_in(db, event)
                )
                # The purchase is paused before commit: the close must be
                # seen waiting on the gate row lock before it is released.
                wait_until_waiting_on_lock(
                    engine, reported_pid(close_pids), competitor=close_future
                )
            finally:
                release.set()
            result = purchase_future.result(timeout=15)
            closed = close_future.result(timeout=15)
        assert not result.replayed and closed.state == "closed"
        assert state(engine, event, zone) == ("closed", 1, 1, 1)
    finally:
        release.set()
        engine.dispose()


def test_parallel_same_customer_and_key_allocates_once():
    assert DB_URL is not None
    engine = create_engine(DB_URL, pool_size=5)
    event, zone = setup_event(engine, capacity=2)
    customer = uuid4()
    intent = PurchaseIntent(event, (TicketSelection(zone, 1),))
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(purchase, engine, intent, customer, "same-key") for _ in range(2)]
        results = [future.result(timeout=15) for future in futures]
    assert {result.order.id for result in results} == {results[0].order.id}
    assert sorted(result.replayed for result in results) == [False, True]
    assert state(engine, event, zone) == ("open", 1, 1, 1)
    engine.dispose()


def no_sales_close_in(db, event):
    return close_gate_without_sales(
        GateCommand(uuid4(), event, "close", 1, 1),
        SqlAlchemyGateUnitOfWork(db),
    )


def no_sales_close(engine, event):
    with Session(engine) as db:
        return no_sales_close_in(db, event)


def test_no_sales_close_before_purchase_rejects_new_order():
    assert DB_URL is not None
    engine = create_engine(DB_URL)
    event, zone = setup_event(engine)
    assert no_sales_close(engine, event).state == "closed"
    with pytest.raises(PurchaseError):
        purchase(
            engine,
            PurchaseIntent(event, (TicketSelection(zone, 1),)),
            uuid4(),
            "late-after-no-sales-close",
        )
    assert state(engine, event, zone) == ("closed", 4, 0, 0)
    engine.dispose()


def test_purchase_commits_first_no_sales_close_refuses_and_keeps_gate_open():
    assert DB_URL is not None
    engine = create_engine(DB_URL, pool_size=5)
    event, zone = setup_event(engine, capacity=2)
    locked = Event()
    release = Event()
    closer_pids: Queue[int] = Queue()

    class PausedPurchase(SqlAlchemyPurchaseUnitOfWork):
        def allocate(self, customer_id, key, intent):
            result = super().allocate(customer_id, key, intent)
            locked.set()
            assert release.wait(timeout=10)
            return result

    def purchase_before_close():
        with Session(engine) as db:
            return purchase_tickets(
                PurchaseIntent(event, (TicketSelection(zone, 1),)),
                uuid4(),
                "purchase-first",
                PausedPurchase(db),
            )

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            buyer = pool.submit(purchase_before_close)
            try:
                assert locked.wait(timeout=10)
                closer = pool.submit(
                    report_pid_then_run,
                    engine,
                    closer_pids,
                    lambda db: no_sales_close_in(db, event),
                )
                # The no-sales close must queue behind the purchase's gate
                # row lock, so it can only decide after the purchase commits.
                wait_until_waiting_on_lock(
                    engine, reported_pid(closer_pids), competitor=closer
                )
            finally:
                release.set()
            assert not buyer.result(timeout=15).replayed
            with pytest.raises(ConfirmedSalesExist):
                closer.result(timeout=15)
        assert state(engine, event, zone) == ("open", 1, 1, 1)
    finally:
        release.set()
        engine.dispose()


def test_historical_replay_after_gate_closure_never_reallocates():
    assert DB_URL is not None
    engine = create_engine(DB_URL)
    event_id, zone_id = setup_event(engine, capacity=3)
    customer = uuid4()
    intent = PurchaseIntent(event_id, (TicketSelection(zone_id, 2),))
    original = purchase(engine, intent, customer, "historical-key")
    close(engine, event_id)

    with Session(engine) as db:
        replay = replay_confirmed_purchase(
            intent,
            customer,
            "historical-key",
            SqlAlchemyPurchaseUnitOfWork(db),
        )
    assert replay is not None and replay.replayed
    assert replay.order.id == original.order.id
    assert {t.id for t in replay.order.tickets} == {t.id for t in original.order.tickets}
    assert state(engine, event_id, zone_id) == ("closed", 1, 1, 2)

    with Session(engine) as db:
        missing = replay_confirmed_purchase(
            intent,
            uuid4(),
            "historical-key",
            SqlAlchemyPurchaseUnitOfWork(db),
        )
    assert missing is None
    with Session(engine) as db, pytest.raises(PurchaseKeyConflict):
        replay_confirmed_purchase(
            PurchaseIntent(event_id, (TicketSelection(zone_id, 1),)),
            customer,
            "historical-key",
            SqlAlchemyPurchaseUnitOfWork(db),
        )
    assert state(engine, event_id, zone_id) == ("closed", 1, 1, 2)
    engine.dispose()
