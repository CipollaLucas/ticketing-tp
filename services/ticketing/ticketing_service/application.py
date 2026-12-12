"""Sale gate use cases and transaction port.

This is not yet the purchase use case. The future purchase operation MUST use
the exact same gate row lock in its own local SQL transaction.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from ticketing_service.domain import GateCommand, GateConflict, GateState, next_gate


class SaleGateUnitOfWork(Protocol):
    def previous_command(self, command: GateCommand) -> tuple[GateCommand, GateState] | None: ...
    def lock_gate(self, event_id: UUID) -> GateState | None: ...
    def save(self, command: GateCommand, state: GateState) -> None: ...
    def commit(self) -> None: ...
    def rollback(self) -> None: ...


def change_sale_gate(command: GateCommand, unit: SaleGateUnitOfWork) -> GateState:
    """Idempotency and CAS check share the transaction protecting gate state."""
    try:
        previous = unit.previous_command(command)
        if previous is not None:
            old_command, result = previous
            if old_command != command:
                raise GateConflict("Command ID reused with another payload")
            unit.rollback()  # release transaction / snapshot; no new mutation
            return result
        current = unit.lock_gate(command.event_id)
        if current is None:
            raise GateConflict("Unknown events remain closed")
        # Important: after waiting for a gate lock, re-check command record.
        previous = unit.previous_command(command)
        if previous is not None:
            old_command, result = previous
            if old_command != command:
                raise GateConflict("Command ID reused with another payload")
            unit.rollback()
            return result
        result = next_gate(current, command)
        unit.save(command, result)
        unit.commit()
        return result
    except Exception:
        unit.rollback()
        raise


@dataclass(frozen=True)
class CustomerPurchase:
    """One event a customer holds valid tickets for. Carries no ticket, seat or order id."""

    event_id: UUID
    tickets: int
    last_purchased_at: datetime


@dataclass(frozen=True)
class EventPopularity:
    """Valid tickets sold for one event inside a window."""

    event_id: UUID
    tickets: int


class PurchaseSignalsPort(Protocol):
    """Read-only purchase signals for the recommendations service (design D3).

    Both queries count tickets with status 'valid' only.
    """

    def customer_purchases(self, customer_id: UUID, limit: int) -> list[CustomerPurchase]:
        """Events the customer holds tickets for, newest purchase first."""
        ...

    def popularity(self, since: datetime, limit: int) -> list[EventPopularity]:
        """Tickets sold per event by orders created at or after ``since``, most sold first."""
        ...
