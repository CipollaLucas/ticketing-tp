"""SQLAlchemy zone writer, serialized with publication on the event's gate row."""

from dataclasses import asdict

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import Insert as PostgresInsert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import Insert as SQLiteInsert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ticketing_service.inventory import SeatSpec, ZoneSpec
from ticketing_service.persistence import SaleGateRow, SeatRow, ZoneRow
from ticketing_service.zone_configuration import ZoneConflict, ZoneStoreUnavailable


class SqlZoneWriter:
    def __init__(self, db: Session):
        self.db = db

    def create_if_closed(self, zone: ZoneSpec, seats: tuple[SeatSpec, ...]) -> None:
        db = self.db
        dialect = db.get_bind().dialect.name
        insert: PostgresInsert | SQLiteInsert
        if dialect == "postgresql":
            insert = pg_insert(SaleGateRow)
        elif dialect == "sqlite":
            insert = sqlite_insert(SaleGateRow)
        else:
            raise ZoneStoreUnavailable("Unsupported inventory transaction backend")

        try:
            # Provision once without resetting a gate that publication has already opened.
            db.execute(
                insert.values(
                    event_id=zone.event_id, state="closed", version=0, event_revision=0
                ).on_conflict_do_nothing(index_elements=[SaleGateRow.event_id])
            )
            gate = db.scalar(
                select(SaleGateRow)
                .where(SaleGateRow.event_id == zone.event_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if gate is None or gate.state != "closed":
                db.rollback()
                raise ZoneConflict("Event sales already open")
            db.add(ZoneRow(**asdict(zone)))
            db.flush()
            db.add_all(SeatRow(**asdict(seat), mode="numbered") for seat in seats)
            db.commit()
        except IntegrityError as error:
            db.rollback()
            raise ZoneConflict("Zone conflicts with existing inventory") from error
