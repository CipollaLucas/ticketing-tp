"""The 'embed the missing documents' step shared by the request path and the reindex."""

import pytest
from fakes import FakeEmbedding, FakeEmbeddingStore, make_event

from recommendations_service.application.embedding_keys import content_sha256, event_document
from recommendations_service.application.embedding_sync import (
    SyncReport,
    document_keys,
    embed_missing,
)
from recommendations_service.application.ports import EmbeddingKey

MODEL = "embeddinggemma:300m"


def events(count: int):
    return [make_event(n, f"Jazz {n}", description="blues") for n in range(1, count + 1)]


def test_document_keys_hash_the_raw_event_text_with_the_model():
    event = events(1)[0]
    keys, documents = document_keys(MODEL, [event])
    assert documents == {event.id: event_document(event)}
    assert keys == {event.id: EmbeddingKey(event.id, content_sha256(MODEL, event_document(event)))}


def test_only_missing_documents_are_embedded_and_counted():
    batch = events(5)
    embedding, store = FakeEmbedding(), FakeEmbeddingStore()
    keys, documents = document_keys(MODEL, batch)
    first = embed_missing(embedding, store, MODEL, {batch[0].id: keys[batch[0].id]}, documents)
    assert first == SyncReport(wanted=1, already_stored=0, embedded=1, failed=0, failure=None)

    report = embed_missing(embedding, store, MODEL, keys, documents)

    assert report == SyncReport(wanted=5, already_stored=1, embedded=4, failed=0, failure=None)
    assert embedding.texts("document")[1:] == [documents[e.id] for e in batch[1:]]
    assert len(store.rows) == 5


def test_a_second_pass_embeds_nothing_and_calls_no_provider():
    batch = events(3)
    embedding, store = FakeEmbedding(), FakeEmbeddingStore()
    keys, documents = document_keys(MODEL, batch)
    embed_missing(embedding, store, MODEL, keys, documents)
    calls = len(embedding.calls)

    report = embed_missing(embedding, store, MODEL, keys, documents)

    assert report == SyncReport(wanted=3, already_stored=3, embedded=0, failed=0, failure=None)
    assert len(embedding.calls) == calls


def test_batches_have_at_most_64_texts():
    batch = events(130)
    embedding, store = FakeEmbedding(), FakeEmbeddingStore()
    keys, documents = document_keys(MODEL, batch)
    embed_missing(embedding, store, MODEL, keys, documents)
    assert [len(texts) for texts, _ in embedding.calls] == [64, 64, 2]


def test_a_failed_batch_stops_keeps_what_was_stored_and_reports_the_rest_as_failed():
    batch = events(70)
    embedding, store = FakeEmbedding(), FakeEmbeddingStore()
    embedding.fail_from_call = 2
    keys, documents = document_keys(MODEL, batch)

    report = embed_missing(embedding, store, MODEL, keys, documents)

    assert report == SyncReport(
        wanted=70, already_stored=0, embedded=64, failed=6, failure="timeout"
    )
    assert len(store.rows) == 64


def test_a_provider_that_returns_the_wrong_count_is_a_failure():
    batch = events(2)
    store = FakeEmbeddingStore()

    class ShortEmbedding(FakeEmbedding):
        def embed(self, texts, kind):
            result = super().embed(texts, kind)
            return type(result).ok(list(result.vectors)[:1])

    keys, documents = document_keys(MODEL, batch)
    report = embed_missing(ShortEmbedding(), store, MODEL, keys, documents)
    assert (report.failure, report.embedded, report.failed) == ("count", 0, 2)
    assert store.rows == {}


def test_a_store_error_is_not_caught_here():
    store = FakeEmbeddingStore(errors={"existing_keys": ValueError("boom")})
    keys, documents = document_keys(MODEL, events(1))
    with pytest.raises(ValueError):
        embed_missing(FakeEmbedding(), store, MODEL, keys, documents)
