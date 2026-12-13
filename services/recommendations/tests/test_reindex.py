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
from recommendations_service.adapters.embedding import DisabledEmbedding
from recommendations_service.application.embedding_sync import document_keys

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
