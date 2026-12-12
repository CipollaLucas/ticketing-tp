"""Read and save preferences (customer-preferences spec), with fakes of every port."""

import logging
from datetime import timedelta

import pytest
from fakes import (
    CUSTOMER,
    ORGANIZER_TOKEN,
    REQUEST_ID,
    TOKEN,
    FakeCache,
    FakeClock,
    FakeIdentity,
    FakePreferences,
)

from recommendations_service.adapters.null_cache import NullCache
from recommendations_service.application.cache import LIST_TTL_SECONDS, list_key
from recommendations_service.application.ports import CachePort, PreferenceRecord
from recommendations_service.application.preferences import ReadPreferences, SavePreferences

SECRET_TEXT = "jazz, blues and independent theatre"


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def identity() -> FakeIdentity:
    return FakeIdentity()


@pytest.fixture
def store(clock: FakeClock) -> FakePreferences:
    return FakePreferences(clock)


@pytest.fixture
def cache(clock: FakeClock) -> FakeCache:
    return FakeCache(clock)


@pytest.fixture
def read(identity: FakeIdentity, store: FakePreferences) -> ReadPreferences:
    return ReadPreferences(identity=identity, store=store)


@pytest.fixture
def save(identity: FakeIdentity, store: FakePreferences, cache: FakeCache) -> SavePreferences:
    return SavePreferences(identity=identity, store=store, cache=cache)


def test_cache_adapters_satisfy_the_port(clock: FakeClock):
    assert isinstance(NullCache(), CachePort)
    assert isinstance(FakeCache(clock), CachePort)


def test_null_cache_always_misses_and_drops_writes():
    cache = NullCache()
    cache.set("k", "v", 60)
    assert cache.get("k") is None
    cache.delete("k")


# Scenario: No preferences yet
def test_no_preferences_yet_is_empty_text_and_no_update_time(read: ReadPreferences):
    view = read(TOKEN, REQUEST_ID)
    assert (view.outcome, view.text, view.updated_at) == ("ok", "", None)


# Scenario: Save and read back
def test_save_and_read_back(
    read: ReadPreferences, save: SavePreferences, clock: FakeClock, identity: FakeIdentity
):
    saved = save(TOKEN, REQUEST_ID, SECRET_TEXT)
    clock.advance(30)
    view = read(TOKEN, REQUEST_ID)

    saved_at = clock.now - timedelta(seconds=30)
    assert (saved.outcome, saved.text, saved.updated_at) == ("saved", SECRET_TEXT, saved_at)
    assert (view.outcome, view.text, view.updated_at) == ("ok", SECRET_TEXT, saved.updated_at)
    assert [rid for _, rid in identity.calls] == [REQUEST_ID, REQUEST_ID]


# Scenario: Text too long
def test_text_too_long_is_rejected_and_the_saved_preferences_stay(
    read: ReadPreferences, save: SavePreferences, store: FakePreferences
):
    save(TOKEN, REQUEST_ID, SECRET_TEXT)
    store.saves.clear()

    result = save(TOKEN, REQUEST_ID, "x" * 501)

    assert result.outcome == "too_long"
    assert store.saves == []  # rejected before the store
    assert read(TOKEN, REQUEST_ID).text == SECRET_TEXT


def test_exactly_500_characters_are_accepted(save: SavePreferences):
    assert save(TOKEN, REQUEST_ID, "é" * 500).outcome == "saved"


@pytest.mark.parametrize("text", ["nul \x00 inside", "lone surrogate \ud800"])
def test_text_the_store_cannot_hold_is_invalid_and_stores_nothing(
    save: SavePreferences, store: FakePreferences, text: str
):
    result = save(TOKEN, REQUEST_ID, text)
    assert result.outcome == "invalid"
    assert store.saves == []
    assert store.records == {}


