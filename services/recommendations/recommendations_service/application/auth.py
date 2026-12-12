"""The customer behind a bearer token, through the Identity port. Identity fails closed."""

from typing import Literal

from recommendations_service.application.ports import IdentityPort

AuthFailure = Literal["unauthenticated", "denied", "unavailable"]


def authenticate(
    identity: IdentityPort, access_token: str, request_id: str | None
) -> tuple[str | None, AuthFailure | None]:
    """`(customer_id, None)` for a customer, else `(None, why)`. Anything unexpected is
    `unavailable`, so the caller is never treated as authenticated by mistake."""
    result = identity.introspect(access_token, request_id)
    if result.ok and result.customer_id:
        return result.customer_id, None
    if result.outcome == "unauthenticated":
        return None, "unauthenticated"
    if result.outcome == "denied":
        return None, "denied"
    return None, "unavailable"
