"""PostgreSQL-only checks of migration 0001 on a disposable pgvector database."""

import hashlib
import os
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import pytest
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DataError, IntegrityError

from alembic import command

DB_URL = os.getenv("TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not DB_URL, reason="Disposable PostgreSQL not configured")

DIMENSIONS = 768
SHA = hashlib.sha256(b"content").hexdigest()


def _config() -> Config:
    config = Config("alembic.ini")
    config.attributes["url"] = DB_URL
    return config


def _vector(value: float = 0.1) -> str:
    return "[" + ",".join([str(value)] * DIMENSIONS) + "]"


def _insert_embedding(engine: Engine, event_id, model: str, sha: str, vector: str) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO event_embeddings (event_id, model, content_sha256, dims, embedding)"
                " VALUES (:event_id, :model, :sha, :dims, CAST(:vector AS vector))"
            ),
            {
                "event_id": event_id,
                "model": model,
                "sha": sha,
                "dims": DIMENSIONS,
                "vector": vector,
            },
        )


@pytest.fixture
def engine() -> Iterator[Engine]:
    assert DB_URL is not None
    command.downgrade(_config(), "base")
    command.upgrade(_config(), "head")
    db_engine = create_engine(DB_URL)
    try:
        yield db_engine
    finally:
        db_engine.dispose()
        command.downgrade(_config(), "base")


def test_upgrade_creates_extension_tables_and_keys(engine: Engine):
    inspector = inspect(engine)
    with engine.connect() as connection:
        extensions: Any = (
            connection.execute(text("SELECT extname FROM pg_extension")).scalars().all()
        )
    assert "vector" in extensions
    assert {"customer_preferences", "event_embeddings"} <= set(inspector.get_table_names())
    assert inspector.get_pk_constraint("customer_preferences")["constrained_columns"] == [
        "customer_id"
    ]
    assert inspector.get_pk_constraint("event_embeddings")["constrained_columns"] == [
        "event_id",
        "model",
        "content_sha256",
    ]
    assert {c["name"] for c in inspector.get_columns("customer_preferences")} == {
        "customer_id",
        "text",
        "updated_at",
    }
    assert {c["name"] for c in inspector.get_columns("event_embeddings")} == {
        "event_id",
        "model",
        "content_sha256",
        "dims",
        "embedding",
        "created_at",
    }
    assert inspector.get_foreign_keys("customer_preferences") == []
    assert inspector.get_foreign_keys("event_embeddings") == []


def test_embedding_column_is_a_768_dimension_vector(engine: Engine):
    with engine.connect() as connection:
        column_type: Any = connection.execute(
            text(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute"
                " WHERE attrelid = 'event_embeddings'::regclass AND attname = 'embedding'"
            )
        ).scalar_one()
    assert column_type == "vector(768)"
    with pytest.raises((DataError, IntegrityError)):
        _insert_embedding(engine, uuid4(), "m", SHA, "[0.1,0.2,0.3]")


def test_embedding_key_is_event_model_and_content_hash(engine: Engine):
    event_id = uuid4()
    _insert_embedding(engine, event_id, "model-a", SHA, _vector())
    _insert_embedding(engine, event_id, "model-b", SHA, _vector())
    _insert_embedding(engine, event_id, "model-a", hashlib.sha256(b"other").hexdigest(), _vector())
    with pytest.raises(IntegrityError):
        _insert_embedding(engine, event_id, "model-a", SHA, _vector())
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO event_embeddings (event_id, model, content_sha256, dims, embedding)"
                " VALUES (:event_id, 'model-a', :sha, :dims, CAST(:vector AS vector))"
                " ON CONFLICT DO NOTHING"
            ),
            {"event_id": event_id, "sha": SHA, "dims": DIMENSIONS, "vector": _vector()},
        )
        count: Any = connection.execute(
            text("SELECT count(*) FROM event_embeddings WHERE event_id = :e"), {"e": event_id}
        ).scalar_one()
        created_at = connection.execute(text("SELECT created_at FROM event_embeddings")).first()
    assert count == 3
    assert created_at is not None and created_at[0] is not None


def test_cosine_distance_query_runs_over_stored_vectors(engine: Engine):
    event_id = uuid4()
    _insert_embedding(engine, event_id, "model-a", SHA, _vector())
    with engine.connect() as connection:
        similarity: Any = connection.execute(
            text(
                "SELECT 1 - (embedding <=> CAST(:q AS vector)) FROM event_embeddings"
                " WHERE event_id = :e"
            ),
            {"q": _vector(0.3), "e": event_id},
        ).scalar_one()
    assert similarity == pytest.approx(1.0, abs=1e-6)


def test_preference_text_is_limited_to_500_characters(engine: Engine):
    def save(customer_id, value: str) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO customer_preferences (customer_id, text)"
                    " VALUES (:customer_id, :value)"
                ),
                {"customer_id": customer_id, "value": value},
            )

    save(uuid4(), "x" * 500)
    save(uuid4(), "ñ" * 500)  # the limit counts characters, not bytes
    with pytest.raises((DataError, IntegrityError)):
        save(uuid4(), "x" * 501)
    customer_id = uuid4()
    save(customer_id, "jazz")
    with pytest.raises(IntegrityError):
        save(customer_id, "blues")
    with engine.connect() as connection:
        updated_at: Any = connection.execute(
            text("SELECT updated_at FROM customer_preferences WHERE customer_id = :c"),
            {"c": customer_id},
        ).scalar_one()
    assert updated_at is not None


def test_downgrade_removes_tables_and_extension_and_upgrade_repeats():
    assert DB_URL is not None
    command.downgrade(_config(), "base")
    command.upgrade(_config(), "head")
    command.downgrade(_config(), "base")
    db_engine = create_engine(DB_URL)
    try:
        tables = set(inspect(db_engine).get_table_names())
        with db_engine.connect() as connection:
            extensions: Any = (
                connection.execute(text("SELECT extname FROM pg_extension")).scalars().all()
            )
    finally:
        db_engine.dispose()
    assert not {"customer_preferences", "event_embeddings"} & tables
    assert "vector" not in extensions
    command.upgrade(_config(), "head")
    command.downgrade(_config(), "base")
