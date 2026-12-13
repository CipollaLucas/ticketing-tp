"""Zone creation (a public Ticketing endpoint) on a missing or rejected bearer: status and challenge.

Run from services/ticketing; only the outbound Events transport is mocked.
"""
import os
from uuid import uuid4

os.environ["ZONE_CONFIGURATION_ENABLED"] = "true"
os.environ["EVENTS_SERVICE_URL"] = "http://events.test"

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from ticketing_service import zone_configuration_http as z  # noqa: E402
from ticketing_service.main import app  # noqa: E402

transport = httpx.MockTransport(lambda request: httpx.Response(
    401, json={"detail": "Invalid or expired credentials"}, headers={"WWW-Authenticate": "Bearer"}))
app.dependency_overrides[z.draft_verifier] = lambda: z.DraftOwnerVerifier(transport=transport)
app.dependency_overrides[z.inventory_session] = lambda: None
client = TestClient(app)
body = {"name": "Z", "mode": "general", "price_minor": 1, "currency": "ARS", "capacity": 1}
for label, headers in [("missing bearer", {}), ("bearer rejected upstream", {"Authorization": "Bearer revoked"})]:
    r = client.post(f"/api/v1/events/{uuid4()}/zones", json=body, headers=headers)
    print(f"POST /api/v1/events/{{id}}/zones {label}: {r.status_code} {r.json()} "
          f"WWW-Authenticate={r.headers.get('www-authenticate')!r}")
