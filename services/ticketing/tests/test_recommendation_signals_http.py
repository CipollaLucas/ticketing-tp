"""Private recommendation-signal routes: fail closed, no database read before auth, no-store."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from ticketing_service import recommendation_signals_http as module
from ticketing_service.application import CustomerPurchase, EventPopularity
from ticketing_service.main import app
from ticketing_service.recommendation_signals_http import purchase_signals
from ticketing_service.settings import Settings, settings

SECRET = "test-only-recommendations-signals-secret-123456"
CUSTOMER = uuid4()
EVENT_A, EVENT_B = uuid4(), uuid4()
LAST_A = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)
LAST_B = datetime(2026, 11, 12, 10, 0, tzinfo=UTC)


class StubSignals:
    def __init__(self):
        self.calls: list[tuple] = []
        self.opened = 0

    def open(self):
        """The dependency that would open a database session."""
        self.opened += 1
        return self

    def customer_purchases(self, customer_id, limit):
        self.calls.append(("purchases", customer_id, limit))
        return [CustomerPurchase(EVENT_A, 2, LAST_A), CustomerPurchase(EVENT_B, 1, LAST_B)]

    def popularity(self, since, limit):
        self.calls.append(("popularity", since, limit))
        return [EventPopularity(EVENT_B, 9), EventPopularity(EVENT_A, 3)]


@pytest.fixture
def isolated(monkeypatch):
    stub = StubSignals()
    app.dependency_overrides[purchase_signals] = stub.open
    monkeypatch.setattr(settings, "recommendation_signals_enabled", True)
    monkeypatch.setattr(settings, "recommendations_internal_token", SECRET)
    try:
        with TestClient(app) as client:
            yield client, stub
    finally:
        app.dependency_overrides.clear()


def purchases_url(customer=CUSTOMER, query=""):
    return f"/api/v1/internal/recommendation-signals/customers/{customer}/purchases{query}"


def popularity_url(query=""):
    return f"/api/v1/internal/recommendation-signals/popularity{query}"


def urls():
    return [purchases_url(), popularity_url()]


def auth():
    return {"X-Internal-Service-Token": SECRET}


def test_signals_are_off_by_default():
    defaults = Settings(_env_file=None)
    assert defaults.recommendation_signals_enabled is False
    assert defaults.recommendations_internal_token == ""


@pytest.mark.parametrize("url", urls())
def test_disabled_answers_404_even_with_correct_token_and_reads_nothing(isolated, monkeypatch, url):
    client, stub = isolated
    monkeypatch.setattr(settings, "recommendation_signals_enabled", False)
    for headers in (auth(), {}):
        response = client.get(url, headers=headers)
        assert response.status_code == 404
        assert response.headers["cache-control"] == "no-store"
    assert stub.calls == [] and stub.opened == 0


@pytest.mark.parametrize("url", urls())
@pytest.mark.parametrize(
    "headers",
    [{}, {"X-Internal-Service-Token": "wrong"}, {"X-Internal-Service-Token": SECRET + "x"}],
)
def test_missing_or_wrong_token_answers_401_and_reads_nothing(isolated, url, headers):
    client, stub = isolated
    response = client.get(url, headers=headers)
    assert response.status_code == 401
    assert response.headers["cache-control"] == "no-store"
    assert stub.calls == [] and stub.opened == 0


@pytest.mark.parametrize("url", urls())
@pytest.mark.parametrize("configured", ["", "short", "x" * 31])
def test_configured_token_shorter_than_32_chars_fails_closed(
    isolated, monkeypatch, url, configured
):
    client, stub = isolated
    monkeypatch.setattr(settings, "recommendations_internal_token", configured)
    response = client.get(url, headers={"X-Internal-Service-Token": configured})
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert stub.calls == [] and stub.opened == 0


def test_token_is_compared_with_compare_digest(isolated, monkeypatch):
    client, _ = isolated
    seen = []

    def spy(left, right):
        seen.append((left, right))
        return True

    monkeypatch.setattr(module, "compare_digest", spy)
    assert (
        client.get(popularity_url(), headers={"X-Internal-Service-Token": "anything"}).status_code
        == 200
    )
    assert seen == [(b"anything", SECRET.encode())]


def test_customer_purchases_returns_spec_shape_without_ids(isolated):
    client, stub = isolated
    response = client.get(purchases_url(), headers=auth())
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == [
        {"event_id": str(EVENT_A), "tickets": 2, "last_purchased_at": "2026-12-11T10:00:00Z"},
        {"event_id": str(EVENT_B), "tickets": 1, "last_purchased_at": "2026-11-12T10:00:00Z"},
    ]
    for item in response.json():
        assert set(item) == {"event_id", "tickets", "last_purchased_at"}
    assert stub.calls == [("purchases", CUSTOMER, 50)]


def test_customer_purchases_limit_is_forwarded(isolated):
    client, stub = isolated
    assert client.get(purchases_url(query="?limit=7"), headers=auth()).status_code == 200
    assert stub.calls == [("purchases", CUSTOMER, 7)]


def test_popularity_returns_spec_shape_with_default_window(isolated):
    client, stub = isolated
    before = datetime.now(UTC)
    response = client.get(popularity_url(), headers=auth())
    after = datetime.now(UTC)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == [
        {"event_id": str(EVENT_B), "tickets": 9},
        {"event_id": str(EVENT_A), "tickets": 3},
    ]
    for item in response.json():
        assert set(item) == {"event_id", "tickets"}
    (name, since, limit) = stub.calls[0]
    assert name == "popularity" and limit == 500
    assert before - timedelta(days=90) <= since <= after - timedelta(days=90)
    assert since.tzinfo is not None


def test_popularity_days_and_limit_are_forwarded(isolated):
    client, stub = isolated
    before = datetime.now(UTC)
    assert client.get(popularity_url("?days=7&limit=3"), headers=auth()).status_code == 200
    (_, since, limit) = stub.calls[0]
    assert limit == 3
    assert abs((before - since) - timedelta(days=7)) < timedelta(seconds=5)


@pytest.mark.parametrize(
    "url",
    [
        purchases_url(query="?limit=0"),
        purchases_url(query="?limit=201"),
        purchases_url(customer="not-a-uuid"),
        popularity_url("?days=0"),
        popularity_url("?days=366"),
        popularity_url("?limit=0"),
        popularity_url("?limit=1001"),
        popularity_url("?days=abc"),
    ],
)
def test_invalid_parameters_answer_422_with_no_store_and_read_nothing(isolated, url):
    client, stub = isolated
    response = client.get(url, headers=auth())
    assert response.status_code == 422
    assert response.headers["cache-control"] == "no-store"
    # A lazy session may be opened, but no query is issued.
    assert stub.calls == []


def test_invalid_parameters_do_not_leak_before_auth(isolated):
    client, stub = isolated
    assert client.get(purchases_url(query="?limit=0")).status_code == 401
    assert (
        client.get(popularity_url("?days=0"), headers={"X-Internal-Service-Token": "x"}).status_code
        == 401
    )
    assert stub.calls == [] and stub.opened == 0


def test_only_get_is_served(isolated):
    client, stub = isolated
    for url in urls():
        assert client.post(url, headers=auth()).status_code == 405
    assert stub.calls == [] and stub.opened == 0


def test_existing_health_route_is_unchanged(isolated):
    client, _ = isolated
    assert client.get("/api/v1/internal/sales/availability").status_code == 200
