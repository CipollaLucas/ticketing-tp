"""Identity adapter (design D2): token introspection over httpx.

`GET {identity}/api/v1/internal/auth/introspect` with the customer's bearer token and the
service credential. Both travel in headers only, never in the URL, and are never logged.
"""

import re
from uuid import UUID

import httpx

from recommendations_service.adapters._remote import (
    DEFAULT_TIMEOUT_SECONDS,
    build_headers,
    get,
    log_failure,
    new_client,
)
from recommendations_service.application.ports import IdentityResult

SERVICE = "identity"
CUSTOMER_ROLE = "customer"
INTROSPECT_PATH = "/api/v1/internal/auth/introspect"
# What a bearer token can hold: printable ASCII, no spaces. Anything else cannot be a token we
# issued, and sending it could break the request line (non-ASCII) or inject headers (CR/LF).
_BEARER_TOKEN = re.compile(r"[\x21-\x7e]+\Z")


class HttpIdentity:
    def __init__(
        self,
        base_url: str,
        service_token: str,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = base_url.rstrip("/") + INTROSPECT_PATH
        self._service_token = service_token
        self._timeout = timeout_seconds
        self._transport = transport

    def introspect(self, access_token: str, request_id: str | None) -> IdentityResult:
        if not _BEARER_TOKEN.fullmatch(access_token):
            return IdentityResult("unauthenticated")
        if not self._service_token:
            # Fail closed without a call: Identity would answer 403 anyway.
            log_failure(SERVICE, "not_configured")
            return IdentityResult("unavailable")
        headers = build_headers(
            request_id,
            {
                "Authorization": f"Bearer {access_token}",
                "X-Internal-Service-Token": self._service_token,
            },
        )
        with new_client(self._timeout, self._transport) as client:
            reply = get(client, SERVICE, self._url, headers)
        response = reply.response
        if response is None:
            return IdentityResult("unavailable")
        if response.status_code == 401:
            return IdentityResult("unauthenticated")
        if response.status_code != 200:
            # 403 means our own service credential was refused: a fault, not a customer's.
            log_failure(SERVICE, "http_status")
            return IdentityResult("unavailable")
        return self._principal(reply.json_or_none())

    @staticmethod
    def _principal(body: object) -> IdentityResult:
        if not isinstance(body, dict):
            return _malformed()
        role, raw_id = body.get("role"), body.get("id")
        try:
            customer_id = str(UUID(raw_id)) if isinstance(raw_id, str) else None
        except ValueError:
            customer_id = None
        if customer_id is None or not isinstance(role, str):
            return _malformed()
        if role != CUSTOMER_ROLE:
            return IdentityResult("denied")
        return IdentityResult("ok", customer_id)


def _malformed() -> IdentityResult:
    log_failure(SERVICE, "malformed_response")
    return IdentityResult("unavailable")
