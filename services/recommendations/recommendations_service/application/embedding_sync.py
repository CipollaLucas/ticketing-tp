"""Embedding documents that have no stored vector yet (design D6): the request path and the
reindex warm-up share this module, so both address and embed events the same way."""

from recommendations_service.domain.embedding import EmbeddingPort


def provider_enabled(port: EmbeddingPort) -> bool:
    """False only when the provider says it is switched off by configuration (`enabled`).

    `enabled` is not part of the `EmbeddingPort` protocol, so a port that never heard of it
    (an older adapter, a test fake) counts as enabled and reports its failures through `embed`.
    """
    return getattr(port, "enabled", True) is not False
