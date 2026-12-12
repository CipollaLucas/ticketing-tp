"""Correlation, timing and secret-minimizing HTTP audit regression."""
import logging
import re

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from recommendations_service.http_audit import correlation_id, install_http_audit
from recommendations_service.main import app


def test_request_id_status_duration_and_no_query_leak(caplog):
    with caplog.at_level(logging.INFO, logger="recommendations.http"), TestClient(app) as client:
        response = client.get(
            "/path-not-exposed?password=never-log-me",
            headers={"X-Request-ID": "h5-correlation-123", "Authorization": "Bearer secret"},
        )
    assert response.status_code == 404
    assert response.headers["x-request-id"] == "h5-correlation-123"
    lines = [record.message for record in caplog.records if record.name == "recommendations.http"]
    assert len(lines) == 1
    entry = lines[0]
    assert "request_id=h5-correlation-123" in entry
    assert "method=GET" in entry
    assert "path=/path-not-exposed" in entry
    assert "status=404" in entry
    assert re.search(r"duration_ms=\d+\.\d{2}", entry)
    assert "never-log-me" not in entry
    assert "secret" not in entry
    assert "password" not in entry


def test_untrusted_request_id_replaced(caplog):
    with caplog.at_level(logging.INFO, logger="recommendations.http"), TestClient(app) as client:
        response = client.get(
            "/path-not-exposed", headers={"X-Request-ID": "not a safe id"}
        )
    assert response.status_code == 404
    correlation = response.headers["x-request-id"]
    assert re.fullmatch(r"[a-f0-9]{32}", correlation)
    assert any(
        f"request_id={correlation}" in record.message
        for record in caplog.records if record.name == "recommendations.http"
    )


def test_handlers_see_the_logged_correlation_id():
    probe = FastAPI()
    install_http_audit(probe)

    @probe.get("/probe")
    def read_id(request: Request):
        return {"request_id": correlation_id(request)}

    with TestClient(probe) as client:
        safe = client.get("/probe", headers={"X-Request-ID": "probe-123"})
        unsafe = client.get("/probe", headers={"X-Request-ID": "not a safe id"})
        missing = client.get("/probe")
    assert safe.json()["request_id"] == "probe-123"
    for response in (unsafe, missing):
        generated = response.json()["request_id"]
        assert re.fullmatch(r"[a-f0-9]{32}", generated)
        assert generated == response.headers["x-request-id"]
