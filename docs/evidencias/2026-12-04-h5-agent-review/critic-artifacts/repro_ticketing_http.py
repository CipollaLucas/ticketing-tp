"""Focused reproductions against the snapshot Ticketing app (no product edits).

R1: Identity answers 401 (revoked/expired bearer) -> what does Ticketing return?
R2: Is X-Request-ID forwarded on the Ticketing -> Events admission hop?
"""
import os
from uuid import uuid4

import httpx

os.environ.setdefault("PURCHASES_ENABLED", "true")
os.environ.setdefault("IDENTITY_INTERNAL_TOKEN", "x" * 40)
os.environ.setdefault("IDENTITY_SERVICE_URL", "http://identity.test")
os.environ.setdefault("EVENTS_SERVICE_URL", "http://events.test")

from fastapi.testclient import TestClient  # noqa: E402

import ticketing_service.purchase_admission as pa  # noqa: E402
from ticketing_service import purchase_http  # noqa: E402
from ticketing_service.main import app  # noqa: E402

seen = []


def handler(request: httpx.Request) -> httpx.Response:
    seen.append((request.url.host, request.url.path, request.headers.get("X-Request-ID")))
    if request.url.host == "identity.test":
        return httpx.Response(401, json={"detail": "Invalid or expired credentials"})
    return httpx.Response(404)


transport = httpx.MockTransport(handler)


def port() -> pa.HttpPurchaseAdmission:
    return pa.HttpPurchaseAdmission(
        "http://identity.test", "http://events.test", "x" * 40, transport=transport,
    )


app.dependency_overrides[purchase_http.admission_port] = port


class NoDb:
    pass


app.dependency_overrides[purchase_http.session_scope] = lambda: NoDb()
client = TestClient(app)
event_id, zone_id = uuid4(), uuid4()
r = client.post(
    f"/api/v1/events/{event_id}/orders",
    headers={"Authorization": "Bearer revoked-token", "Idempotency-Key": "k-1",
             "X-Request-ID": "trace0123456789"},
    json={"items": [{"zone_id": str(zone_id), "quantity": 1}]},
)
print("R1 Identity=401 -> Ticketing status", r.status_code, r.json(), "WWW-Authenticate:", r.headers.get("www-authenticate"))
print("R1 identity hop X-Request-ID:", seen)

# R2: direct port call; public_event has no request_id parameter at all.
seen.clear()
adm = port()
import inspect  # noqa: E402
print("R2 public_event signature:", inspect.signature(adm.public_event))
try:
    adm.public_event(event_id, __import__("datetime").datetime.now(__import__("datetime").UTC))
except Exception as e:  # expected Denied for 404
    print("R2 public_event raised", type(e).__name__)
print("R2 events hop headers seen (host, path, X-Request-ID):", seen)
