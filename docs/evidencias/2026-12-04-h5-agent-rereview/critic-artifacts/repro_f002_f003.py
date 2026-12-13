"""F-002/F-003 reproduction on the real Ticketing app + real PostgreSQL (no product edits).

Only the outbound HTTP transports are replaced with httpx.MockTransport; the audit
middleware, handlers, purchase UoW and DB session are the real ones.
Run from services/ticketing with DATABASE_URL pointing at a disposable, migrated DB.
"""
import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

os.environ["PURCHASES_ENABLED"] = "true"
os.environ["ZONE_CONFIGURATION_ENABLED"] = "true"
os.environ["IDENTITY_INTERNAL_TOKEN"] = "x" * 40
os.environ["IDENTITY_SERVICE_URL"] = "http://identity.test"
os.environ["EVENTS_SERVICE_URL"] = "http://events.test"

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from ticketing_service import (  # noqa: E402
    customer_tickets_http,
    inventory_http,
    purchase_http,
    zone_configuration_http,
)
from ticketing_service.main import app  # noqa: E402
from ticketing_service.persistence import OrderRow, SaleGateRow, TicketRow, ZoneRow, engine  # noqa: E402
from ticketing_service.purchase_admission import HttpPurchaseAdmission  # noqa: E402

CUSTOMER, OWNER = uuid4(), uuid4()
EVENT, ZONE, DRAFT = uuid4(), uuid4(), uuid4()
seen: list[tuple[str, str, str | None]] = []
fails: list[str] = []


def handler(request: httpx.Request) -> httpx.Response:
    seen.append((request.url.host, request.url.path, request.headers.get("X-Request-ID")))
    if request.url.host == "identity.test":
        token = request.headers["Authorization"].removeprefix("Bearer ")
        if token == "revoked":
            return httpx.Response(401, json={"detail": "Invalid or expired credentials"})
        role, uid = ("customer", CUSTOMER) if token == "customer" else ("event_owner", OWNER)
        return httpx.Response(200, json={"id": str(uid), "username": "a",
                                         "display_name": "A", "role": role})
    if request.url.path.endswith("/sale-gate-readiness"):
        return httpx.Response(200, json={"event_id": str(DRAFT), "status": "draft",
                                         "ready_for_gate_provisioning": True})
    now = datetime.now(UTC)
    return httpx.Response(200, json={"id": str(EVENT), "status": "published",
                                     "start_at": (now + timedelta(days=5)).isoformat(),
                                     "end_at": (now + timedelta(days=6)).isoformat()})


transport = httpx.MockTransport(handler)
app.dependency_overrides[purchase_http.admission_port] = lambda: HttpPurchaseAdmission(
    "http://identity.test", "http://events.test", "x" * 40, transport=transport)
app.dependency_overrides[customer_tickets_http.ticket_reader_admission] = (
    app.dependency_overrides[purchase_http.admission_port])
app.dependency_overrides[inventory_http.verifier] = lambda: inventory_http.PublishedEventVerifier(
    transport=transport)
app.dependency_overrides[zone_configuration_http.draft_verifier] = (
    lambda: zone_configuration_http.DraftOwnerVerifier(transport=transport))

with Session(engine) as db:
    db.add(SaleGateRow(event_id=EVENT, state="open", version=1, event_revision=1))
    db.add(ZoneRow(id=ZONE, event_id=EVENT, name="G", mode="general", price_minor=100,
                   currency="ARS", capacity=5, available=5))
    db.commit()


def counts():
    with Session(engine) as db:
        return (db.scalar(select(func.count()).select_from(OrderRow).where(OrderRow.event_id == EVENT)),
                db.scalar(select(ZoneRow.available).where(ZoneRow.id == ZONE)),
                db.scalar(select(func.count()).select_from(TicketRow)))


def check(label, cond):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond:
        fails.append(label)


client = TestClient(app)
item = {"items": [{"zone_id": str(ZONE), "quantity": 1}]}
before = counts()
for name, method, path, body in [
    ("POST /events/{id}/orders", "post", f"/api/v1/events/{EVENT}/orders", item),
    ("POST /orders", "post", "/api/v1/orders", {"event_id": str(EVENT), **item}),
    ("GET /me/tickets", "get", "/api/v1/me/tickets", None),
]:
    for token, want in [("revoked", 401), ("owner", 403)]:
        seen.clear()
        hdr = {"Authorization": f"Bearer {token}", "Idempotency-Key": f"k-{token}",
               "X-Request-ID": f"trace-{token}"}
        r = getattr(client, method)(path, headers=hdr, **({"json": body} if body else {}))
        www = r.headers.get("www-authenticate")
        check(f"{name} bearer={token}: status {r.status_code} (want {want}), "
              f"WWW-Authenticate={www!r}, body={r.json()}",
              r.status_code == want and ((www == "Bearer") if want == 401 else www is None))
        check(f"{name} bearer={token}: only Identity contacted, X-Request-ID forwarded {seen}",
              seen == [("identity.test", "/api/v1/internal/auth/introspect", f"trace-{token}")])
check(f"no write after the six rejections: (orders, available, tickets) {before} -> {counts()}",
      counts() == before)

# F-003: correlation on a successful purchase (safe and unsafe IDs) and on inventory/zone.
for rid, label in [("h5-purchase-trace", "safe"), ("bad id; x=1", "unsafe")]:
    seen.clear()
    r = client.post(f"/api/v1/events/{EVENT}/orders", json=item,
                    headers={"Authorization": "Bearer customer", "Idempotency-Key": f"ok-{label}",
                             "X-Request-ID": rid})
    echoed = r.headers.get("x-request-id")
    expected = rid if label == "safe" else echoed
    check(f"purchase ({label} id) {r.status_code}, echoed {echoed!r}, hops {seen}",
          r.status_code == 201 and echoed == expected and echoed != "bad id; x=1"
          and [h[0] for h in seen] == ["identity.test", "events.test"]
          and all(h[2] == expected for h in seen))
seen.clear()
r = client.get(f"/api/v1/events/{EVENT}/inventory", headers={"X-Request-ID": "inv-trace"})
check(f"inventory {r.status_code}, hops {seen}", r.status_code == 200 and seen == [
    ("events.test", f"/api/v1/events/{EVENT}", "inv-trace")])
seen.clear()
r = client.post(f"/api/v1/events/{DRAFT}/zones",
                json={"name": "Z", "mode": "general", "price_minor": 1, "currency": "ARS",
                      "capacity": 1},
                headers={"Authorization": "Bearer owner", "X-Request-ID": "zone-trace"})
check(f"zone creation {r.status_code}, hops {seen}", r.status_code == 201 and seen == [
    ("events.test", f"/api/v1/owner/events/{DRAFT}/sale-gate-readiness", "zone-trace")])
print("RESULT", "OK" if not fails else f"{len(fails)} FAILED")
raise SystemExit(1 if fails else 0)
