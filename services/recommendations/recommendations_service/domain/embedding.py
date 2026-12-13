"""Embedding port (design D5): pure types, no HTTP client and no framework.

`EmbeddingPort.embed(texts, kind)` never raises for provider problems. Any failure is
reported as an unavailable `EmbeddingResult`, so the caller can degrade the semantic signal.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

EmbeddingKind = Literal["document", "query"]
DOCUMENT: EmbeddingKind = "document"
QUERY: EmbeddingKind = "query"

# Why an embedding call has no vectors. `disabled` is configuration; the rest are failures.
Reason = Literal["disabled", "timeout", "transport_error", "http_status", "malformed_response"]

MAX_BATCH_SIZE = 64

# EmbeddingGemma task prompts. A document is `title: {name} | text: {venue}. {description}`.
DOCUMENT_PROMPT_PREFIX = "title: "
QUERY_PROMPT_PREFIX = "task: search result | query: "


@dataclass(frozen=True)
class EmbeddingResult:
    """Vectors in input order, or none plus the reason they are unavailable."""

    vectors: tuple[list[float], ...] = ()
    reason: Reason | None = None

    @property
    def available(self) -> bool:
        return self.reason is None

    @classmethod
    def ok(cls, vectors: Sequence[list[float]]) -> "EmbeddingResult":
        return cls(vectors=tuple(vectors))

    @classmethod
    def unavailable(cls, reason: Reason) -> "EmbeddingResult":
        return cls(reason=reason)


@runtime_checkable
class EmbeddingPort(Protocol):
    def embed(self, texts: Sequence[str], kind: EmbeddingKind) -> EmbeddingResult:
        """Embed the texts. Never raises: failures come back as an unavailable result."""
        ...


def document_text(name: str, venue: str, description: str) -> str:
    """The event text that is sent as a document (the `title: ` prompt is added by `apply_prompt`)."""
    return f"{name} | text: {venue}. {description}"


def apply_prompt(kind: EmbeddingKind, text: str) -> str:
    """Prefix the text with the EmbeddingGemma task prompt for its kind."""
    prefix = DOCUMENT_PROMPT_PREFIX if kind == DOCUMENT else QUERY_PROMPT_PREFIX
    return prefix + text
