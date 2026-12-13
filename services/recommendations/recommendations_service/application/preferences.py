"""Read and replace a customer's preferences (customer-preferences spec).

The customer is the one Identity verified; no caller names another one. The text is never
logged and never in a repr: results hide it, and only fixed messages are logged.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from recommendations_service.application.auth import authenticate
from recommendations_service.application.cache import RequestCache, list_key
from recommendations_service.application.ports import (
    MAX_PREFERENCE_CHARS,
    CachePort,
    IdentityPort,
    PreferencesStorePort,
    PreferencesUnavailable,
)

ReadOutcome = Literal["ok", "unauthenticated", "denied", "unavailable"]
SaveOutcome = Literal["saved", "too_long", "invalid", "unauthenticated", "denied", "unavailable"]


@dataclass(frozen=True)
class PreferencesView:
    """`ok` with the text ("" if never saved) and the save time (None if never saved)."""

    outcome: ReadOutcome
    text: str = field(default="", repr=False)
    updated_at: datetime | None = None


@dataclass(frozen=True)
class PreferencesSaved:
    """`saved` with the stored text and time. `too_long` and `invalid` (422) store nothing."""

    outcome: SaveOutcome
    text: str = field(default="", repr=False)
    updated_at: datetime | None = None


def rejection(text: str) -> Literal["too_long", "invalid"] | None:
    """Why the text cannot be saved, checked before the store: over 500 characters, or a
    character PostgreSQL text cannot hold (NUL) or UTF-8 cannot encode (a lone surrogate)."""
    if len(text) > MAX_PREFERENCE_CHARS:
        return "too_long"
    if "\x00" in text:
        return "invalid"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        # The error quotes the text: it is dropped here, never raised or logged.
        return "invalid"
    return None


class ReadPreferences:
    def __init__(self, *, identity: IdentityPort, store: PreferencesStorePort) -> None:
        self._identity = identity
        self._store = store

    def __call__(self, access_token: str, request_id: str | None) -> PreferencesView:
        customer_id, failure = authenticate(self._identity, access_token, request_id)
        if customer_id is None:
            return PreferencesView(failure or "unavailable")
        try:
            record = self._store.get(customer_id)
        except PreferencesUnavailable:
            return PreferencesView("unavailable")
        if record is None:
            return PreferencesView("ok")
        return PreferencesView("ok", record.text, record.updated_at)


class SavePreferences:
    """Replace the preferences, then delete the customer's cached list (design D9).

    If the cache is down the delete is skipped: the list fingerprint holds the preferences'
    `updated_at`, so the old list still misses.
    """

    def __init__(
        self, *, identity: IdentityPort, store: PreferencesStorePort, cache: CachePort
    ) -> None:
        self._identity = identity
        self._store = store
        self._cache = cache

    def __call__(self, access_token: str, request_id: str | None, text: str) -> PreferencesSaved:
        customer_id, failure = authenticate(self._identity, access_token, request_id)
        if customer_id is None:
            return PreferencesSaved(failure or "unavailable")
        rejected = rejection(text)
        if rejected is not None:
            return PreferencesSaved(rejected)
        try:
            saved = self._store.save(customer_id, text)
        except (PreferencesUnavailable, ValueError):
            # ValueError: a customer ID that is not a UUID; the message holds no text.
            return PreferencesSaved("unavailable")
        if saved.outcome != "saved":
            return PreferencesSaved(saved.outcome)
        RequestCache(self._cache).delete(list_key(customer_id))
        return PreferencesSaved("saved", text, saved.updated_at)
