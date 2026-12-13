"""HTTP routes of the recommendations, the preferences (design D4, D7, D9) and the chat
(`stage-ii-event-chat` design D9; its stream mode is in `http_chat_stream.py`).

Status codes: 401 with `WWW-Authenticate: Bearer` for a missing or rejected bearer, 403 for an
account that is not a customer, 422 for an invalid `limit` or text, 503 when Identity, the
preference store or the Events catalog cannot answer (a fixed message: no URL, no stack, no
exception name). Every error is `no-store`. Recommendations are `private, no-cache` with a strong
`ETag` and `Vary: Authorization`; preferences and the chat are always `no-store`. Nothing here
logs: the preference text and the chat text must never reach a log line (the chat use case logs
one line per turn, without text).
"""

import contextlib
import hashlib
import json
import re
from collections.abc import Generator
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, StringConstraints, ValidationError, field_validator

from recommendations_service import deadline
from recommendations_service.application.cache import BYPASS
from recommendations_service.application.chat import ChatDone, ChatEvent
from recommendations_service.application.recommend import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    RecommendationResult,
)
from recommendations_service.composition import Services, get_services
from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.reasons import Reason
from recommendations_service.http_audit import correlation_id
from recommendations_service.http_chat_stream import (
    STREAM_HEADERS,
    ChatEventStream,
    done_fields,
    wants_event_stream,
)

NO_STORE = {"Cache-Control": "no-store"}
UNAUTHENTICATED = {**NO_STORE, "WWW-Authenticate": "Bearer"}
RECOMMENDATIONS_UNAVAILABLE = "Recommendations are temporarily unavailable"
PREFERENCES_UNAVAILABLE = "Preferences are temporarily unavailable"
CHAT_UNAVAILABLE = "Chat is temporarily unavailable"
MAX_CHAT_CHARS = 500
MAX_SHOWN_EVENTS = 50
MAX_HISTORY = 3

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


# --- Chat (stage-ii-event-chat design D9) ----------------------------------------------------

ChatText = Annotated[str, StringConstraints(min_length=1, max_length=MAX_CHAT_CHARS)]


class ChatBody(BaseModel):
    """`message` of 1 to 500 characters, not blank; at most 50 `shown_event_ids`, each a UUID
    (made canonical, so they compare with the catalog's ids); at most 3 earlier customer messages
    in `history`, oldest first, each of 1 to 500 characters. Any other field (a `customer_id`)
    is ignored: the customer is the session's. A rejected value is never echoed."""

    message: ChatText
    shown_event_ids: list[str] = Field(default_factory=list, max_length=MAX_SHOWN_EVENTS)
    history: list[ChatText] = Field(default_factory=list, max_length=MAX_HISTORY)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be blank")
        return value

    @field_validator("shown_event_ids")
    @classmethod
    def _event_ids(cls, values: list[str]) -> list[str]:
        try:
            return [str(UUID(value)) for value in values]
        except ValueError:
            # The value is not repeated: `UUID`'s own message would quote it.
            raise ValueError("shown_event_ids must hold event identifiers") from None


def chat_enabled(request: Request) -> None:
    """`CHAT_ENABLED` off: the route does not exist, before the bearer or the body is looked at."""
    if not request.app.state.settings.chat_enabled:
        raise HTTPException(404, "Not Found", headers=NO_STORE)


async def chat_body(request: Request) -> ChatBody:
    """The body, read as a dependency so that it is validated after the feature flag and the
    bearer (a declared body would be parsed before every dependency). Errors go to the 422
    handler without the submitted values."""
    raw = await request.body()
    try:
        return ChatBody.model_validate_json(raw)
    except ValidationError as error:
        problems = error.errors(include_url=False, include_context=False, include_input=False)
        raise RequestValidationError(
            [{"loc": ("body", *e["loc"]), "msg": e["msg"], "type": e["type"]} for e in problems]
        ) from None


def chat_response(done: ChatDone) -> dict[str, Any]:
    """The JSON mode's body: the answer of `done` (validated, fixed or the fallback), never the
    streamed text alone, and the fields the stream's `done` carries (the cards from the catalog
    copy, `degraded`, `fallback_reason`, `has_more`, `generated_at`)."""
    return {"answer": done.answer, **done_fields(done)}


def _whole_turn(events: Generator[ChatEvent, None, None]) -> ChatDone:
    """Runs the turn to its end in this thread, which is where the chat port must be consumed and
    closed, and keeps its `done`. The JSON mode never sends partial text."""
    done: ChatDone | None = None
    with contextlib.closing(events):
        for event in events:
            if isinstance(event, ChatDone):
                done = event
    if done is None:  # the use case always ends with done; anything else is a bug
        raise RuntimeError("a chat turn ended without done")
    return done


@router.post(
    "/chat",
    dependencies=[Depends(chat_enabled)],
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": ChatBody.model_json_schema()}},
        }
    },
)
def post_chat(
    request: Request,
    token: AccessToken,
    services: ServicesDep,
    body: Annotated[ChatBody, Depends(chat_body)],
) -> Response:
    """`POST /api/v1/me/chat`. 404 (off), 401, 422, 401/403/503 (Identity), 429 with
    `Retry-After`, 503 (no catalog and no copy) are decided before the turn runs, as JSON in both
    modes; after that every outcome is a 200, the model's answer or a fallback: one JSON object,
    or, when the request accepts `text/event-stream`, a stream of `token`, `replace` and `done`
    frames. Every response is `no-store`."""
    answer_chat = services.answer_chat
    if answer_chat is None:
        raise HTTPException(503, CHAT_UNAVAILABLE, headers=NO_STORE)
    streamed = wants_event_stream(",".join(request.headers.getlist("Accept")))
    # The calls before the model (Identity, Ticketing, Events, the embedding) share one deadline,
    # as the recommendations route does; the model has its own whole-turn deadline.
    with deadline.request_deadline(request.app.state.settings.request_deadline_seconds):
        start = answer_chat(
            token,
            correlation_id(request),
            body.message,
            body.history,
            body.shown_event_ids,
            mode="stream" if streamed else "json",
        )
    if start.outcome == "rate_limited":
        raise HTTPException(
            429,
            "Too many chat messages: try again later",
            headers={**NO_STORE, "Retry-After": str(start.retry_after)},
        )
    if start.outcome != "ok" or start.events is None:
        raise _failure(start.outcome, CHAT_UNAVAILABLE)
    if streamed:
        # The turn has not started: the response's own worker thread runs it, start to close.
        return ChatEventStream(start.events, STREAM_HEADERS)
    return JSONResponse(chat_response(_whole_turn(start.events)), headers=NO_STORE)
