"""Opt-in zone configuration on Ticketing's local database, authorized by Events."""

from typing import Annotated, Literal, Self
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from sqlalchemy.orm import Session

from ticketing_service.http_audit import correlation_id
from ticketing_service.inventory_http import (
    NO_STORE,
    SeatResponse,
    ZoneResponse,
    inventory_session,
)
from ticketing_service.purchase_admission import valid_service_url
from ticketing_service.settings import settings
from ticketing_service.zone_configuration import (
    ZoneConflict,
    ZoneStoreUnavailable,
    ZoneWriter,
    configure_zone,
)
from ticketing_service.zone_configuration_store import SqlZoneWriter

UNAUTHENTICATED = {**NO_STORE, "WWW-Authenticate": "Bearer"}

router = APIRouter(prefix="/api/v1", tags=["Zone configuration"])
bearer = HTTPBearer(auto_error=False)
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]


class SeatInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Label

    @field_validator("label")
    @classmethod
    def reject_nul(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("NUL is not allowed")
        return value


class ZoneInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Text
    mode: Literal["general", "numbered"]
    price_minor: int = Field(strict=True, ge=0, le=2147483647)
    currency: Literal["ARS", "USD", "EUR"]
    capacity: int | None = Field(default=None, strict=True, ge=1, le=1000000)
    seats: list[SeatInput] = Field(default_factory=list, max_length=1000)

    @field_validator("name")
    @classmethod
    def reject_nul(cls, value: str) -> str:
        return SeatInput.reject_nul(value)

    @model_validator(mode="after")
    def check_mode(self) -> Self:
        if self.mode == "general":
            if self.capacity is None or self.seats:
                raise ValueError("General requires capacity without seats")
        elif self.capacity is not None or not self.seats:
            raise ValueError("Numbered requires seats without capacity")
        if len({seat.label for seat in self.seats}) != len(self.seats):
            raise ValueError("Seat labels must be unique")
        return self


class DraftOwnerVerifier:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.url = valid_service_url(settings.events_service_url)
        self.transport = transport

    def require_owner_draft(
        self,
        event_id: UUID,
        access_token: str,
        request_id: str | None,
    ) -> None:
        headers = {"Authorization": f"Bearer {access_token}"}
        if request_id:
            headers["X-Request-ID"] = request_id
        try:
            with httpx.Client(
                transport=self.transport,
                timeout=settings.purchase_timeout_seconds,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                response = client.get(
                    self.url + f"/api/v1/owner/events/{event_id}/sale-gate-readiness",
                    headers=headers,
                )
        except httpx.RequestError as error:
            raise HTTPException(503, "Events verification unavailable", headers=NO_STORE) from error
        if response.status_code == 401:
            raise HTTPException(401, "Invalid or expired credentials", headers=UNAUTHENTICATED)
        if response.status_code == 403:
            raise HTTPException(403, "Access denied", headers=NO_STORE)
        if response.status_code == 404:
            raise HTTPException(404, "Draft event unavailable", headers=NO_STORE)
        if response.status_code != 200:
            raise HTTPException(503, "Events verification unavailable", headers=NO_STORE)
        try:
            result = response.json()
            authorized = (
                isinstance(result, dict)
                and result.get("event_id") == str(event_id)
                and result.get("status") == "draft"
                and result.get("ready_for_gate_provisioning") is True
            )
        except ValueError:
            authorized = False
        if not authorized:
            raise HTTPException(503, "Invalid Events verification response", headers=NO_STORE)


def draft_verifier() -> DraftOwnerVerifier:
    try:
        return DraftOwnerVerifier()
    except ValueError as error:
        raise HTTPException(503, "Events integration unavailable", headers=NO_STORE) from error


def zone_writer(db: Annotated[Session, Depends(inventory_session)]) -> ZoneWriter:
    return SqlZoneWriter(db)


@router.post("/events/{event_id}/zones", response_model=ZoneResponse, status_code=201)
def create_zone(
    event_id: UUID,
    payload: ZoneInput,
    request: Request,
    response: Response,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    verified: Annotated[DraftOwnerVerifier, Depends(draft_verifier)],
    writer: Annotated[ZoneWriter, Depends(zone_writer)],
):
    if not settings.zone_configuration_enabled:
        raise HTTPException(404, "Not found", headers=NO_STORE)
    if credentials is None:
        raise HTTPException(401, "Invalid or expired credentials", headers=UNAUTHENTICATED)
    verified.require_owner_draft(event_id, credentials.credentials, correlation_id(request))
    try:
        zone, seats = configure_zone(
            writer,
            event_id,
            name=payload.name,
            mode=payload.mode,
            price_minor=payload.price_minor,
            currency=payload.currency,
            capacity=payload.capacity,
            seat_labels=tuple(seat.label for seat in payload.seats),
        )
    except ZoneConflict as error:
        raise HTTPException(409, str(error), headers=NO_STORE) from error
    except ZoneStoreUnavailable as error:
        raise HTTPException(503, str(error), headers=NO_STORE) from error
    response.headers["Cache-Control"] = "no-store"
    return ZoneResponse(
        id=zone.id,
        name=zone.name,
        mode=zone.mode,
        price_minor=zone.price_minor,
        currency=zone.currency,
        capacity=zone.capacity,
        available=zone.available if zone.available is not None else len(seats),
        seats=[SeatResponse(id=seat.id, label=seat.label, available=True) for seat in seats],
    )
