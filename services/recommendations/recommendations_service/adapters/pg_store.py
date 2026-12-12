"""PostgreSQL store (design D6): preferences, durable event embeddings and the dense ranking.

Every statement is built with SQLAlchemy Core and bound parameters; no SQL string is assembled
from data. The 500-character preference limit is a CHECK constraint of the database: a violation
comes back as a `too_long` result, never as an SQLAlchemy exception. This module does not log:
preference text must never reach a log line.

The content hash is computed by the caller; prompts are not built here. Event IDs that are not
UUIDs cannot exist in the store, so reads treat them as absent and writes reject them.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DataError, IntegrityError

from recommendations_service.application.ports import (
    DenseMatch,
    EmbeddingKey,
    EmbeddingRow,
    PreferenceRecord,
    PreferenceSaveResult,
)

EMBEDDING_DIMENSIONS = 768  # embeddinggemma:300m (ADR-0016); the column is vector(768)
CHECK_VIOLATION = "23514"

_metadata = sa.MetaData()
_preferences = sa.Table(
    "customer_preferences",
    _metadata,
    sa.Column("customer_id", sa.Uuid(), primary_key=True),
    sa.Column("text", sa.Text(), nullable=False),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
)
_embeddings = sa.Table(
    "event_embeddings",
    _metadata,
    sa.Column("event_id", sa.Uuid(), primary_key=True),
    sa.Column("model", sa.String(100), primary_key=True),
    sa.Column("content_sha256", sa.String(64), primary_key=True),
    sa.Column("dims", sa.Integer(), nullable=False),
    sa.Column("embedding", Vector(EMBEDDING_DIMENSIONS), nullable=False),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
)


def _uuid(value: str) -> UUID | None:
    try:
        return UUID(value)
    except ValueError:
        return None


def _require_uuid(value: str, what: str) -> UUID:
    parsed = _uuid(value)
    if parsed is None:
        raise ValueError(f"{what} must be a UUID")
    return parsed


def _check_dimensions(vector: Sequence[float]) -> None:
    if len(vector) != EMBEDDING_DIMENSIONS:
        raise ValueError(f"an embedding has {EMBEDDING_DIMENSIONS} dimensions")


def _known_pairs(keys: Sequence[EmbeddingKey]) -> dict[tuple[UUID, str], EmbeddingKey]:
    """The keys whose event ID is a UUID, deduplicated, by (event UUID, content hash)."""
    pairs: dict[tuple[UUID, str], EmbeddingKey] = {}
    for item in keys:
        event_id = _uuid(item.event_id)
        if event_id is not None:
            pairs[(event_id, item.content_sha256)] = EmbeddingKey(
                str(event_id), item.content_sha256
            )
    return pairs


def _in_keys(model: str, pairs: Sequence[tuple[UUID, str]]) -> Any:
    return sa.and_(
        _embeddings.c.model == model,
        sa.tuple_(_embeddings.c.event_id, _embeddings.c.content_sha256).in_(pairs),
    )


class PgPreferencesStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def get(self, customer_id: str) -> PreferenceRecord | None:
        customer = _uuid(customer_id)
        if customer is None:
            return None
        statement = sa.select(_preferences.c.text, _preferences.c.updated_at).where(
            _preferences.c.customer_id == customer
        )
        with self._engine.connect() as connection:
            row = connection.execute(statement).first()
        return None if row is None else PreferenceRecord(row.text, row.updated_at)

    def save(self, customer_id: str, text: str) -> PreferenceSaveResult:
        customer = _require_uuid(customer_id, "customer_id")
        insert = pg_insert(_preferences).values(
            customer_id=customer, text=text, updated_at=sa.func.now()
        )
        statement = insert.on_conflict_do_update(
            index_elements=[_preferences.c.customer_id],
            set_={"text": insert.excluded.text, "updated_at": sa.func.now()},
        ).returning(_preferences.c.updated_at)
        try:
            with self._engine.begin() as connection:
                updated_at: datetime = connection.execute(statement).scalar_one()
        except IntegrityError as error:
            # The database enforces the limit. The rejection is answered here, and the driver
            # error is dropped: it carries the statement parameters, which hold the text.
            if getattr(error.orig, "sqlstate", None) == CHECK_VIOLATION:
                return PreferenceSaveResult("too_long")
            raise
        except DataError:
            return PreferenceSaveResult("invalid")
        return PreferenceSaveResult("saved", updated_at)


class PgEmbeddingStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def existing_keys(self, model: str, keys: Sequence[EmbeddingKey]) -> frozenset[EmbeddingKey]:
        pairs = _known_pairs(keys)
        if not pairs:
            return frozenset()
        statement = sa.select(_embeddings.c.event_id, _embeddings.c.content_sha256).where(
            _in_keys(model, list(pairs))
        )
        with self._engine.connect() as connection:
            rows = connection.execute(statement).all()
        return frozenset(pairs[(row.event_id, row.content_sha256)] for row in rows)

    def vectors(
        self, model: str, keys: Sequence[EmbeddingKey]
    ) -> Mapping[EmbeddingKey, list[float]]:
        pairs = _known_pairs(keys)
        if not pairs:
            return {}
        statement = sa.select(
            _embeddings.c.event_id, _embeddings.c.content_sha256, _embeddings.c.embedding
        ).where(_in_keys(model, list(pairs)))
        with self._engine.connect() as connection:
            rows = connection.execute(statement).all()
        return {
            pairs[(row.event_id, row.content_sha256)]: [float(x) for x in row.embedding]
            for row in rows
        }

    def insert(self, model: str, rows: Sequence[EmbeddingRow]) -> int:
        values: dict[tuple[UUID, str], dict[str, Any]] = {}
        for row in rows:
            _check_dimensions(row.vector)
            event_id = _require_uuid(row.key.event_id, "event_id")
            values.setdefault(
                (event_id, row.key.content_sha256),
                {
                    "event_id": event_id,
                    "model": model,
                    "content_sha256": row.key.content_sha256,
                    "dims": len(row.vector),
                    "embedding": list(row.vector),
                    "created_at": sa.func.now(),
                },
            )
        if not values:
            return 0
        statement = (
            pg_insert(_embeddings)
            .values(list(values.values()))
            .on_conflict_do_nothing()
            .returning(_embeddings.c.event_id)
        )
        with self._engine.begin() as connection:
            return len(connection.execute(statement).all())

    def rank(
        self, model: str, query: Sequence[float], keys: Sequence[EmbeddingKey], limit: int
    ) -> tuple[DenseMatch, ...]:
        _check_dimensions(query)
        pairs = _known_pairs(keys)
        if not pairs or limit <= 0:
            return ()
        distance = _embeddings.c.embedding.cosine_distance(list(query))
        score = (1 - distance).label("score")
        statement = (
            sa.select(_embeddings.c.event_id, score)
            .where(_in_keys(model, list(pairs)))
            # A zero vector has an undefined (NaN) distance, which PostgreSQL sorts last when
            # ascending and so first by score: leave those rows out.
            .where(distance != sa.literal(float("nan"), sa.Float))
            .order_by(sa.desc(score), sa.cast(_embeddings.c.event_id, sa.Text))
            .limit(limit)
        )
        with self._engine.connect() as connection:
            rows = connection.execute(statement).all()
        return tuple(DenseMatch(str(row.event_id), float(row.score)) for row in rows)
