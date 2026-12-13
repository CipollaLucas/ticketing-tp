"""Zone creation: Events 403 keeps 403 without a challenge; no zone written on 401/403 (real DB)."""
import os
from uuid import uuid4

os.environ["ZONE_CONFIGURATION_ENABLED"] = "true"
os.environ["EVENTS_SERVICE_URL"] = "http://events.test"
import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from ticketing_service import zone_configuration_http as z  # noqa: E402
from ticketing_service.main import app  # noqa: E402
from ticketing_service.persistence import SaleGateRow, ZoneRow, engine  # noqa: E402

status = {"v": 403}
transport = httpx.MockTransport(lambda request: httpx.Response(status["v"]))
app.dependency_overrides[z.draft_verifier] = lambda: z.DraftOwnerVerifier(transport=transport)
client = TestClient(app)
body = {"name": "Z", "mode": "general", "price_minor": 1, "currency": "ARS", "capacity": 1}
def counts():
    with Session(engine) as db:
        return (db.scalar(select(func.count()).select_from(ZoneRow)),
                db.scalar(select(func.count()).select_from(SaleGateRow)))
before = counts()
ok = True
for s in (401, 403):
    status["v"] = s
    r = client.post(f"/api/v1/events/{uuid4()}/zones", json=body, headers={"Authorization": "Bearer t"})
    www = r.headers.get("www-authenticate")
    good = r.status_code == s and ((www == "Bearer") if s == 401 else www is None)
    ok &= good
    print(("PASS" if good else "FAIL"), f"Events {s} -> {r.status_code} {r.json()} WWW-Authenticate={www!r}")
after = counts()
print(("PASS" if before == after else "FAIL"), f"(zones, sale_gates) {before} -> {after}")
raise SystemExit(0 if ok and before == after else 1)
