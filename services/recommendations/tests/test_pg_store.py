"""pg_store (design D6): preferences, durable embeddings and the dense ranking in SQL.

The first group needs no database: it checks the ports and the input guards on an engine that
is never connected. The second group runs on a disposable pgvector database.
"""

import hashlib
import logging
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import numpy as np
import pytest
from alembic.config import Config
from sqlalchemy import create_engine, event, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError

from alembic import command
from recommendations_service.adapters.pg_store import (
    PgEmbeddingStore,
    PgPreferencesStore,
    _rank_statement,
)
from recommendations_service.application.ports import (
    DenseMatch,
    EmbeddingKey,
    EmbeddingRow,
    EmbeddingStorePort,
    PreferenceRecord,
    PreferencesStorePort,
    PreferencesUnavailable,
)

DB_URL = os.getenv("TEST_POSTGRES_URL")
needs_postgres = pytest.mark.skipif(not DB_URL, reason="Disposable PostgreSQL not configured")

DIMENSIONS = 768
MODEL = "embeddinggemma:300m"


def sha(content: str) -> str:
    return hashlib.sha256(content.encode()).hexdigest()


def key(event_id: UUID | str, content: str = "content") -> EmbeddingKey:
    return EmbeddingKey(str(event_id), sha(content))


def unit_row(event_id: UUID, content: str, vector: list[float]) -> EmbeddingRow:
    return EmbeddingRow(key(event_id, content), vector)


def cosine(a: list[float], b: list[float]) -> float:
    x = np.asarray(a, dtype=np.float32).astype(np.float64)
    y = np.asarray(b, dtype=np.float32).astype(np.float64)
    return float(np.dot(x, y) / (np.linalg.norm(x) * np.linalg.norm(y)))


def random_vector(rng: np.random.Generator) -> list[float]:
    return rng.normal(size=DIMENSIONS).astype(np.float32).tolist()


# --- without a database -------------------------------------------------------------------


@pytest.fixture
def unused_engine() -> Engine:
    """An engine that would fail on the first connection: the guards must act before it."""
    return create_engine("postgresql+psycopg://nobody:nothing@127.0.0.1:1/none")


def test_stores_implement_their_ports(unused_engine: Engine):
    assert isinstance(PgPreferencesStore(unused_engine), PreferencesStorePort)
    assert isinstance(PgEmbeddingStore(unused_engine), EmbeddingStorePort)


def test_empty_requests_never_reach_the_database(unused_engine: Engine):
    store = PgEmbeddingStore(unused_engine)
    assert store.existing_keys(MODEL, []) == frozenset()
    assert store.vectors(MODEL, []) == {}
    assert store.insert(MODEL, []) == 0
    assert store.rank(MODEL, [0.1] * DIMENSIONS, [], 10) == ()
    assert store.rank(MODEL, [0.1] * DIMENSIONS, [key(uuid4())], 0) == ()


def test_unknown_event_ids_are_not_in_the_store(unused_engine: Engine):
    store = PgEmbeddingStore(unused_engine)
    bad = EmbeddingKey("not-a-uuid", sha("x"))
    assert store.existing_keys(MODEL, [bad]) == frozenset()
    assert store.vectors(MODEL, [bad]) == {}
    assert store.rank(MODEL, [0.1] * DIMENSIONS, [bad], 5) == ()
    assert PgPreferencesStore(unused_engine).get("not-a-uuid") is None


def test_writes_reject_wrong_dimensions_and_bad_ids(unused_engine: Engine):
    store = PgEmbeddingStore(unused_engine)
    with pytest.raises(ValueError, match="768"):
        store.insert(MODEL, [EmbeddingRow(key(uuid4()), [0.1, 0.2])])
    with pytest.raises(ValueError, match="event"):
        store.insert(MODEL, [EmbeddingRow(EmbeddingKey("nope", sha("x")), [0.1] * DIMENSIONS)])
    with pytest.raises(ValueError, match="768"):
        store.rank(MODEL, [0.1, 0.2], [key(uuid4())], 5)
    with pytest.raises(ValueError, match="customer"):
        PgPreferencesStore(unused_engine).save("nope", "jazz")


