"""The retrieval query of a chat turn (`stage-ii-event-chat` design D6, decision 3, option (d)).

Pure: `chat_query` and `catalog_vocabulary` of `domain/chat.py`, on the synthetic demo catalog
the spike compared the options on. The `event-chat` scenarios of "Earlier customer messages are
bounded data" are named after them; the HTTP tests check the same rule through the route.
"""

from datetime import UTC, datetime

import pytest

from demo import dataset
from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.chat import catalog_vocabulary, chat_query
from recommendations_service.domain.lexical import tokenize

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def demo_catalog() -> list[EventInfo]:
    events = []
    for e in dataset.EVENTS:
        start, end = dataset.schedule(e, NOW)
        events.append(
            EventInfo(e.key, e.name, e.venue, e.description, e.organizer, start, end_at=end)
        )
    return events


@pytest.fixture
def vocabulary() -> frozenset[str]:
    return catalog_vocabulary(demo_catalog())


def test_the_vocabulary_holds_the_lexical_tokens_of_the_events():
    event = EventInfo(
        "e1", "Noche de Jazz", "Teatro Colón", "Saxo y piano.", "owner-1", NOW, end_at=NOW
    )
    vocabulary = catalog_vocabulary([event])
    assert {"noche", "jazz", "teatro", "colon", "saxo", "piano"} <= vocabulary
    assert "de" not in vocabulary  # a stopword, as the lexical ranking drops it
    assert catalog_vocabulary([]) == frozenset()


# Scenario: Topic change
def test_topic_change(vocabulary: frozenset[str]):
    assert "teatro" in vocabulary
    query = chat_query("ahora quiero teatro", ["Busco jazz este finde"], vocabulary)
    assert query == "ahora quiero teatro"


# Scenario: Reference-only message
def test_reference_only_message(vocabulary: frozenset[str]):
    message = "¿Cuándo es y dónde?"
    assert not set(tokenize(message)) & vocabulary
    query = chat_query(message, ["Me interesa una charla de software"], vocabulary)
    assert "Me interesa una charla de software" in query
    assert message in query


# Scenario: Asking for more in words
def test_asking_for_more_in_words(vocabulary: frozenset[str]):
    assert not set(tokenize("Dame más")) & vocabulary
    query = chat_query("Dame más", ["Busco jazz"], vocabulary)
    assert "Busco jazz" in query
    assert "Dame más" in query


# Scenario: Reference that contains a catalog word
def test_reference_that_contains_a_catalog_word(vocabulary: frozenset[str]):
    assert any(e.venue == "Teatro La Parra" for e in demo_catalog())
    message = "¿Alguno en el Teatro La Parra?"
    query = chat_query(message, ["Busco stand-up"], vocabulary)
    assert query == message
    assert "stand-up" not in query


def test_only_the_latest_earlier_message_joins_the_query_and_it_comes_first(
    vocabulary: frozenset[str],
):
    history = ["Busco teatro", "Me interesa una charla de software"]
    query = chat_query("¿Cuándo es y dónde?", history, vocabulary)
    assert query == "Me interesa una charla de software ¿Cuándo es y dónde?"
    assert "teatro" not in query.lower()


def test_without_history_the_message_is_the_query(vocabulary: frozenset[str]):
    assert chat_query("Dame más", [], vocabulary) == "Dame más"


def test_a_catalog_word_is_matched_with_accents_and_case_folded():
    event = EventInfo("e1", "Fútbol femenino", "Cancha", "", "owner-1", NOW, end_at=NOW)
    vocabulary = catalog_vocabulary([event])
    assert chat_query("¿Hay FUTBOL?", ["Busco jazz"], vocabulary) == "¿Hay FUTBOL?"


def test_an_empty_catalog_joins_the_latest_earlier_message():
    assert chat_query("ahora quiero teatro", ["Busco jazz"], frozenset()) == (
        "Busco jazz ahora quiero teatro"
    )
