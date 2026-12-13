"""Cache validators for the public Events reads (design D10).

The body is serialized deterministically and the strong ETag is derived from it, so
identical content always yields the same validator and any change yields another one.
"""
import hashlib
import json
import re

from fastapi import Request, Response
from pydantic import BaseModel

CATALOG_CACHE_CONTROL = "public, max-age=10, s-maxage=30"
DETAIL_CACHE_CONTROL = "public, max-age=15, s-maxage=30"
NO_STORE = {"Cache-Control": "no-store"}

# entity-tag = [ "W/" ] DQUOTE *etagc DQUOTE
_VALIDATOR = re.compile(r'(?:W/)?"[^"]*"')


def deterministic_body(model: BaseModel) -> bytes:
    return json.dumps(
        model.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode()


def etag_of(body: bytes) -> str:
    return f'"{hashlib.sha256(body).hexdigest()[:32]}"'


def _opaque(validator: str) -> str:
    return validator.removeprefix("W/")


def if_none_match_hits(request: Request, etag: str) -> bool:
    """Weak comparison (RFC 9110 section 13.1.2): a W/ prefix is ignored on both sides."""
    header = ", ".join(request.headers.getlist("if-none-match")).strip()
    if header == "*":  # the wildcard is only valid on its own
        return True
    return any(_opaque(validator) == _opaque(etag) for validator in _VALIDATOR.findall(header))


def cacheable_json(request: Request, model: BaseModel, cache_control: str) -> Response:
    body = deterministic_body(model)
    headers = {"Cache-Control": cache_control, "ETag": etag_of(body)}
    if if_none_match_hits(request, headers["ETag"]):
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)
