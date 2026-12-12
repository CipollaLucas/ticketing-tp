"""Why an event is recommended (design D4). Pure.

Reasons come in this order, and every item keeps at least one: `same_venue`, `same_organizer`,
`similar_to_purchase`, `matches_preferences`, `popular`, and `starting_soon` only when none of
the others applies. `popular` is never invented: the caller says whether the event has sales.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.lexical import venue_token

SAME_VENUE = "same_venue"
SAME_ORGANIZER = "same_organizer"
SIMILAR_TO_PURCHASE = "similar_to_purchase"
MATCHES_PREFERENCES = "matches_preferences"
POPULAR = "popular"
STARTING_SOON = "starting_soon"

MAX_PREFERENCE_TERMS = 3


@dataclass(frozen=True)
class Reason:
    kind: str
    event_id: str | None = None
    event_name: str | None = None
    terms: tuple[str, ...] = ()


def build_reasons(
    event: EventInfo,
    purchased: Sequence[EventInfo],
    nearest: tuple[EventInfo, float] | None,
    preference_tokens: Sequence[str],
    popular: bool,
) -> tuple[Reason, ...]:
    """The reasons for one item.

    `purchased` is the customer's purchased events, most relevant first; the first one that
    shares the venue or the organizer is named. `nearest` is the nearest purchased event by the
    item's strongest signal, with its similarity. `popular` is true only if the event has sales.
    """
    reasons: list[Reason] = []
    venue = venue_token(event.venue) if event.venue.strip() else None
    same_venue = next((p for p in purchased if venue and venue_token(p.venue) == venue), None)
    if same_venue:
        reasons.append(Reason(SAME_VENUE, same_venue.id, same_venue.name))
    same_owner = next((p for p in purchased if p.owner_id and p.owner_id == event.owner_id), None)
    if same_owner:
        reasons.append(Reason(SAME_ORGANIZER, same_owner.id, same_owner.name))
    if nearest is not None and nearest[1] > 0:
        reasons.append(Reason(SIMILAR_TO_PURCHASE, nearest[0].id, nearest[0].name))
    shared = _shared_terms(event, preference_tokens)
    if shared:
        reasons.append(Reason(MATCHES_PREFERENCES, terms=shared))
    if popular:
        reasons.append(Reason(POPULAR))
    return tuple(reasons) or (Reason(STARTING_SOON),)


def _shared_terms(event: EventInfo, preference_tokens: Sequence[str]) -> tuple[str, ...]:
    words = set(event.tokens)
    terms = dict.fromkeys(t for t in preference_tokens if t in words)
    return tuple(terms)[:MAX_PREFERENCE_TERMS]
