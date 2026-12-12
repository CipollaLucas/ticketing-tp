"""HTTP request audit with safe correlation and monotonic duration."""
import logging
import re
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, Request

logger = logging.getLogger("recommendations.http")
logger.setLevel(logging.INFO)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())
# The correlation ID rule, shared with the outbound adapters: an unsafe ID is never forwarded.
SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")


def is_safe_request_id(value: object) -> bool:
    """True for 1 to 64 ASCII letters, digits, `_` or `-`; anything else is replaced or dropped."""
    return isinstance(value, str) and SAFE_REQUEST_ID.fullmatch(value) is not None


def correlation_id(request: Request) -> str | None:
    """Return the correlation ID the audit middleware logged for this request."""
    value = getattr(request.state, "request_id", None)
    return value if isinstance(value, str) else None


def install_http_audit(app: FastAPI) -> None:
    @app.middleware("http")
    async def audit(request: Request, call_next):
        started = perf_counter()
        raw_id = request.headers.get("X-Request-ID", "")
        request_id = raw_id if is_safe_request_id(raw_id) else uuid4().hex
        # Handlers forward this sanitized ID to Identity, Events and Ticketing.
        request.state.request_id = request_id
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            return response
        finally:
            # Exclude request query, body, credentials, cookies and raw headers.
            # 500 is logged when an unhandled application exception bubbles up.
            logger.info(
                "request_id=%s method=%s path=%s status=%s duration_ms=%.2f",
                request_id,
                request.method,
                request.url.path,
                status,
                (perf_counter() - started) * 1000,
            )
