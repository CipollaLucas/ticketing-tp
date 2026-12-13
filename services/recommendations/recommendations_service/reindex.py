"""Warm-up CLI (design D1, D6; ADR-0016): `python -m recommendations_service.reindex`.

Embeds the whole public catalog (at most 500 events) so the first demo request does not pay the
embedding cost. It builds the same adapters as the service from `Settings`, reads the catalog
through the Events adapter and embeds only the documents the store lacks (same content keys as
the request path, batches of at most 64), so a second run embeds nothing.

Output is one summary line on stdout: events seen, already stored, embedded and failed. Nothing
else is printed: no event text, no preference text, no token, no vector, and for a store error
only the exception type (its message could quote a connection string).

Each embedding request uses `embedding_reindex_timeout_seconds` (60 s by default), not the 3 s
per-request timeout: on a loaded CPU a batch takes longer than that and every batch would fail.

Exit status: 0 done; 1 the provider is disabled, misconfigured or failed (a partial run keeps
what it stored); 2 the catalog is unavailable; 3 the embedding store is unavailable.
"""

import argparse
import logging
import sys
from collections.abc import Sequence
from typing import TextIO

from recommendations_service.adapters.embedding import build_embedding_port
from recommendations_service.adapters.pg_store import PgEmbeddingStore
from recommendations_service.application.embedding_sync import (
    SyncReport,
    document_keys,
    embed_missing,
    provider_enabled,
)
from recommendations_service.application.ports import CatalogPort, EmbeddingStorePort
from recommendations_service.composition import build_catalog, build_engine
from recommendations_service.domain.embedding import EmbeddingPort
from recommendations_service.settings import Settings

EXIT_OK = 0
EXIT_PROVIDER = 1
EXIT_CATALOG = 2
EXIT_STORE = 3


def reindex_port(settings: Settings) -> EmbeddingPort:
    """The configured provider with the reindex timeout instead of the per-request one."""
    return build_embedding_port(
        settings.model_copy(
            update={"embedding_timeout_seconds": settings.embedding_reindex_timeout_seconds}
        )
    )


def _summary(seen: int, report: SyncReport) -> str:
    return (
        f"reindex: events seen: {seen}, already stored: {report.already_stored}, "
        f"embedded: {report.embedded}, failed: {report.failed}"
    )


def run(
    catalog: CatalogPort,
    embeddings: EmbeddingPort,
    store: EmbeddingStorePort,
    model: str,
    *,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    """Embed every catalog event that has no vector for `model`; return the exit status."""
    out = out or sys.stdout
    err = err or sys.stderr
    if not provider_enabled(embeddings):
        print("reindex: the embedding provider is disabled; nothing to embed", file=err)
        return EXIT_PROVIDER
    result = catalog.list_events(None)
    if result.outcome != "ok":
        print("reindex: the events catalog is unavailable", file=err)
        return EXIT_CATALOG
    keys, documents = document_keys(model, result.events)
    try:
        report = embed_missing(embeddings, store, model, keys, documents)
    except Exception as error:  # noqa: BLE001 - only the type is printed, see the module docstring
        print(f"reindex: the embedding store is unavailable: {type(error).__name__}", file=err)
        return EXIT_STORE
    print(_summary(len(result.events), report), file=out)
    if report.failure is not None:
        print(f"reindex: the embedding provider failed: {report.failure}", file=err)
        return EXIT_PROVIDER
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="python -m recommendations_service.reindex",
        description="Embed the whole catalog so the first recommendation request is fast.",
    ).parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    try:
        settings = Settings()
    except ValueError as error:  # the validation message could quote a value
        print(f"reindex: invalid settings: {type(error).__name__}", file=sys.stderr)
        return EXIT_PROVIDER
    try:
        embeddings = reindex_port(settings)
    except ValueError as error:
        print(f"reindex: {error}", file=sys.stderr)
        return EXIT_PROVIDER
    engine = build_engine(settings)
    try:
        return run(
            build_catalog(settings),
            embeddings,
            PgEmbeddingStore(engine),
            settings.embedding_model,
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
