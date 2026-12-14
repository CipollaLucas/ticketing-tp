"""Create validated inventory through a single gate-locked write."""

from typing import Protocol
from uuid import UUID, uuid4

from ticketing_service.inventory import SeatSpec, ZoneMode, ZoneSpec, validate_seat, validate_zone


class ZoneConflict(Exception):
    """An open gate or conflicting inventory prevents creation."""


class ZoneStoreUnavailable(Exception):
    """The store cannot provide a gate-locked transaction."""


class ZoneWriter(Protocol):
    def create_if_closed(self, zone: ZoneSpec, seats: tuple[SeatSpec, ...]) -> None:
        """Persist inventory atomically while holding the event's closed sale gate lock."""
        ...


def configure_zone(
    writer: ZoneWriter,
    event_id: UUID,
    *,
    name: str,
    mode: ZoneMode,
    price_minor: int,
    currency: str,
    capacity: int | None,
    seat_labels: tuple[str, ...],
) -> tuple[ZoneSpec, tuple[SeatSpec, ...]]:
    zone = ZoneSpec(uuid4(), event_id, name, mode, price_minor, currency, capacity, capacity)
    validate_zone(zone)
    if mode == "general" and seat_labels:
        raise ValueError("General admission does not accept seats")
    if mode == "numbered" and not 1 <= len(seat_labels) <= 1000:
        raise ValueError("Numbered zones require between 1 and 1000 seats")
    if len(set(seat_labels)) != len(seat_labels):
        raise ValueError("Seat labels must be unique")
    if "\x00" in name or any("\x00" in label for label in seat_labels):
        raise ValueError("NUL is not allowed")
    seats = tuple(SeatSpec(uuid4(), zone.id, label) for label in seat_labels)
    for seat in seats:
        validate_seat(seat)
    writer.create_if_closed(zone, seats)
    return zone, seats
