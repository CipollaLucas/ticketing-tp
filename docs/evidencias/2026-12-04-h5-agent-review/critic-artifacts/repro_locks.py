"""Deterministic lock-contention reproductions. Run with cwd = a Ticketing tree.

P: purchase (paused after allocate, txn open) vs no-sales close.
Z: zone writer (paused just before commit, after reading gate) vs gate opener.
Prints the observed interleaving and final state; flags invariant violations.
"""
import os
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from threading import Event
from uuid import uuid4

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

import ticketing_service.purchase_persistence as pp
from ticketing_service.domain import GateCommand
from ticketing_service.no_sales_close import ConfirmedSalesExist, close_gate_without_sales
from ticketing_service.persistence import (
    OrderRow, SaleGateRow, SqlAlchemyGateUnitOfWork, ZoneRow,
)
from ticketing_service.purchase import PurchaseIntent, TicketSelection
from ticketing_service.purchase_application import purchase_tickets
from ticketing_service.zone_configuration_http import ZoneInput, insert_zone

print("module:", pp.__file__)
engine = create_engine(os.environ["TEST_POSTGRES_URL"], pool_size=4)


def scenario_purchase_vs_close():
    event, zone = uuid4(), uuid4()
    with Session(engine) as db:
        db.add(SaleGateRow(event_id=event, state="open", version=1, event_revision=1))
        db.add(ZoneRow(id=zone, event_id=event, name="G", mode="general",
                       price_minor=100, currency="ARS", capacity=2, available=2))
        db.commit()
    locked, release = Event(), Event()

    class Paused(pp.SqlAlchemyPurchaseUnitOfWork):
        def allocate(self, c, k, i):
            r = super().allocate(c, k, i)
            locked.set()
            release.wait(timeout=10)
            return r

    def buy():
        with Session(engine) as db:
            return purchase_tickets(PurchaseIntent(event, (TicketSelection(zone, 1),)),
                                    uuid4(), "k", Paused(db))

    def close():
        with Session(engine) as db:
            try:
                return close_gate_without_sales(GateCommand(uuid4(), event, "close", 1, 1),
                                                SqlAlchemyGateUnitOfWork(db)).state
            except ConfirmedSalesExist:
                return "refused:ConfirmedSalesExist"

    with ThreadPoolExecutor(2) as pool:
        b = pool.submit(buy)
        assert locked.wait(10)
        c = pool.submit(close)
        try:
            early = c.result(timeout=3)
            print("P: close FINISHED while purchase txn still open ->", early)
        except FutTimeout:
            print("P: close BLOCKED >=3s behind purchase txn (gate row lock held)")
        release.set()
        b.result(timeout=15)
        closed = c.result(timeout=15)
    with Session(engine) as db:
        gate = db.get(SaleGateRow, event).state
        orders = db.scalar(select(func.count()).select_from(OrderRow).where(OrderRow.event_id == event))
    bad = gate == "closed" and orders > 0
    print(f"P: close={closed} final gate={gate} orders={orders} ->",
          "INVARIANT VIOLATED (confirmed order on closed/unpublished gate)" if bad else "invariant holds")
    return bad


def scenario_zone_vs_open():
    event = uuid4()
    with Session(engine) as db:
        db.add(SaleGateRow(event_id=event, state="closed", version=0, event_revision=0))
        db.commit()
    before_commit, opener_done = Event(), Event()

    class HookedSession(Session):
        def commit(self):
            before_commit.set()
            opener_done.wait(timeout=4)
            super().commit()

    def writer():
        with HookedSession(engine) as db:
            try:
                insert_zone(db, event, ZoneInput(name="Late", mode="general", price_minor=1,
                                                 currency="ARS", capacity=1))
                return 201
            except Exception as e:  # HTTPException
                return getattr(e, "status_code", repr(e))

    def opener():
        with Session(engine) as db:
            g = db.scalar(select(SaleGateRow).where(SaleGateRow.event_id == event).with_for_update())
            g.state, g.version, g.event_revision = "open", 1, 1
            db.commit()
        opener_done.set()

    with ThreadPoolExecutor(2) as pool:
        w = pool.submit(writer)
        assert before_commit.wait(10)
        o = pool.submit(opener)
        try:
            o.result(timeout=2)
            print("Z: opener COMMITTED while zone writer txn still open")
        except FutTimeout:
            print("Z: opener BLOCKED behind zone writer (gate row lock held)")
        status = w.result(timeout=15)
        o.result(timeout=15)
    with Session(engine) as db:
        zones = db.scalar(select(func.count()).select_from(ZoneRow).where(ZoneRow.event_id == event))
    print(f"Z: writer={status} zones={zones}")
    return False


bad = scenario_purchase_vs_close()
scenario_zone_vs_open()
engine.dispose()
print("RESULT:", "VIOLATION" if bad else "OK")
