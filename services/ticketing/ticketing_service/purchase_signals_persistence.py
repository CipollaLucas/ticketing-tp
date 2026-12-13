"""SQLAlchemy adapter of PurchaseSignalsPort (design D3).

Tickets are counted through order_items and orders. Only tickets with status
'valid' count, so Stage III refunds lower the numbers without an API change.
No ticket, seat or order identifier leaves this adapter.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ticketing_service.application import CustomerPurchase, EventPopularity
from ticketing_service.persistence import OrderItemRow, OrderRow, TicketRow

VALID = "valid"


class SqlAlchemyPurchaseSignals:
    def __init__(self, session: Session):
        self.db = session

    def customer_purchases(self, customer_id: UUID, limit: int) -> list[CustomerPurchase]:
        last_purchased_at = func.max(OrderRow.created_at)
        rows = self.db.execute(
            select(OrderRow.event_id, func.count(TicketRow.id), last_purchased_at)
            .select_from(TicketRow)
            .join(OrderItemRow, TicketRow.order_item_id == OrderItemRow.id)
            .join(OrderRow, OrderItemRow.order_id == OrderRow.id)
            .where(OrderRow.customer_id == customer_id, TicketRow.status == VALID)
            .group_by(OrderRow.event_id)
            .order_by(last_purchased_at.desc(), OrderRow.event_id)
            .limit(limit)
        ).all()
        return [CustomerPurchase(event_id, tickets, last) for event_id, tickets, last in rows]

    def popularity(self, since: datetime, limit: int) -> list[EventPopularity]:
        tickets = func.count(TicketRow.id)
        rows = self.db.execute(
            select(OrderRow.event_id, tickets)
            .select_from(TicketRow)
            .join(OrderItemRow, TicketRow.order_item_id == OrderItemRow.id)
            .join(OrderRow, OrderItemRow.order_id == OrderRow.id)
            .where(OrderRow.created_at >= since, TicketRow.status == VALID)
            .group_by(OrderRow.event_id)
            .order_by(tickets.desc(), OrderRow.event_id)
            .limit(limit)
        ).all()
        return [EventPopularity(event_id, count) for event_id, count in rows]
