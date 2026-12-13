"""Embedding adapters (design D5): `openai-compatible` over httpx, and `disabled`."""

import logging
import math
from collections.abc import Sequence

import httpx

from recommendations_service import deadline
from recommendations_service.domain.embedding import (
    MAX_BATCH_SIZE,
    EmbeddingKind,
    EmbeddingPort,
    EmbeddingResult,
    Reason,
    apply_prompt,
)
from recommendations_service.settings import Settings

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 3.0


class DisabledEmbedding:
    """Always unavailable. CI and any environment without a model use it."""

    enabled = False

    def embed(self, texts: Sequence[str], kind: EmbeddingKind) -> EmbeddingResult:
        return EmbeddingResult.unavailable("disabled")


class OpenAICompatibleEmbedding:
    """`POST {base_url}/embeddings`: works with Ollama (`/v1`) and OpenAI, with no vendor SDK.

    The JSON body holds only the model and the texts. The API key, when set, goes in the
    Authorization header. Nothing is retried; a failure is an unavailable result.
    """

    enabled = True

    def __init__(
        self,
        base_url: str,
        model: str,
        dimensions: int,
        api_key: str = "",
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._url = base_url.rstrip("/") + "/embeddings"
        self._model = model
        self._dimensions = dimensions
        self._headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._timeout = timeout_seconds
        self._transport = transport

    def embed(self, texts: Sequence[str], kind: EmbeddingKind) -> EmbeddingResult:
        """Embed raw texts: `document_text(...)` for documents, the plain text for queries.

        The EmbeddingGemma task prompt is added here, once. Callers never pre-prefix, and the
        content hash of a stored vector is computed over the same raw text plus the model and
        the prompt version, so a prompt change is a new key.

        A header or body that cannot be encoded (a non-ASCII API key, a lone surrogate in a
        text) is a `transport_error`: nothing is sent, and the error, which would quote the key
        or the text, is dropped.
        """
        prompted = [apply_prompt(kind, text) for text in texts]
        vectors: list[list[float]] = []
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                for start in range(0, len(prompted), MAX_BATCH_SIZE):
                    batch = prompted[start : start + MAX_BATCH_SIZE]
                    # Inside a request deadline each batch gets what is left; none left is a timeout.
                    timeout = deadline.cap(self._timeout)
                    if timeout is None:
                        return self._failed("timeout")
                    result = self._embed_batch(client, batch, timeout)
                    if not result.available:
                        return result
                    vectors.extend(result.vectors)
        except httpx.TimeoutException:
            return self._failed("timeout")
        except (httpx.HTTPError, UnicodeError):
            return self._failed("transport_error")
        return EmbeddingResult.ok(vectors)

    def _embed_batch(
        self, client: httpx.Client, batch: list[str], timeout: float
    ) -> EmbeddingResult:
        response = client.post(
            self._url,
            json={"model": self._model, "input": batch},
            headers=self._headers,
            timeout=timeout,
        )
        if response.status_code != 200:
            return self._failed("http_status")
        vectors = self._parse(response, len(batch))
        if vectors is None:
            return self._failed("malformed_response")
        return EmbeddingResult.ok(vectors)

    def _parse(self, response: httpx.Response, expected: int) -> list[list[float]] | None:
        """Vectors in input order, or None when the body is not what was asked for."""
        try:
            data = response.json()["data"]
        except (ValueError, KeyError, TypeError):
            return None
        if not isinstance(data, list) or len(data) != expected:
            return None
        ordered: list[list[float] | None] = [None] * expected
        for position, item in enumerate(data):
            if not isinstance(item, dict):
                return None
            index = item.get("index", position)
            vector = item.get("embedding")
            if (
                not isinstance(index, int)
                or isinstance(index, bool)
                or not 0 <= index < expected
                or ordered[index] is not None
                or not isinstance(vector, list)
                or len(vector) != self._dimensions
                or not all(_finite_number(v) for v in vector)
            ):
                return None
            ordered[index] = [float(v) for v in vector]
        return [v for v in ordered if v is not None]

    @staticmethod
    def _failed(reason: Reason) -> EmbeddingResult:
        # Only the reason is logged: never the texts, the key or the response body.
        logger.warning("embedding provider unavailable: %s", reason)
        return EmbeddingResult.unavailable(reason)


def _finite_number(value: object) -> bool:
    """A JSON number that is not a boolean, NaN or an infinity (`1e400` parses as one)."""
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def build_embedding_port(settings: Settings) -> EmbeddingPort:
    if settings.embedding_provider == "disabled":
        return DisabledEmbedding()
    if settings.embedding_provider == "openai-compatible":
        return OpenAICompatibleEmbedding(
            base_url=settings.embedding_base_url,
            model=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
            api_key=settings.embedding_api_key,
            timeout_seconds=settings.embedding_timeout_seconds,
        )
    raise ValueError(f"unknown embedding provider: {settings.embedding_provider!r}")
