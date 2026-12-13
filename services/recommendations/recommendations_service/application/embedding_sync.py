"""Embedding the documents that have no stored vector yet (design D6).

The request path and the reindex warm-up share this module, so both address and embed events
the same way: one place computes the content address (`content_sha256`) and one function embeds
only what the store lacks, in batches of at most 64.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from recommendations_service.application.embedding_keys import content_sha256, event_document
from recommendations_service.application.ports import (
    EmbeddingKey,
    EmbeddingRow,
    EmbeddingStorePort,
)
from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.embedding import (
    DOCUMENT,
    MAX_BATCH_SIZE,
    EmbeddingPort,
)


def provider_enabled(port: EmbeddingPort) -> bool:
    """False only when the provider says it is switched off by configuration (`enabled`).

    `enabled` is not part of the `EmbeddingPort` protocol, so a port that never heard of it
    (an older adapter, a test fake) counts as enabled and reports its failures through `embed`.
    """
    return getattr(port, "enabled", True) is not False


def document_keys(
    model: str, events: Sequence[EventInfo]
) -> tuple[dict[str, EmbeddingKey], dict[str, str]]:
    """The content address and the raw text to embed, by event ID."""
    documents = {e.id: event_document(e) for e in events}
    keys = {i: EmbeddingKey(i, content_sha256(model, text)) for i, text in documents.items()}
    return keys, documents


@dataclass(frozen=True)
class SyncReport:
    """What `embed_missing` did. `failure` is the provider's reason (`timeout`, `disabled`, ...)
    or `count` when it answered with another number of vectors; None when everything worked."""

    wanted: int
    already_stored: int
    embedded: int
    failed: int
    failure: str | None = None


def embed_missing(
    embeddings: EmbeddingPort,
    store: EmbeddingStorePort,
    model: str,
    keys: Mapping[str, EmbeddingKey],
    documents: Mapping[str, str],
) -> SyncReport:
    """Embed and store only the vectors that are missing, in batches of at most 64.

    Nothing is retried: the first failed batch stops, and what was stored stays. A store error
    is not caught here: the caller maps it (the use case degrades the signal, the reindex exits).
    """
    wanted = list(dict.fromkeys(keys.values()))
    existing = store.existing_keys(model, wanted)
    texts = {keys[i]: documents[i] for i in keys}
    missing = [k for k in wanted if k not in existing]
    embedded = 0
    for start in range(0, len(missing), MAX_BATCH_SIZE):
        batch = missing[start : start + MAX_BATCH_SIZE]
        result = embeddings.embed([texts[k] for k in batch], DOCUMENT)
        if not result.available or len(result.vectors) != len(batch):
            failure = result.reason or "count"
            return SyncReport(
                len(wanted), len(wanted) - len(missing), embedded, len(missing) - embedded, failure
            )
        rows = [EmbeddingRow(k, v) for k, v in zip(batch, result.vectors, strict=True)]
        store.insert(model, rows)
        embedded += len(batch)
    return SyncReport(len(wanted), len(wanted) - len(missing), embedded, 0)
