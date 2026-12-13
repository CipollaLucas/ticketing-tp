"""Content addresses of event embeddings (design D6), shared by the use case and the reindex.

The provider adapter adds the EmbeddingGemma task prompt, so callers embed the RAW text:
`document_text(name, venue, description)` for an event, the plain text for a preference. The
key hashes that raw text with the model and the prompt version: a changed description, model
or prompt is a new key, and a stale vector is never read.
"""

from recommendations_service.application.codec import digest
from recommendations_service.domain.catalog import EventInfo
from recommendations_service.domain.embedding import document_text

# Bump when the task prompts or `document_text` change (domain/embedding.py).
PROMPT_VERSION = "embeddinggemma-task-prompts-v1"


def event_document(event: EventInfo) -> str:
    """The raw text embedded for an event: no task prompt, the adapter adds it."""
    return document_text(event.name, event.venue, event.description)


def content_sha256(model: str, raw_text: str) -> str:
    """sha256 over the model, the prompt version and the raw text (canonical JSON, unambiguous)."""
    return digest([model, PROMPT_VERSION, raw_text])
