"""HTTP routes of the recommendations and preferences (design D4, D7, D9).

Status codes: 401 with `WWW-Authenticate: Bearer` for a missing or rejected bearer, 403 for an
account that is not a customer, 422 for an invalid `limit` or text, 503 when Identity, the
preference store or the Events catalog cannot answer (a fixed message: no URL, no stack, no
exception name). Every error is `no-store`. Recommendations are `private, no-cache` with a strong
`ETag` and `Vary: Authorization`; preferences are always `no-store`. Nothing here logs: the
preference text must never reach a log line.
"""

import hashlib
import json
import re
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from recommendations_service import deadline
from recommendations_service.application.cache import BYPASS
from recommendations_service.application.recommend import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    RecommendationResult,
)
from recommendations_service.composition import Services, get_services
from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.reasons import Reason
from recommendations_service.http_audit import correlation_id

NO_STORE = {"Cache-Control": "no-store"}
UNAUTHENTICATED = {**NO_STORE, "WWW-Authenticate": "Bearer"}
RECOMMENDATIONS_UNAVAILABLE = "Recommendations are temporarily unavailable"
PREFERENCES_UNAVAILABLE = "Preferences are temporarily unavailable"

bearer = HTTPBearer(auto_error=False)
router = APIRouter(prefix="/api/v1/me")


def access_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str:
    """The bearer token, or 401. It is a dependency so that it is checked before the query."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(401, "Invalid or expired credentials", headers=UNAUTHENTICATED)
    return credentials.credentials


AccessToken = Annotated[str, Depends(access_token)]
ServicesDep = Annotated[Services, Depends(get_services)]


def _failure(outcome: str, unavailable: str) -> HTTPException:
    if outcome == "unauthenticated":
        return HTTPException(401, "Invalid or expired credentials", headers=UNAUTHENTICATED)
    if outcome == "denied":
        return HTTPException(403, "The customer role is required", headers=NO_STORE)
    return HTTPException(503, unavailable, headers=NO_STORE)


def _iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _canonical(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    ).encode("ascii")


# --- Recommendations -------------------------------------------------------------------------


def _event(event: EventInfo) -> dict[str, Any]:
    return {
        "id": event.id,
        "name": event.name,
        "venue": event.venue,
        "start_at": _iso(event.start_at),
        "end_at": _iso(event.end_at) if event.end_at is not None else None,
        "owner_id": event.owner_id,
    }


def _reason(reason: Reason) -> dict[str, Any]:
    body: dict[str, Any] = {"kind": reason.kind}
    if reason.event_id is not None:
        body["event_id"] = reason.event_id
    if reason.event_name is not None:
        body["event_name"] = reason.event_name
    if reason.terms:
        body["terms"] = list(reason.terms)
    return body


def recommendations_body(result: RecommendationResult) -> dict[str, Any]:
    """The response of design D4. `signals` names every signal: ok, unavailable, or disabled."""
    assert result.signals is not None and result.generated_at is not None
    signals = result.signals
    return {
        "items": [
            {"event": _event(i.event), "score": i.score, "reasons": [_reason(r) for r in i.reasons]}
            for i in result.items
        ],
        "strategy": result.strategy,
        "degraded": result.degraded,
        "signals": {
            "semantic": signals.semantic,
            "lexical": signals.lexical,
            "history": signals.history,
            "popularity": signals.popularity,
            "preferences": signals.preferences,
        },
        "generated_at": _iso(result.generated_at),
    }


def etag_of(body: dict[str, Any]) -> str:
    """A strong ETag over everything but `generated_at`, so equal results revalidate to 304."""
    stable = {key: value for key, value in body.items() if key != "generated_at"}
    return '"' + hashlib.sha256(_canonical(stable)).hexdigest()[:32] + '"'


_ENTITY_TAG = re.compile(r'(?:W/)?"([^"]*)"')


def etag_matches(if_none_match: str | None, etag: str) -> bool:
    """RFC 9110 weak comparison of `If-None-Match`: a list, `W/` prefixes and `*` are handled."""
    if if_none_match is None:
        return False
    if if_none_match.strip() == "*":
        return True
    opaque = etag.strip('"')
    return any(tag == opaque for tag in _ENTITY_TAG.findall(if_none_match))


@router.get("/recommendations")
def get_recommendations(
    request: Request,
    token: AccessToken,
    services: ServicesDep,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = DEFAULT_LIMIT,
) -> Response:
    # One deadline for the whole request, below the Gateway's 5 s (see `deadline.py`).
    with deadline.request_deadline(request.app.state.settings.request_deadline_seconds):
        result = services.recommend(token, correlation_id(request), limit)
    if result.outcome == "invalid_limit":
        raise HTTPException(422, f"limit must be from 1 to {MAX_LIMIT}", headers=NO_STORE)
    if result.outcome != "ok":
        raise _failure(result.outcome, RECOMMENDATIONS_UNAVAILABLE)
    body = recommendations_body(result)
    etag = etag_of(body)
    headers = {
        "Cache-Control": "private, no-cache",
        "Vary": "Authorization",
        "ETag": etag,
        "X-Recommendations-Cache": (
            (result.cache or BYPASS) if services.distributed_cache else BYPASS
        ),
    }
    # Repeated header lines are one comma-joined list (RFC 9110 5.3): `.get` would read only one.
    if_none_match = request.headers.getlist("If-None-Match")
    if etag_matches(",".join(if_none_match) if if_none_match else None, etag):
        return Response(status_code=304, headers=headers)
    return Response(_canonical(body), media_type="application/json", headers=headers)


# --- Preferences -----------------------------------------------------------------------------


class PreferencesBody(BaseModel):
    text: str


def _preferences(text: str, updated_at: datetime | None) -> JSONResponse:
    return JSONResponse(
        {"text": text, "updated_at": _iso(updated_at) if updated_at is not None else None},
        headers=NO_STORE,
    )


@router.get("/preferences")
def get_preferences(request: Request, token: AccessToken, services: ServicesDep) -> JSONResponse:
    view = services.read_preferences(token, correlation_id(request))
    if view.outcome != "ok":
        raise _failure(view.outcome, PREFERENCES_UNAVAILABLE)
    return _preferences(view.text, view.updated_at)


@router.put("/preferences")
def put_preferences(
    request: Request, token: AccessToken, services: ServicesDep, body: PreferencesBody
) -> JSONResponse:
    saved = services.save_preferences(token, correlation_id(request), body.text)
    if saved.outcome == "too_long":
        raise HTTPException(422, "Preferences must be at most 500 characters", headers=NO_STORE)
    if saved.outcome == "invalid":
        raise HTTPException(
            422, "Preferences contain a character that cannot be stored", headers=NO_STORE
        )
    if saved.outcome != "saved":
        raise _failure(saved.outcome, PREFERENCES_UNAVAILABLE)
    return _preferences(saved.text, saved.updated_at)


async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """422 without the submitted values (a preference text must never be echoed or stored by a
    cache) and `no-store`."""
    errors = [
        {"loc": list(e.get("loc", ())), "msg": e.get("msg", ""), "type": e.get("type", "")}
        for e in exc.errors()
    ]
    return JSONResponse({"detail": errors}, status_code=422, headers=NO_STORE)