def test_non_finite_or_out_of_range_numbers_are_rejected_before_the_database(
    unused_engine: Engine,
):
    store = PgEmbeddingStore(unused_engine)
    for bad in (float("nan"), float("inf"), float("-inf"), 1e39):
        vector = [0.1] * (DIMENSIONS - 1) + [bad]
        with pytest.raises(ValueError, match="finite"):
            store.insert(MODEL, [EmbeddingRow(key(uuid4()), vector)])
        with pytest.raises(ValueError, match="finite"):
            store.rank(MODEL, vector, [key(uuid4())], 5)


SECRET = "my-very-private-taste-xyzzy"


class _FailingEngine:
    """An engine whose every connection fails with the given SQLAlchemy error."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    def begin(self) -> Any:
        raise self._error

    def connect(self) -> Any:
        raise self._error


def _driver_errors() -> list[Exception]:
    statement = "INSERT INTO customer_preferences (customer_id, text) VALUES (%s, %s)"
    params = (str(uuid4()), SECRET)
    return [
        OperationalError(statement, params, Exception("canceling statement due to timeout")),
        IntegrityError(statement, params, _SqlStateError("23505")),  # not the 500 check
        OperationalError(statement, params, _SqlStateError("40P01")),  # deadlock
    ]


class _SqlStateError(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__("driver error")
        self.sqlstate = sqlstate


def _assert_text_free(error: BaseException) -> None:
    assert SECRET not in str(error) and SECRET not in repr(error)
    assert "parameters" not in str(error) and "INSERT" not in str(error)
    assert error.__cause__ is None and error.__context__ is None


@pytest.mark.parametrize("error", _driver_errors(), ids=["timeout", "other-integrity", "deadlock"])
def test_preference_storage_failures_carry_no_text(
    error: Exception, caplog: pytest.LogCaptureFixture
):
    assert SECRET in str(error)  # the raw SQLAlchemy error would leak it
    store = PgPreferencesStore(_FailingEngine(error))  # type: ignore[arg-type]
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(PreferencesUnavailable) as saved:
            store.save(str(uuid4()), SECRET)
        with pytest.raises(PreferencesUnavailable) as read:
            store.get(str(uuid4()))
    _assert_text_free(saved.value)
    _assert_text_free(read.value)
    assert SECRET not in caplog.text


def test_an_unreachable_database_is_a_text_free_preference_error(unused_engine: Engine):
    store = PgPreferencesStore(unused_engine)
    with pytest.raises(PreferencesUnavailable) as saved:
        store.save(str(uuid4()), SECRET)
    with pytest.raises(PreferencesUnavailable) as read:
        store.get(str(uuid4()))
    _assert_text_free(saved.value)
    _assert_text_free(read.value)


def test_the_dense_ranking_orders_by_score_then_the_raw_event_id_column():
    statement = _rank_statement(MODEL, [0.1] * DIMENSIONS, [(uuid4(), sha("x"))], 5)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    order_by = sql.split("ORDER BY", 1)[1].split("LIMIT", 1)[0]
    assert order_by.replace("\n", " ").split(",")[1].strip() == "event_embeddings.event_id"
    assert "DESC" in order_by.split(",")[0]
    assert "CAST" not in order_by


# --- on PostgreSQL ------------------------------------------------------------------------


def _config() -> Config:
    config = Config("alembic.ini")
    config.attributes["url"] = DB_URL
    return config


@pytest.fixture(scope="module")
def migrated() -> Iterator[Engine]:
    assert DB_URL is not None
    command.downgrade(_config(), "base")
    command.upgrade(_config(), "head")
    db_engine = create_engine(DB_URL)
    try:
        yield db_engine
    finally:
        db_engine.dispose()
        command.downgrade(_config(), "base")


@pytest.fixture
def engine(migrated: Engine) -> Engine:
    with migrated.begin() as connection:
        connection.execute(text("TRUNCATE customer_preferences, event_embeddings"))
    return migrated


@pytest.fixture
def prefs(engine: Engine) -> PgPreferencesStore:
    return PgPreferencesStore(engine)


@pytest.fixture
def store(engine: Engine) -> PgEmbeddingStore:
    return PgEmbeddingStore(engine)


@needs_postgres
def test_preferences_are_empty_until_saved(prefs: PgPreferencesStore):
    assert prefs.get(str(uuid4())) is None


@needs_postgres
def test_preferences_save_and_read_back_with_the_save_time(prefs: PgPreferencesStore):
    customer = str(uuid4())
    before = datetime.now(UTC)
    result = prefs.save(customer, "jazz, blues and independent theatre")
    assert result.outcome == "saved" and result.ok
    assert result.updated_at is not None and result.updated_at.tzinfo is not None
    stored = prefs.get(customer)
    assert stored == PreferenceRecord("jazz, blues and independent theatre", result.updated_at)
    assert abs((stored.updated_at - before).total_seconds()) < 60


@needs_postgres
def test_saving_again_replaces_the_text_and_moves_the_time(
    prefs: PgPreferencesStore, engine: Engine
):
    customer = str(uuid4())
    first = prefs.save(customer, "jazz")
    second = prefs.save(customer, "techno")
    assert first.updated_at is not None and second.updated_at is not None
    assert second.updated_at > first.updated_at
    stored = prefs.get(customer)
    assert stored is not None and stored.text == "techno"
    with engine.connect() as connection:
        rows: Any = connection.execute(text("SELECT count(*) FROM customer_preferences")).scalar()
    assert rows == 1


@needs_postgres
def test_empty_text_is_a_valid_preference(prefs: PgPreferencesStore):
    customer = str(uuid4())
    assert prefs.save(customer, "").ok
    stored = prefs.get(customer)
    assert stored is not None and stored.text == ""


@needs_postgres
def test_limit_is_500_characters_and_counts_characters_not_bytes(prefs: PgPreferencesStore):
    customer = str(uuid4())
    assert prefs.save(customer, "x" * 500).ok
    assert prefs.save(str(uuid4()), "ñ" * 500).ok
    assert prefs.save(str(uuid4()), "🎷" * 500).ok


@needs_postgres
def test_text_over_500_characters_is_a_clean_result_and_keeps_the_old_text(
    prefs: PgPreferencesStore,
):
    customer = str(uuid4())
    saved = prefs.save(customer, "jazz")
    rejected = prefs.save(customer, "x" * 501)
    assert rejected.outcome == "too_long" and not rejected.ok and rejected.updated_at is None
    assert prefs.get(customer) == PreferenceRecord("jazz", saved.updated_at)  # type: ignore[arg-type]
    fresh = str(uuid4())
    assert prefs.save(fresh, "ñ" * 501).outcome == "too_long"
    assert prefs.get(fresh) is None


@needs_postgres
def test_text_the_database_cannot_hold_is_a_clean_result_too(prefs: PgPreferencesStore):
    customer = str(uuid4())
    saved = prefs.save(customer, "jazz")
    rejected = prefs.save(customer, "a\x00b")  # PostgreSQL text cannot contain NUL
    assert rejected.outcome == "invalid" and not rejected.ok and rejected.updated_at is None
    assert prefs.get(customer) == PreferenceRecord("jazz", saved.updated_at)  # type: ignore[arg-type]


@needs_postgres
def test_preference_text_never_reaches_the_logs(
    prefs: PgPreferencesStore, caplog: pytest.LogCaptureFixture
):
    secret = "my-very-private-taste-xyzzy"
    with caplog.at_level(logging.DEBUG):
        prefs.save(str(uuid4()), secret)
        prefs.save(str(uuid4()), secret + "x" * 500)
        prefs.get(str(uuid4()))
    assert secret not in caplog.text


@needs_postgres
def test_insert_then_lookup_by_event_model_and_content(store: PgEmbeddingStore):
    rng = np.random.default_rng(1)
    a, b = uuid4(), uuid4()
    rows = [unit_row(a, "a", random_vector(rng)), unit_row(b, "b", random_vector(rng))]
    assert store.insert(MODEL, rows) == 2
    wanted = [rows[0].key, rows[1].key, key(uuid4())]
    assert store.existing_keys(MODEL, wanted) == {rows[0].key, rows[1].key}
    assert store.existing_keys("other-model", wanted) == frozenset()
    vectors = store.vectors(MODEL, wanted)
    assert set(vectors) == {rows[0].key, rows[1].key}
    assert vectors[rows[0].key] == pytest.approx(rows[0].vector, abs=1e-6)
    assert store.vectors("other-model", wanted) == {}


@needs_postgres
def test_insert_is_idempotent_and_keeps_the_first_vector(store: PgEmbeddingStore, engine: Engine):
    event = uuid4()
    first = [0.5] * DIMENSIONS
    second = [-0.5] * DIMENSIONS
    assert store.insert(MODEL, [unit_row(event, "same", first)]) == 1
    assert store.insert(MODEL, [unit_row(event, "same", second)]) == 0
    stored = store.vectors(MODEL, [key(event, "same")])[key(event, "same")]
    assert stored == pytest.approx(first, abs=1e-6)
    # A batch that mixes new and existing keys inserts only the new ones.
    other = uuid4()
    assert store.insert(MODEL, [unit_row(event, "same", second), unit_row(other, "x", first)]) == 1
    # A batch that repeats a key is accepted and stores it once.
    again = uuid4()
    assert store.insert(MODEL, [unit_row(again, "d", first), unit_row(again, "d", first)]) == 1
    with engine.connect() as connection:
        total: Any = connection.execute(text("SELECT count(*) FROM event_embeddings")).scalar()
        dims: Any = connection.execute(text("SELECT DISTINCT dims FROM event_embeddings")).all()
    assert total == 3
    assert [d[0] for d in dims] == [DIMENSIONS]


@needs_postgres
def test_a_changed_text_gets_a_new_key_and_the_old_key_stays(store: PgEmbeddingStore):
    event = uuid4()
    old = unit_row(event, "old description", [0.1] * DIMENSIONS)
    new = unit_row(event, "new description", [0.2] * DIMENSIONS)
    assert store.insert(MODEL, [old]) == 1
    # The new text is not found, so a caller would embed it.
    assert store.existing_keys(MODEL, [new.key]) == frozenset()
    assert store.insert(MODEL, [new]) == 1
    assert store.existing_keys(MODEL, [old.key, new.key]) == {old.key, new.key}
    # A new model for the same text is a new key as well.
    assert store.existing_keys("another-model", [old.key]) == frozenset()
    assert store.insert("another-model", [old]) == 1
    # Looking up the current key never returns the stale vector.
    assert list(store.vectors(MODEL, [new.key])) == [new.key]


@needs_postgres
def test_lookup_handles_hundreds_of_keys_at_once(store: PgEmbeddingStore):
    rng = np.random.default_rng(2)
    rows = [unit_row(uuid4(), "c", random_vector(rng)) for _ in range(120)]
    assert store.insert(MODEL, rows) == 120
    keys = [r.key for r in rows] + [key(uuid4()) for _ in range(400)]
    assert store.existing_keys(MODEL, keys) == {r.key for r in rows}
    assert len(store.vectors(MODEL, keys)) == 120


@needs_postgres
def test_sql_ranking_matches_the_numpy_cosine_reference(store: PgEmbeddingStore):
    rng = np.random.default_rng(42)
    rows = [unit_row(uuid4(), "doc", random_vector(rng)) for _ in range(60)]
    store.insert(MODEL, rows)
    query = random_vector(rng)
    matches = store.rank(MODEL, query, [r.key for r in rows], 60)
    reference = {r.key.event_id: cosine(query, r.vector) for r in rows}
    assert len(matches) == 60
    for match in matches:
        assert match.score == pytest.approx(reference[match.event_id], abs=1e-6)
    expected_order = sorted(reference, key=lambda e: (-reference[e], e))
    assert [m.event_id for m in matches] == expected_order
    assert all(isinstance(m, DenseMatch) for m in matches)


@needs_postgres
def test_ranking_returns_only_the_top_n(store: PgEmbeddingStore):
    rng = np.random.default_rng(7)
    rows = [unit_row(uuid4(), "doc", random_vector(rng)) for _ in range(20)]
    store.insert(MODEL, rows)
    query = random_vector(rng)
    full = store.rank(MODEL, query, [r.key for r in rows], 20)
    top = store.rank(MODEL, query, [r.key for r in rows], 5)
    assert [m.event_id for m in top] == [m.event_id for m in full[:5]]


@needs_postgres
def test_ranking_is_restricted_to_candidate_keys_and_model(store: PgEmbeddingStore):
    rng = np.random.default_rng(3)
    query = random_vector(rng)
    close = unit_row(uuid4(), "doc", query)  # cosine 1.0, but not a candidate
    candidate = unit_row(uuid4(), "doc", random_vector(rng))
    other_model = unit_row(uuid4(), "doc", query)
    stale = unit_row(UUID(candidate.key.event_id), "old", query)
    store.insert(MODEL, [close, candidate, stale])
    store.insert("another-model", [other_model])
    matches = store.rank(MODEL, query, [candidate.key, other_model.key, key(uuid4())], 10)
    assert [m.event_id for m in matches] == [candidate.key.event_id]  # not close, stale or foreign


@pytest.fixture
def seq_scan_store(engine: Engine) -> Iterator[PgEmbeddingStore]:
    """A store on connections that cannot use the primary-key index, so a table scan returns the
    rows in insertion order and a missing ORDER BY tie-break is not hidden by the index order."""
    assert DB_URL is not None
    scanning = create_engine(DB_URL)

    @event.listens_for(scanning, "connect")
    def _no_index(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("SET enable_indexscan = off; SET enable_bitmapscan = off")
        cursor.close()
        dbapi_connection.commit()

    try:
        yield PgEmbeddingStore(scanning)
    finally:
        scanning.dispose()


@needs_postgres
def test_equal_scores_are_ordered_by_event_id(
    store: PgEmbeddingStore, seq_scan_store: PgEmbeddingStore
):
    ids = sorted(uuid4() for _ in range(60))
    vector = [0.25] * DIMENSIONS
    store.insert(MODEL, [unit_row(i, "doc", vector) for i in reversed(ids)])
    for reader in (store, seq_scan_store):
        matches = reader.rank(MODEL, [0.5] * DIMENSIONS, [key(i, "doc") for i in reversed(ids)], 60)
        assert [m.event_id for m in matches] == [str(i) for i in ids]
        assert all(m.score == pytest.approx(1.0, abs=1e-6) for m in matches)


@needs_postgres
def test_a_zero_vector_does_not_outrank_real_matches(store: PgEmbeddingStore):
    rng = np.random.default_rng(5)
    good = unit_row(uuid4(), "doc", random_vector(rng))
    zero = unit_row(uuid4(), "doc", [0.0] * DIMENSIONS)
    store.insert(MODEL, [good, zero])
    matches = store.rank(MODEL, random_vector(rng), [good.key, zero.key], 10)
    assert [m.event_id for m in matches] == [good.key.event_id]
    assert store.rank(MODEL, [0.0] * DIMENSIONS, [good.key, zero.key], 10) == ()


@needs_postgres
def test_ranked_ids_feed_a_dense_signal_with_candidate_and_purchased_vectors(
    store: PgEmbeddingStore,
):
    from recommendations_service.domain.ranking import DenseSignal

    rng = np.random.default_rng(9)
    candidates = [unit_row(uuid4(), "doc", random_vector(rng)) for _ in range(5)]
    purchased = unit_row(uuid4(), "doc", random_vector(rng))
    store.insert(MODEL, [*candidates, purchased])
    matches = store.rank(MODEL, random_vector(rng), [c.key for c in candidates], 5)
    stored = store.vectors(MODEL, [c.key for c in candidates] + [purchased.key])
    signal = DenseSignal(
        scores={m.event_id: m.score for m in matches},
        vectors={k.event_id: v for k, v in stored.items()},
    )
    assert set(signal.scores) == {c.key.event_id for c in candidates}
    assert set(signal.vectors) == {c.key.event_id for c in candidates} | {purchased.key.event_id}
