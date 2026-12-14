import asyncio
import io
import logging
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError
from starlette.requests import Request
from starlette.responses import Response

from app.main import app, audit_http, logger

client = TestClient(app)


def test_api_root():
    response = client.get("/api/v1")
    assert response.status_code == 200
    assert response.json()["stage"] == "bootstrap"
    assert response.headers["X-Request-ID"]


def test_default_process_emits_one_timed_audit_record():
    script = """
from fastapi.testclient import TestClient
from app.main import app
response = TestClient(app).get('/api/v1', headers={'X-Request-ID': 'audit-probe'})
assert response.headers['X-Request-ID'] == 'audit-probe'
"""
    result = subprocess.run(
        [sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[1],
        capture_output=True, text=True, check=True,
    )
    records = [line for line in result.stderr.splitlines() if "audit-probe" in line]
    assert len(records) == 1
    assert re.search(
        r"ticketing\.http request_id=audit-probe method=GET path=/api/v1 status=200 "
        r"duration_ms=\d+(?:\.\d+)?$", records[0],
    )


def test_audit_escapes_control_characters_in_request_path():
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    request = Request(
        {
            "type": "http", "method": "GET", "scheme": "http",
            "server": ("localhost", 80), "path": "/audit\x0bprobe", "query_string": b"",
            "headers": [(b"x-request-id", b"audit\x0bcontrol")],
        }
    )

    async def call_next(request):
        return Response(status_code=404)

    logger.addHandler(handler)
    try:
        response = asyncio.run(audit_http(request, call_next))
    finally:
        logger.removeHandler(handler)

    assert response.status_code == 404
    assert response.headers["X-Request-ID"] == "audit\x0bcontrol"
    assert "\x0b" not in output.getvalue()
    assert len(output.getvalue().splitlines()) == 1
    assert r"request_id=audit\x0bcontrol method=GET path=/audit\x0bprobe status=404" in output.getvalue()


def test_health_reuses_shared_engine():
    with patch("app.database.engine.connect") as connect:
        for _ in range(2):
            response = client.get("/health")
            assert response.json() == {"status": "ok", "database": "ok"}
            assert response.status_code == 200
    assert connect.call_count == 2
    assert connect.return_value.__exit__.call_count == 2


def test_health_degraded():
    with patch("app.database.engine.connect", side_effect=OperationalError(None, None, OSError())):
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "database": "error"}