# Scenario: Account without the customer role
def test_a_non_customer_reads_nothing_and_stores_nothing(
    read: ReadPreferences, save: SavePreferences, store: FakePreferences, cache: FakeCache
):
    assert read(ORGANIZER_TOKEN, REQUEST_ID).outcome == "denied"
    assert save(ORGANIZER_TOKEN, REQUEST_ID, SECRET_TEXT).outcome == "denied"
    assert store.saves == []
    assert cache.calls == []


# Scenario: Missing or rejected bearer
@pytest.mark.parametrize("token", ["", "rejected-token"])
def test_a_missing_or_rejected_bearer_reads_nothing_and_stores_nothing(
    read: ReadPreferences, save: SavePreferences, store: FakePreferences, token: str
):
    assert read(token, REQUEST_ID).outcome == "unauthenticated"
    assert save(token, REQUEST_ID, SECRET_TEXT).outcome == "unauthenticated"
    assert store.saves == []


def test_identity_unavailable_is_unavailable_and_stores_nothing(
    read: ReadPreferences, save: SavePreferences, store: FakePreferences, identity: FakeIdentity
):
    identity.down = True
    assert read(TOKEN, REQUEST_ID).outcome == "unavailable"
    assert save(TOKEN, REQUEST_ID, SECRET_TEXT).outcome == "unavailable"
    assert store.saves == []


def test_a_storage_failure_is_unavailable_not_an_exception(
    read: ReadPreferences, save: SavePreferences, store: FakePreferences, cache: FakeCache
):
    store.fail = True
    assert read(TOKEN, REQUEST_ID).outcome == "unavailable"
    assert save(TOKEN, REQUEST_ID, SECRET_TEXT).outcome == "unavailable"
    assert cache.ops("delete") == []


# Requirement: Saved preferences apply to the next recommendation (the DEL half)
def test_saving_deletes_the_cached_list_of_that_customer_only(
    save: SavePreferences, cache: FakeCache
):
    cache.set(list_key(CUSTOMER), "{}", LIST_TTL_SECONDS)
    cache.set(list_key("someone-else"), "{}", LIST_TTL_SECONDS)

    save(TOKEN, REQUEST_ID, SECRET_TEXT)

    assert cache.get(list_key(CUSTOMER)) is None
    assert cache.get(list_key("someone-else")) == "{}"
    assert cache.ops("delete") == [list_key(CUSTOMER)]


def test_a_rejected_save_deletes_nothing(save: SavePreferences, cache: FakeCache):
    save(TOKEN, REQUEST_ID, "x" * 501)
    assert cache.ops("delete") == []


def test_saving_with_the_cache_down_still_saves(
    save: SavePreferences, cache: FakeCache, store: FakePreferences
):
    cache.fail = True
    result = save(TOKEN, REQUEST_ID, SECRET_TEXT)
    assert result.outcome == "saved"
    assert store.records[CUSTOMER].text == SECRET_TEXT


# Requirement: Preference text stays private (the use-case half of "Logs omit the text")
def test_the_preference_text_is_never_logged_nor_in_the_result_repr(
    read: ReadPreferences,
    save: SavePreferences,
    store: FakePreferences,
    cache: FakeCache,
    caplog: pytest.LogCaptureFixture,
):
    with caplog.at_level(logging.DEBUG):
        saved = save(TOKEN, REQUEST_ID, SECRET_TEXT)
        view = read(TOKEN, REQUEST_ID)
        too_long = save(TOKEN, REQUEST_ID, SECRET_TEXT * 20)
        invalid = save(TOKEN, REQUEST_ID, SECRET_TEXT + "\ud800")
        cache.fail = True
        save(TOKEN, REQUEST_ID, SECRET_TEXT)
        store.fail = True
        save(TOKEN, REQUEST_ID, SECRET_TEXT)
        read(TOKEN, REQUEST_ID)
    assert "jazz" not in caplog.text
    for result in (saved, view, too_long, invalid, store.records[CUSTOMER]):
        assert "jazz" not in repr(result)
    assert isinstance(store.records[CUSTOMER], PreferenceRecord)
