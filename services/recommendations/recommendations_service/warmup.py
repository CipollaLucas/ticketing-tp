"""Embedding warm-up at service start (hardening point 4).

With a cold model the first embedding takes far longer than the 3 s per-request timeout (about
26 s on a cold GPU Ollama, `spike-embeddings.md`), so the first user request would degrade. At
start the service sends ONE short query embedding with its own long timeout
(`embedding_warmup_timeout_seconds`), from a daemon thread:

- it never blocks startup, `/health` or a request, and a hung provider cannot hold the process;
- a failure is only logged: the reason, or the exception type; never the text, the key, the URL
  or an error message;
- it is skipped when the provider is `disabled` or the warm-up timeout is zero or less;
- it uses its own provider instance, so the per-request timeout and the degraded behaviour do
  not change.

Ollama unloads an idle model after its keep-alive (5 minutes by default), so the warm-up helps
the first request after a start, not one after a long idle.
"""

import logging
import threading

from recommendations_service.adapters.embedding import build_embedding_port
from recommendations_service.application.embedding_sync import provider_enabled
from recommendations_service.domain.embedding import QUERY, EmbeddingPort
from recommendations_service.settings import Settings

logger = logging.getLogger("recommendations.warmup")
logger.setLevel(logging.INFO)
if not logger.handlers:
    logger.addHandler(logging.StreamHandler())

WARMUP_TEXT = "ping"


def warmup_port(settings: Settings) -> EmbeddingPort:
    """The configured provider with the warm-up timeout instead of the per-request one."""
    return build_embedding_port(
        settings.model_copy(
            update={"embedding_timeout_seconds": settings.embedding_warmup_timeout_seconds}
        )
    )


def warm_up(port: EmbeddingPort) -> bool:
    """Send the one request. True when the provider answered. Never raises."""
    if not provider_enabled(port):
        return False
    try:
        result = port.embed([WARMUP_TEXT], QUERY)
    except Exception as error:  # noqa: BLE001 - best effort: nothing may escape the thread
        logger.warning("embedding warm-up failed: %s", type(error).__name__)
        return False
    if not result.available:
        logger.warning("embedding warm-up unavailable: %s", result.reason)
        return False
    logger.info("embedding warm-up done: the model is ready")
    return True


def start_warmup(settings: Settings, port: EmbeddingPort | None = None) -> threading.Thread | None:
    """Start the warm-up in a daemon thread and return it, or None when it is skipped."""
    if settings.embedding_provider == "disabled" or settings.embedding_warmup_timeout_seconds <= 0:
        return None
    provider = port if port is not None else warmup_port(settings)
    thread = threading.Thread(target=warm_up, args=(provider,), name="embedding-warmup", daemon=True)
    thread.start()
    return thread
