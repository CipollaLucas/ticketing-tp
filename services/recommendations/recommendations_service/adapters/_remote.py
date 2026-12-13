"""Shared plumbing of the outbound HTTP adapters: one bounded GET that never raises."""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import httpx

from recommendations_service import deadline
from recommendations_service.http_audit import is_safe_request_id

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 2.0


def safe_request_id(value: str | None) -> str | None:
    """The ID when it passes the rule `http_audit` applies to incoming IDs, else None.

    An unsafe ID is dropped, never replaced: the callee then generates its own.
    """
    return value if isinstance(value, str) and is_safe_request_id(value) else None


def build_headers(request_id: str | None, extra: dict[str, str] | None = None) -> dict[str, str]:
    headers = dict(extra or {})
    safe = safe_request_id(request_id)
    if safe is not None:
        headers["X-Request-ID"] = safe
    return headers


@dataclass(frozen=True)
class Reply:
    """Either a response, or the short reason it could not be had."""

    response: httpx.Response | None = None
    reason: str | None = None

    def json_or_none(self) -> Any:
        """The decoded body, or None when there is no response or it is not JSON."""
        if self.response is None:
            return None
        try:
            return self.response.json()
        except ValueError:
            return None


def get(
    client: httpx.Client,
    service: str,
    url: str,
    headers: dict[str, str],
    params: dict[str, str | int] | None = None,
    reserve: float = 0.0,
) -> Reply:
    """GET with the client's timeout, capped by the request deadline when one is set (it is then
    not sent at all once the deadline has passed). Only the service name and a reason are logged.

    `reserve` keeps that many seconds of the deadline free for a required call that follows
    (see `deadline.cap`); only an optional call that precedes a required one passes it.

    A header that cannot be encoded (a non-ASCII service token) is reported, not raised: its
    error message would quote the credential, so it is dropped and nothing is sent.
    """
    configured = client.timeout.read
    timeout = deadline.cap(
        configured if configured is not None else DEFAULT_TIMEOUT_SECONDS, reserve
    )
    if timeout is None:
        log_failure(service, "timeout")
        return Reply(reason="timeout")
    try:
        return Reply(response=client.get(url, headers=headers, params=params, timeout=timeout))
    except httpx.TimeoutException:
        reason = "timeout"
    except httpx.HTTPError:
        reason = "transport_error"
    except UnicodeError:
        reason = "unencodable_request"
    log_failure(service, reason)
    return Reply(reason=reason)


def aware_datetime(value: object) -> datetime:
    """An ISO 8601 time with a zone. Raises ValueError or TypeError for anything else.

    A time without a zone is rejected: comparing it with an aware `now` would raise.
    """
    if not isinstance(value, str):
        raise TypeError("a time is an ISO 8601 string")
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise ValueError("a time needs a zone")
    return parsed


def new_client(timeout_seconds: float, transport: httpx.BaseTransport | None) -> httpx.Client:
    return httpx.Client(
        timeout=timeout_seconds,
        transport=transport,
        follow_redirects=False,
        trust_env=False,
    )


def log_failure(service: str, reason: str) -> None:
    # Only the service and the reason: never the URL, the headers or the body.
    logger.warning("%s unavailable: %s", service, reason)
