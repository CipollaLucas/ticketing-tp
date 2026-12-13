"""The embedding warm-up at service start (hardening point 4).

A cold GPU Ollama needs about 26 s for its first embedding (spike-embeddings.md), far over the
3 s per-request timeout, so the first user request would degrade. At start the service sends ONE
short embedding request, with its own long timeout, from a background thread: it never blocks
startup or `/health`, a failure is only logged (the reason, never a text, a key or an error
message), and nothing changes for the per-request timeout or the degraded behaviour.
"""

import logging
import threading
from collections.abc import Sequence

import pytest
from fastapi.testclient import TestClient

from recommendations_service.adapters.embedding import OpenAICompatibleEmbedding
from recommendations_service.domain.embedding import (
    QUERY,
    EmbeddingKind,
    EmbeddingResult,
)
from recommendations_service.main import create_app
from recommendations_service.settings import Settings
from recommendations_service.warmup import WARMUP_TEXT, start_warmup, warm_up, warmup_port

ENABLED = Settings(embedding_provider="openai-compatible", embedding_api_key="sk-secret-key")


class RecordingProvider:
    enabled = True

    def __init__(self, result: EmbeddingResult | Exception | None = None) -> None:
        self.result = result if result is not None else EmbeddingResult.ok([[0.1, 0.2]])
        self.calls: list[tuple[list[str], EmbeddingKind]] = []
        self.done = threading.Event()

    def embed(self, texts: Sequence[str], kind: EmbeddingKind) -> EmbeddingResult:
        self.calls.append((list(texts), kind))
        self.done.set()
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def finish(thread: threading.Thread | None) -> None:
    assert thread is not None
    thread.join(timeout=5)
    assert not thread.is_alive()


def test_warm_up_sends_one_short_query_embedding(caplog: pytest.LogCaptureFixture):
    provider = RecordingProvider()
    with caplog.at_level(logging.INFO, logger="recommendations.warmup"):
        assert warm_up(provider) is True
    assert provider.calls == [([WARMUP_TEXT], QUERY)]
    assert len(WARMUP_TEXT) <= 20
    assert "ready" in caplog.text


def test_a_failed_warm_up_is_logged_with_its_reason_and_returns_false(
    caplog: pytest.LogCaptureFixture,
):
    provider = RecordingProvider(EmbeddingResult.unavailable("timeout"))
    with caplog.at_level(logging.INFO, logger="recommendations.warmup"):
        assert warm_up(provider) is False
    assert "timeout" in caplog.text
    assert WARMUP_TEXT not in caplog.text


def test_a_provider_that_raises_never_raises_out_and_its_message_is_not_logged(
    caplog: pytest.LogCaptureFixture,
):
    provider = RecordingProvider(RuntimeError("boom sk-secret-key http://internal/v1"))
    with caplog.at_level(logging.INFO, logger="recommendations.warmup"):
        assert warm_up(provider) is False
    assert "RuntimeError" in caplog.text
    assert "sk-secret-key" not in caplog.text
    assert "internal" not in caplog.text
    assert "Traceback" not in caplog.text


def test_a_disabled_provider_is_not_called():
    class Off(RecordingProvider):
        enabled = False

    provider = Off()
    assert warm_up(provider) is False
    assert provider.calls == []


def test_start_warmup_runs_it_in_a_background_daemon_thread():
    provider = RecordingProvider()
    thread = start_warmup(ENABLED, port=provider)
    assert thread is not None and thread.daemon  # a hung provider cannot hold the process
    finish(thread)
    assert provider.calls == [([WARMUP_TEXT], QUERY)]


def test_start_warmup_is_skipped_when_the_provider_is_disabled():
    provider = RecordingProvider()
    assert start_warmup(Settings(embedding_provider="disabled"), port=provider) is None
    assert provider.calls == []


def test_start_warmup_is_skipped_when_its_timeout_is_zero():
    provider = RecordingProvider()
    settings = ENABLED.model_copy(update={"embedding_warmup_timeout_seconds": 0})
    assert start_warmup(settings, port=provider) is None
    assert provider.calls == []


def test_the_warm_up_provider_has_the_long_timeout_and_the_request_one_is_unchanged():
    settings = Settings(embedding_provider="openai-compatible")
    port = warmup_port(settings)
    assert isinstance(port, OpenAICompatibleEmbedding)
    assert port._timeout == 60.0
    assert settings.embedding_warmup_timeout_seconds == 60.0
    assert settings.embedding_timeout_seconds == 3.0  # the per-request timeout is not touched


def test_the_warm_up_timeout_is_configurable():
    settings = Settings(embedding_provider="openai-compatible", embedding_warmup_timeout_seconds=90)
    port = warmup_port(settings)
    assert isinstance(port, OpenAICompatibleEmbedding)
    assert port._timeout == 90.0


def test_a_slow_warm_up_does_not_block_startup_or_health():
    release = threading.Event()

    class Slow(RecordingProvider):
        def embed(self, texts: Sequence[str], kind: EmbeddingKind) -> EmbeddingResult:
            self.calls.append((list(texts), kind))
            self.done.set()
            release.wait(timeout=10)  # a cold model: the call is still running
            return EmbeddingResult.ok([[0.1]])

    provider = Slow()
    app = create_app(ENABLED, warmup_port=provider)
    try:
        with TestClient(app) as client:  # entering the lifespan must not wait for the warm-up
            assert provider.done.wait(timeout=5), "the warm-up did not start"
            assert not release.is_set()
            response = client.get("/health")
            assert response.status_code == 200
            assert response.json() == {"status": "ok"}
    finally:
        release.set()


def test_the_app_starts_the_warm_up_once_when_the_provider_is_enabled():
    provider = RecordingProvider()
    with TestClient(create_app(ENABLED, warmup_port=provider)):
        assert provider.done.wait(timeout=5)
    assert len(provider.calls) == 1


def test_the_app_does_not_warm_up_a_disabled_provider():
    provider = RecordingProvider()
    with TestClient(create_app(Settings(embedding_provider="disabled"), warmup_port=provider)):
        pass
    assert provider.calls == []


def test_a_failing_warm_up_leaves_the_app_healthy():
    provider = RecordingProvider(RuntimeError("down"))
    with TestClient(create_app(ENABLED, warmup_port=provider)) as client:
        assert provider.done.wait(timeout=5)
        assert client.get("/health").status_code == 200
