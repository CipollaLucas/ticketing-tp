"""`python -m recommendations_service.reindex`: the warm-up that embeds the whole catalog.

Fake ports, no network and no database. The CLI wiring is checked through `main` with the
build functions replaced, and through a real subprocess for the disabled provider.
"""

import io
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fakes import FakeCatalog, FakeEmbedding, FakeEmbeddingStore, make_event
from sqlalchemy.exc import OperationalError

from recommendations_service import reindex
from recommendations_service.adapters.embedding import DisabledEmbedding, OpenAICompatibleEmbedding
from recommendations_service.application.embedding_sync import document_keys
from recommendations_service.domain.embedding import EmbeddingResult
from recommendations_service.settings import Settings

MODEL = "embeddinggemma:300m"
SERVICE_DIR = Path(__file__).resolve().parents[1]


def catalog_of(count: int) -> FakeCatalog:
    return FakeCatalog(
        [
            make_event(n, f"Jazz secreto {n}", venue="Sala Privada", description="blues", days=n)
            for n in range(1, count + 1)
        ]
    )


def run(catalog, embedding, store) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = reindex.run(catalog, embedding, store, MODEL, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def test_the_first_run_embeds_the_whole_catalog_and_the_second_embeds_nothing():
    catalog, embedding, store = catalog_of(5), FakeEmbedding(), FakeEmbeddingStore()

    code, out, _ = run(catalog, embedding, store)
    assert code == 0
    assert "events seen: 5" in out and "embedded: 5" in out and "already stored: 0" in out
    assert len(store.rows) == 5
    calls_after_first = len(embedding.calls)

    code, out, _ = run(catalog, embedding, store)

    assert code == 0
    assert "events seen: 5" in out and "embedded: 0" in out and "already stored: 5" in out
    assert "failed: 0" in out
    assert len(embedding.calls) == calls_after_first  # the provider was not called again
    assert len(store.rows) == 5


def test_only_the_missing_events_are_embedded_after_the_catalog_grows():
    catalog, embedding, store = catalog_of(3), FakeEmbedding(), FakeEmbeddingStore()
    run(catalog, embedding, store)
    catalog.events.append(make_event(9, "Nuevo evento", days=9))

    code, out, _ = run(catalog, embedding, store)

    assert code == 0
    assert "events seen: 4" in out and "embedded: 1" in out and "already stored: 3" in out
    assert embedding.texts("document")[-1].startswith("Nuevo evento")


def test_the_events_are_stored_under_the_same_content_keys_as_the_request_path():
    catalog, embedding, store = catalog_of(3), FakeEmbedding(), FakeEmbeddingStore()
    run(catalog, embedding, store)
    keys, _ = document_keys(MODEL, catalog.events)
    assert {key for _, key in store.rows} == set(keys.values())


def test_batches_have_at_most_64_texts():
    catalog, embedding, store = catalog_of(130), FakeEmbedding(), FakeEmbeddingStore()
    run(catalog, embedding, store)
    assert [len(texts) for texts, _ in embedding.calls] == [64, 64, 2]


def test_a_disabled_provider_exits_non_zero_without_asking_the_catalog():
    catalog, store = catalog_of(2), FakeEmbeddingStore()
    code, _out, err = run(catalog, DisabledEmbedding(), store)
    assert code != 0
    assert "disabled" in err
    assert catalog.list_calls == [] and store.calls == []


def test_an_unavailable_catalog_exits_non_zero_and_embeds_nothing():
    catalog, embedding, store = catalog_of(2), FakeEmbedding(), FakeEmbeddingStore()
    catalog.outcome = "unavailable"
    code, _out, err = run(catalog, embedding, store)
    assert code != 0
    assert "catalog" in err
    assert embedding.calls == [] and store.rows == {}


def test_a_provider_that_fails_exits_non_zero_reports_the_rest_and_a_rerun_finishes():
    catalog, embedding, store = catalog_of(70), FakeEmbedding(), FakeEmbeddingStore()
    embedding.fail_from_call = 2

    code, out, err = run(catalog, embedding, store)

    assert code != 0
    assert "embedded: 64" in out and "failed: 6" in out
    assert "timeout" in err
    assert len(store.rows) == 64

    embedding.fail_from_call = None
    code, out, _ = run(catalog, embedding, store)
    assert code == 0
    assert "embedded: 6" in out and "already stored: 64" in out and "failed: 0" in out
    assert len(store.rows) == 70


def test_a_store_failure_exits_non_zero_and_prints_only_the_error_type():
    secret = "dsn-password-4711"
    catalog, embedding = catalog_of(2), FakeEmbedding()
    store = FakeEmbeddingStore(
        errors={"existing_keys": OperationalError("SELECT 1", {"p": secret}, Exception(secret))}
    )
    code, out, err = run(catalog, embedding, store)
    assert code != 0
    assert "OperationalError" in err
    assert secret not in out + err
    assert embedding.calls == []


def test_nothing_private_is_printed_only_counts():
    catalog, embedding, store = catalog_of(3), FakeEmbedding(), FakeEmbeddingStore()
    embedding.reason = "timeout"  # also exercises the failure message
    _, out, err = run(catalog, embedding, store)
    printed = out + err
    assert "secreto" not in printed and "Sala Privada" not in printed
    assert "0.05" not in printed and "[" not in printed  # no vector, no list of texts


def test_an_empty_catalog_is_a_successful_run_with_nothing_to_embed():
    code, out, _ = run(FakeCatalog([]), FakeEmbedding(), FakeEmbeddingStore())
    assert code == 0 and "events seen: 0" in out and "embedded: 0" in out


def test_main_builds_the_adapters_from_the_settings_and_returns_the_exit_code(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    catalog, embedding, store = catalog_of(2), FakeEmbedding(), FakeEmbeddingStore()
    disposed: list[bool] = []

    class Engine:
        def dispose(self) -> None:
            disposed.append(True)

    monkeypatch.setattr(reindex, "build_engine", lambda settings: Engine())
    monkeypatch.setattr(reindex, "build_catalog", lambda settings: catalog)
    monkeypatch.setattr(reindex, "build_embedding_port", lambda settings: embedding)
    monkeypatch.setattr(reindex, "PgEmbeddingStore", lambda engine: store)

    assert reindex.main([]) == 0
    assert "embedded: 2" in capsys.readouterr().out
    assert disposed == [True]
    assert reindex.main([]) == 0
    assert "embedded: 0" in capsys.readouterr().out


def test_an_unknown_provider_exits_non_zero_with_the_message_only(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "nope")
    assert reindex.main([]) != 0
    assert "unknown embedding provider" in capsys.readouterr().err


def test_python_dash_m_with_the_provider_disabled_exits_non_zero():
    env = {**os.environ, "EMBEDDING_PROVIDER": "disabled"}
    done = subprocess.run(
        [sys.executable, "-m", "recommendations_service.reindex"],
        cwd=SERVICE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert done.returncode != 0
    assert "disabled" in done.stderr


def test_reindex_uses_its_own_long_timeout_and_the_request_one_is_unchanged():
    settings = Settings(embedding_provider="openai-compatible")
    port = reindex.reindex_port(settings)
    assert isinstance(port, OpenAICompatibleEmbedding)
    assert port._timeout == 60.0  # a loaded CPU needs far longer than the 3 s per-request limit
    assert settings.embedding_reindex_timeout_seconds == 60.0
    assert settings.embedding_timeout_seconds == 3.0  # the per-request timeout is not touched


def test_the_reindex_timeout_is_configurable(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "openai-compatible")
    monkeypatch.setenv("EMBEDDING_REINDEX_TIMEOUT_SECONDS", "120")
    port = reindex.reindex_port(Settings())
    assert isinstance(port, OpenAICompatibleEmbedding)
    assert port._timeout == 120.0


def test_main_gives_the_provider_the_reindex_timeout_not_the_request_one(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    seen: list[float] = []

    def fake_port(settings: Settings) -> FakeEmbedding:
        seen.append(settings.embedding_timeout_seconds)
        return FakeEmbedding()

    class Engine:
        def dispose(self) -> None:
            pass

    monkeypatch.setenv("EMBEDDING_REINDEX_TIMEOUT_SECONDS", "45")
    monkeypatch.setattr(reindex, "build_engine", lambda settings: Engine())
    monkeypatch.setattr(reindex, "build_catalog", lambda settings: catalog_of(1))
    monkeypatch.setattr(reindex, "build_embedding_port", fake_port)
    monkeypatch.setattr(reindex, "PgEmbeddingStore", lambda engine: FakeEmbeddingStore())

    assert reindex.main([]) == 0
    assert seen == [45.0]
    assert "embedded: 1" in capsys.readouterr().out


def test_a_slow_provider_that_the_request_timeout_would_cut_completes_under_the_reindex_one():
    """A provider that answers in 10 s: the 3 s per-request timeout fails every batch, the
    reindex timeout lets the run finish (QA F-QA-04). The fake provider enforces its timeout."""
    answer_takes = 10.0

    class SlowProvider(FakeEmbedding):
        def __init__(self, timeout: float) -> None:
            super().__init__()
            self.timeout = timeout

        def embed(self, texts, kind):
            if self.timeout < answer_takes:
                return EmbeddingResult.unavailable("timeout")
            return super().embed(texts, kind)

    cut = run(catalog_of(3), SlowProvider(3.0), FakeEmbeddingStore())
    assert cut[0] != 0 and "failed: 3" in cut[1]
    store = FakeEmbeddingStore()
    done = run(catalog_of(3), SlowProvider(Settings().embedding_reindex_timeout_seconds), store)
    assert done[0] == 0 and "embedded: 3" in done[1]
    assert len(store.rows) == 3
