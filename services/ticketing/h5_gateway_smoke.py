"""Disposable real-HTTP H5 Stage I acceptance through Gateway only.

This never calls an internal service URL and refuses non-disposable databases.
No payment processing, productive routing or Legacy dependencies are involved.
"""

import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import httpx

from ticketing_service.persistence import engine


def checked(reply: httpx.Response, status: int, label: str) -> dict:
    assert reply.status_code == status, (
        f"{label}: expected {status}, got {reply.status_code}: {reply.text[:180]}"
    )
    return reply.json()


def main() -> None:
    if engine.url.database != "h4_ticketing_test" or os.getenv("H5_DISPOSABLE_UAT") != "yes":
        raise SystemExit("REFUSED: H5 Gateway smoke requires disposable Ticketing DB")
    base = os.environ["H5_GATEWAY_URL"]
    assert base == "http://h5-gateway:8080", "REFUSED: H5 Gateway URL must be isolated"
    password = os.environ["H3_TEST_PASSWORD"]
    with httpx.Client(base_url=base, timeout=12, trust_env=False) as gateway:
        checked(gateway.get("/health"), 200, "Gateway health")
        assert gateway.get("/api/v1/internal/sales/availability").status_code == 404
        assert gateway.get("/api/v1/internal/auth/introspect").status_code == 404
        assert gateway.get("/api/v1/route-not-extracted").status_code == 503
        # Explicit deny/fail-closed matrix: no internal token or bearer may
        # turn a browser Gateway request into an internal service call.
        injected = {"X-Internal-Service-Token": "disposable-forged-internal-token"}
        for path in (
            "/api/v1/internal/sales/availability",
            "/api/v1/internal/auth/introspect",
            "/api/v1/internal/sales/gates/nonexistent",
        ):
            denied = gateway.get(path, headers=injected)
            assert denied.status_code == 404, (path, denied.status_code)
            assert denied.headers.get("Cache-Control") == "no-store"
            assert "X-Internal-Service-Token" not in denied.text
        unavailable = gateway.get("/api/v1/route-not-extracted", headers=injected)
        assert unavailable.status_code == 503
        assert unavailable.headers.get("Cache-Control") == "no-store"
        assert "disposable-forged-internal-token" not in unavailable.text
        assert gateway.get("/not-an-api-path").status_code == 404
        # Identity authorization must not be synthesized by NGINX: actual
        # service denial is expected for missing/invalid bearer.
        assert gateway.get("/api/v1/auth/me").status_code == 401
        assert gateway.get(
            "/api/v1/auth/me", headers={"Authorization": "Bearer invalid-disposable-token"},
        ).status_code == 401

        owner = checked(
            gateway.post(
                "/api/v1/auth/login",
                json={"username": "h3owner", "password": password},
            ),
            200,
            "Owner login",
        )["access_token"]
        customer = checked(
            gateway.post(
                "/api/v1/auth/login",
                json={"username": "h3customer", "password": password},
            ),
            200,
            "Customer login",
        )["access_token"]
        administrator = checked(
            gateway.post(
                "/api/v1/auth/login",
                json={"username": "h5admin", "password": password},
            ),
            200,
            "Administrator login",
        )["access_token"]
        owner_auth = {"Authorization": f"Bearer {owner}"}
        customer_auth = {"Authorization": f"Bearer {customer}"}
        admin_auth = {"Authorization": f"Bearer {administrator}"}
        admin_identity = checked(
            gateway.get("/api/v1/auth/me", headers=admin_auth),
            200,
            "Administrator identity",
        )
        assert admin_identity["role"] == "administrator"
        customer_identity = checked(
            gateway.get("/api/v1/auth/me", headers=customer_auth),
            200,
            "Customer identity",
        )
        role_path = f"/api/v1/admin/users/{customer_identity['id']}/role"
        assert gateway.patch(
            role_path, json={"role": "event_owner"}, headers=owner_auth,
        ).status_code == 403
        assert gateway.patch(
            role_path, json={"role": "event_owner"}, headers=customer_auth,
        ).status_code == 403
        # A real role change on a disposable account; the seeded customer buys later.
        probe_name = f"h5role{uuid4().hex[:12]}"
        probe_password = f"H5-role-{uuid4().hex}"
        probe = checked(
            gateway.post(
                "/api/v1/auth/register",
                json={
                    "username": probe_name,
                    "password": probe_password,
                    "display_name": "H5 role probe",
                },
            ),
            201,
            "Role probe registration",
        )
        assert probe["role"] == "customer"
        probe_token = checked(
            gateway.post(
                "/api/v1/auth/login",
                json={"username": probe_name, "password": probe_password},
            ),
            200,
            "Role probe login",
        )["access_token"]
        probe_auth = {"Authorization": f"Bearer {probe_token}"}
        probe_role_path = f"/api/v1/admin/users/{probe['id']}/role"
        assert gateway.get("/api/v1/owner/events", headers=probe_auth).status_code == 403
        promoted = checked(
            gateway.patch(probe_role_path, json={"role": "event_owner"}, headers=admin_auth),
            200,
            "Administrator promotes role probe",
        )
        assert promoted["role"] == "event_owner"
        assert checked(
            gateway.get("/api/v1/auth/me", headers=probe_auth), 200, "Promoted probe identity",
        )["role"] == "event_owner"
        checked(
            gateway.get("/api/v1/owner/events", headers=probe_auth),
            200,
            "Promoted probe reaches owner route",
        )
        restored = checked(
            gateway.patch(probe_role_path, json={"role": "customer"}, headers=admin_auth),
            200,
            "Administrator restores role probe",
        )
        assert restored["role"] == "customer"
        assert checked(
            gateway.get("/api/v1/auth/me", headers=probe_auth), 200, "Restored probe identity",
        )["role"] == "customer"
        assert gateway.get("/api/v1/owner/events", headers=probe_auth).status_code == 403
        checked(gateway.get("/api/v1/auth/me", headers=customer_auth), 200, "Identity me")
        assert gateway.get("/api/v1/me/tickets").status_code == 401
        assert gateway.post("/api/v1/events", json={}).status_code == 422

        start = datetime.now(UTC) + timedelta(days=9)
        event = checked(
            gateway.post(
                "/api/v1/events",
                json={
                    "name": "H5 Gateway Stage I disposable event",
                    "description": "Independent three-service HTTP acceptance",
                    "venue": "Disposable fixture",
                    "start_at": start.isoformat(),
                    "end_at": (start + timedelta(hours=3)).isoformat(),
                },
                headers=owner_auth,
            ),
            201,
            "Owner draft creation",
        )
        event_id = str(UUID(event["id"]))
        assert event["status"] == "draft"
        owner_events = checked(
            gateway.get("/api/v1/owner/events", headers=admin_auth),
            200,
            "Administrator can view all managed events",
        )
        assert any(item["id"] == event_id for item in owner_events["items"])
        assert gateway.get(
            "/api/v1/owner/events", headers=customer_auth,
        ).status_code == 403
        assert gateway.get(f"/api/v1/events/{event_id}").status_code == 404

        zone = checked(
            gateway.post(
                f"/api/v1/events/{event_id}/zones",
                json={
                    "name": "General",
                    "mode": "general",
                    "price_minor": 2500,
                    "currency": "ARS",
                    "capacity": 2,
                    "seats": [],
                },
                headers=owner_auth,
            ),
            201,
            "Ticketing zone creation through Gateway",
        )
        zone_id = str(UUID(zone["id"]))
        assert zone["available"] == 2
        unauthorized = gateway.post(
            f"/api/v1/events/{event_id}/zones",
            json={
                "name": "Unauthorized",
                "mode": "general",
                "price_minor": 2500,
                "currency": "ARS",
                "capacity": 1,
            },
            headers=customer_auth,
        )
        assert unauthorized.status_code in {403, 404}, (
            f"Unauthorized zone creation: {unauthorized.status_code}"
        )

        publish_reply = gateway.post(
            f"/api/v1/events/{event_id}/publish",
            headers=owner_auth,
            json={},
        )
        published = checked(publish_reply, 200, "Publish through Gateway")
        assert published["status"] == "published"
        late_zone = gateway.post(
            f"/api/v1/events/{event_id}/zones",
            json={
                "name": "Late Zone",
                "mode": "general",
                "price_minor": 2500,
                "currency": "ARS",
                "capacity": 1,
            },
            headers=owner_auth,
        )
        assert late_zone.status_code in {404, 409}, (
            f"Published event must reject zone creation: {late_zone.status_code}"
        )
        trace_id = publish_reply.headers.get("X-Request-ID", "")
        assert len(trace_id) == 32 and all(
            digit in "0123456789abcdef" for digit in trace_id
        ), "Expected NGINX-generated X-Request-ID in response"
        # CI correlates one publish command across all four process log streams.
        print(f"H5_PUBLISH_TRACE_ID={trace_id}", flush=True)
        assert checked(gateway.get(f"/api/v1/events/{event_id}"), 200, "Public event")["id"] == event_id
        catalog = checked(gateway.get("/api/v1/events"), 200, "Public catalog")
        assert any(item["id"] == event_id for item in catalog["items"])
        stock = checked(
            gateway.get(f"/api/v1/events/{event_id}/inventory"), 200, "Public inventory"
        )
        assert len(stock["zones"]) == 1 and stock["zones"][0]["available"] == 2

        purchase_body = {
            "event_id": event_id,
            "items": [{"zone_id": zone_id, "quantity": 1, "seat_ids": []}],
        }
        purchase_auth = customer_auth | {"Idempotency-Key": f"h5-{uuid4()}"}
        first_response = gateway.post(
            "/api/v1/orders", headers=purchase_auth, json=purchase_body,
        )
        order = checked(first_response, 201, "React purchase")
        purchase_trace = first_response.headers.get("X-Request-ID", "")
        assert len(purchase_trace) == 32 and all(
            digit in "0123456789abcdef" for digit in purchase_trace
        ), "Expected NGINX-generated X-Request-ID on the purchase"
        # CI correlates the purchase across Gateway, Identity, Events and Ticketing.
        print(f"H5_PURCHASE_TRACE_ID={purchase_trace}", flush=True)
        assert first_response.headers["idempotent-replayed"] == "false"
        assert order["status"] == "confirmed"
        assert order["event_id"] == event_id
        assert len(order["tickets"]) == 1
        assert order["total_minor"] == 2500

        replay_response = gateway.post(
            "/api/v1/orders", headers=purchase_auth, json=purchase_body,
        )
        replay = checked(replay_response, 200, "React purchase replay")
        assert replay_response.headers["idempotent-replayed"] == "true"
        assert replay["id"] == order["id"]
        assert {t["id"] for t in replay["tickets"]} == {t["id"] for t in order["tickets"]}
        conflict = gateway.post(
            "/api/v1/orders",
            headers=purchase_auth,
            json={
                "event_id": event_id,
                "items": [{"zone_id": zone_id, "quantity": 2, "seat_ids": []}],
            },
        )
        assert conflict.status_code == 409
        remaining = checked(
            gateway.get(f"/api/v1/events/{event_id}/inventory"), 200, "Remaining stock"
        )
        assert remaining["zones"][0]["available"] == 1

        mine = checked(
            gateway.get("/api/v1/me/tickets", headers=customer_auth),
            200,
            "Customer tickets",
        )
        assert mine["total"] == 1
        assert mine["items"][0]["id"] == order["tickets"][0]["id"]
        assert gateway.get("/api/v1/me/tickets", headers=owner_auth).status_code == 403
        assert gateway.post(
            f"/api/v1/events/{event_id}/unpublish", headers=owner_auth, json={},
        ).status_code == 409
        assert gateway.get(f"/api/v1/events/{event_id}").status_code == 200

        logged_out = gateway.post("/api/v1/auth/logout", headers=customer_auth)
        assert logged_out.status_code == 204
        revoked = gateway.get("/api/v1/me/tickets", headers=customer_auth)
        assert revoked.status_code == 401, revoked.status_code
        assert revoked.headers.get("WWW-Authenticate") == "Bearer"
        revoked_purchase = gateway.post(
            "/api/v1/orders",
            headers=customer_auth | {"Idempotency-Key": f"h5-revoked-{uuid4()}"},
            json=purchase_body,
        )
        assert revoked_purchase.status_code == 401, revoked_purchase.status_code
        assert revoked_purchase.headers.get("WWW-Authenticate") == "Bearer"

        # Only disposable identifiers; this output feeds the restart regression.
        print(f"H5_RESTART_EVENT_ID={event_id}", flush=True)
        print(f"H5_RESTART_ORDER_ID={order['id']}", flush=True)
        print(f"H5_RESTART_TICKET_ID={order['tickets'][0]['id']}", flush=True)
        print(f"H5_RESTART_ZONE_ID={zone_id}", flush=True)
        print(f"H5_RESTART_KEY={purchase_auth['Idempotency-Key']}", flush=True)

    print("PASS: Gateway H5 routes Identity, Events and Ticketing without Legacy")
    print("PASS: administrator, owner and customer RBAC through Gateway")
    print("PASS: administrator role change observed through Identity and Events")
    print("PASS: revoked customer token gets 401 with a Bearer challenge from Ticketing")
    print("PASS: inaccessible private endpoints and failed privilege escalation")
    print("PASS: create draft, zone, publish, catalog, inventory, buy and ticket list")
    print("PASS: repeat purchase replays one order, changed payload conflicts")
    print("PASS: confirmed order blocks unpublish; logout invalidates customer token")


if __name__ == "__main__":
    main()
