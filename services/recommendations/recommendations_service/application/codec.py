"""JSON values kept in the cache (design D9) and the hashes over them.

Everything is serialized canonically (sorted keys, no spaces, ASCII escapes), so equal data
always has the same sha256, and any text, even an unpaired surrogate, encodes. Reads are strict:
a value that does not parse exactly is reported as `CacheValueError` and the caller treats it
as a miss, so a stale format or a corrupt entry never fails a request.
"""

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.profile import Purchase
from recommendations_service.domain.ranking import Recommendation
from recommendations_service.domain.reasons import Reason


class CacheValueError(ValueError):
    """A cached value that does not have the expected shape."""


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def digest(value: object) -> str:
    """The sha256 of the canonical JSON of the value."""
    return sha256_hex(canonical(value))


def _aware(value: object) -> datetime:
    if not isinstance(value, str):
        raise CacheValueError("a time is a string")
    parsed = datetime.fromisoformat(value)
    if parsed.utcoffset() is None:
        raise CacheValueError("a time needs a zone")
    return parsed


def _text(value: object) -> str:
    if not isinstance(value, str):
        raise CacheValueError("a text field is a string")
    return value


def event_to_json(event: EventInfo) -> dict[str, Any]:
    return {
        "id": event.id,
        "name": event.name,
        "venue": event.venue,
        "description": event.description,
        "owner_id": event.owner_id,
        "start_at": event.start_at.isoformat(),
        "end_at": event.end_at.isoformat() if event.end_at else None,
        "status": event.status,
    }


def event_from_json(item: object) -> EventInfo:
    if not isinstance(item, dict):
        raise CacheValueError("an event is an object")
    try:
        end_at = item["end_at"]
        return EventInfo(
            id=_text(item["id"]),
            name=_text(item["name"]),
            venue=_text(item["venue"]),
            description=_text(item["description"]),
            owner_id=_text(item["owner_id"]),
            start_at=_aware(item["start_at"]),
            status=_text(item["status"]),
            end_at=None if end_at is None else _aware(end_at),
        )
    except (KeyError, ValueError) as error:
        raise CacheValueError("malformed event") from error


def loads(raw: str) -> Any:
    """Parse a cached value. Anything that is not exactly JSON is a `CacheValueError`.

    The cache is a shared store: a hostile or non-conforming value can be deeply nested
    (`RecursionError`) or not text at all (`TypeError`), and neither may fail a request.
    """
    try:
        return json.loads(raw)
    except (ValueError, RecursionError, TypeError) as error:
        raise CacheValueError("not JSON") from error


def catalog_digest(events: Sequence[EventInfo]) -> str:
    """The sha256 of the catalog copy, independent of the page order."""
    return digest(sorted((event_to_json(e) for e in events), key=lambda e: e["id"]))


def catalog_to_json(events: Sequence[EventInfo], sha256: str) -> str:
    return canonical({"sha256": sha256, "events": [event_to_json(e) for e in events]})


def catalog_from_json(raw: str) -> tuple[tuple[EventInfo, ...], str]:
    value = loads(raw)
    if not isinstance(value, dict) or not isinstance(value.get("events"), list):
        raise CacheValueError("malformed catalog copy")
    return tuple(event_from_json(e) for e in value["events"]), _sha(value.get("sha256"))


def popularity_digest(sales: Mapping[str, int]) -> str:
    return digest(dict(sales))


def popularity_to_json(sales: Mapping[str, int], sha256: str) -> str:
    return canonical({"sha256": sha256, "sales": dict(sales)})


def popularity_from_json(raw: str) -> tuple[dict[str, int], str]:
    value = loads(raw)
    sales = value.get("sales") if isinstance(value, dict) else None
    if not isinstance(sales, dict) or not all(
        isinstance(k, str) and _count(v) for k, v in sales.items()
    ):
        raise CacheValueError("malformed popularity")
    return dict(sales), _sha(value.get("sha256"))


def vector_to_json(vector: Sequence[float]) -> str:
    return canonical(list(vector))


def vector_from_json(raw: str, dimensions: int) -> list[float]:
    """A cached vector of exactly `dimensions` finite numbers; any other length is a miss."""
    value = loads(raw)
    if (
        not isinstance(value, list)
        or len(value) != dimensions
        or not all(_number(v) and math.isfinite(v) for v in value)
    ):
        raise CacheValueError("malformed vector")
    return [float(v) for v in value]


def _number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _sha(value: object) -> str:
    if not isinstance(value, str) or len(value) != 64:
        raise CacheValueError("malformed sha256")
    return value


def purchases_digest_input(purchases: Sequence[Purchase] | None) -> list[list[object]] | None:
    """The purchase signals as they enter a list fingerprint, independent of their order."""
    if purchases is None:
        return None
    return sorted([p.event_id, p.tickets, p.last_purchased_at.isoformat()] for p in purchases)


def _reason_to_json(reason: Reason) -> dict[str, Any]:
    return {
        "kind": reason.kind,
        "event_id": reason.event_id,
        "event_name": reason.event_name,
        "terms": list(reason.terms),
    }


def _optional_text(value: object) -> str | None:
    return None if value is None else _text(value)


def _reason_from_json(item: object) -> Reason:
    if not isinstance(item, dict) or not isinstance(item.get("terms"), list):
        raise CacheValueError("malformed reason")
    return Reason(
        kind=_text(item.get("kind")),
        event_id=_optional_text(item.get("event_id")),
        event_name=_optional_text(item.get("event_name")),
        terms=tuple(_text(t) for t in item["terms"]),
    )


def recommendation_to_json(item: Recommendation) -> dict[str, Any]:
    return {
        "event": event_to_json(item.event),
        "score": item.score,
        "reasons": [_reason_to_json(r) for r in item.reasons],
    }


def recommendation_from_json(item: object) -> Recommendation:
    if not isinstance(item, dict) or not isinstance(item.get("reasons"), list):
        raise CacheValueError("malformed recommendation")
    score = item.get("score")
    if not _number(score) or not math.isfinite(score):  # type: ignore[arg-type]
        raise CacheValueError("malformed score")
    return Recommendation(
        event=event_from_json(item.get("event")),
        score=float(score),  # type: ignore[arg-type]
        reasons=tuple(_reason_from_json(r) for r in item["reasons"]),
    )
