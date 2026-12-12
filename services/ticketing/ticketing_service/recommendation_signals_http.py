"""Fail-closed private purchase signals for the Recommendations service (design D3).

Off by default (404). Only a caller holding RECOMMENDATIONS_INTERNAL_TOKEN (at
least 32 characters, compared with compare_digest) can read them. Credential
and flag checks run before any database session is used, and every response,
errors included, carries Cache-Control: no-store. Responses never contain
ticket, seat or order identifiers.
"""

from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ticketing_service.application import PurchaseSignalsPort
from ticketing_service.persistence import engine
from ticketing_service.purchase_signals_persistence import SqlAlchemyPurchaseSignals
from ticketing_service.settings import settings

NO_STORE = {"Cache-Control": "no-store"}


class NoStoreRoute(APIRoute):
    """Keep no-store on request-validation errors, which FastAPI answers outside the handler."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def route_handler(request: Request) -> Response:
            try:
                return await handler(request)
            except RequestValidationError as error:
                return JSONResponse(
                    status_code=422,
                    content={"detail": jsonable_encoder(error.errors())},
                    headers=NO_STORE,
                )

        return route_handler


router = APIRouter(
    prefix="/api/v1/internal/recommendation-signals",
    tags=["Private recommendation signals"],
    route_class=NoStoreRoute,
)


class PurchasedEventResponse(BaseModel):
    event_id: UUID
    tickets: int
    last_purchased_at: datetime


class EventPopularityResponse(BaseModel):
    event_id: UUID
    tickets: int


def require_recommendations_caller(
    internal_token: Annotated[str | None, Header(alias="X-Internal-Service-Token")] = None,
) -> None:
    if not settings.recommendation_signals_enabled:
        raise HTTPException(404, "Not found", headers=NO_STORE)
    secret = settings.recommendations_internal_token
    if len(secret) < 32:
        raise HTTPException(503, "Recommendation signals unavailable", headers=NO_STORE)
    if internal_token is None or not compare_digest(
        internal_token.encode("utf-8"),
        secret.encode("utf-8"),
    ):
        raise HTTPException(401, "Unauthorized internal caller", headers=NO_STORE)


def purchase_signals() -> Any:
    """Opened only after the credential check, because FastAPI resolves dependencies in order."""
    with Session(engine) as db:
        yield SqlAlchemyPurchaseSignals(db)


@router.get(
    "/customers/{customer_id}/purchases",
    response_model=list[PurchasedEventResponse],
    dependencies=[Depends(require_recommendations_caller)],
)
def customer_purchases(
    customer_id: UUID,
    response: Response,
    signals: Annotated[PurchaseSignalsPort, Depends(purchase_signals)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
):
    response.headers["Cache-Control"] = "no-store"
    return [
        PurchasedEventResponse(
            event_id=item.event_id,
            tickets=item.tickets,
            last_purchased_at=item.last_purchased_at,
        )
        for item in signals.customer_purchases(customer_id, limit)
    ]


@router.get(
    "/popularity",
    response_model=list[EventPopularityResponse],
    dependencies=[Depends(require_recommendations_caller)],
)
def popularity(
    response: Response,
    signals: Annotated[PurchaseSignalsPort, Depends(purchase_signals)],
    days: Annotated[int, Query(ge=1, le=365)] = 90,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
):
    response.headers["Cache-Control"] = "no-store"
    since = datetime.now(UTC) - timedelta(days=days)
    return [
        EventPopularityResponse(event_id=item.event_id, tickets=item.tickets)
        for item in signals.popularity(since, limit)
    ]
