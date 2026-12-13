"""The service answers /health without needing a database or a cache."""

from fastapi.testclient import TestClient

from recommendations_service.main import app


def test_health_reports_ok():
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_carries_a_correlation_id():
    with TestClient(app) as client:
        response = client.get("/health", headers={"X-Request-ID": "health-probe-1"})
    assert response.headers["x-request-id"] == "health-probe-1"
