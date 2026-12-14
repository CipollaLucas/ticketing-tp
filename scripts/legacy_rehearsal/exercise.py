"""Synthetic fixture and checks for the isolated cutover exercise."""

import os

import httpx
from pwdlib import PasswordHash
from sqlalchemy import create_engine, text

from backfill import TABLES, copy_missing, prepare_gates, reconcile_purchases

PASSWORD = "disposable-demo-password"
TOKEN = "disposable-internal-token-12345678901234567890"
ID = "00000000-0000-0000-0000-000000000002"
EVENT = "10000000-0000-0000-0000-000000000001"
ZONE = "20000000-0000-0000-0000-000000000001"
SEAT_ZONE = "20000000-0000-0000-0000-000000000002"
SEAT = "30000000-0000-0000-0000-000000000001"


def db(name):
    return create_engine(
        f"postgresql+psycopg://rehearsal:disposable-only@{os.environ['PREFIX']}-{name}/{name if name != 'restore' else 'legacy'}"
    )


def assert_stopped(service, port):
    try:
        httpx.post(f'http://{os.environ["PREFIX"]}-{service}:{port}/api/v1/orders', timeout=2)
    except httpx.ConnectError:
        print(f'PASS {service} writer unreachable')
        return
    raise AssertionError(f'{service} writer still reachable')


def seed():
    e = db("legacy")
    hashed = PasswordHash.recommended().hash(PASSWORD)
    with e.begin() as c:
        c.execute(
            text(
                "INSERT INTO users VALUES (:id,'customer','Demo customer',:hash,'customer')"
            ),
            {"id": ID, "hash": hashed},
        )
        c.execute(
            text(
                "INSERT INTO users VALUES ('00000000-0000-0000-0000-000000000001','owner','Demo owner',:hash,'event_owner'),('00000000-0000-0000-0000-000000000003','administrator','Demo administrator',:hash,'administrator')"
            ),
            {"hash": hashed},
        )
        c.execute(
            text(
                "INSERT INTO auth_sessions (token_hash,user_id,expires_at) VALUES (:hash,:id,now()+interval '1 day')"
            ),
            {"hash": "c" * 64, "id": ID},
        )
        c.execute(
            text(
                "INSERT INTO events (id,owner_id,name,description,venue,start_at,end_at,status,created_at,updated_at) VALUES (:id,'00000000-0000-0000-0000-000000000001','Synthetic event','Test','Demo',now()+interval '1 day',now()+interval '2 days','published',now(),now())"
            ),
            {"id": EVENT},
        )
        c.execute(
            text(
                "INSERT INTO zones VALUES (:id,:event,'General','general',100,'ARS',5,4),(:seat_zone,:event,'Numbered','numbered',200,'ARS',NULL,NULL)"
            ),
            {"id": ZONE, "event": EVENT, "seat_zone": SEAT_ZONE},
        )
        c.execute(
            text("INSERT INTO seats VALUES (:seat,:zone,'numbered','A1')"),
            {"seat": SEAT, "zone": SEAT_ZONE},
        )
        c.execute(
            text(
                "INSERT INTO orders VALUES ('40000000-0000-0000-0000-000000000001',:customer,:event,'old-key',:hash,100,'ARS','confirmed',now())"
            ),
            {"customer": ID, "event": EVENT, "hash": "a" * 64},
        )
        c.execute(
            text(
                "INSERT INTO order_items VALUES ('50000000-0000-0000-0000-000000000001','40000000-0000-0000-0000-000000000001',:zone,1,100,100)"
            ),
            {"zone": ZONE},
        )
        c.execute(
            text(
                "INSERT INTO tickets VALUES ('60000000-0000-0000-0000-000000000001','50000000-0000-0000-0000-000000000001',:zone,NULL,'valid')"
            ),
            {"zone": ZONE},
        )
    print("PASS synthetic fixture")


def migrate_first():
    copy_missing(db("restore"), db("identity"), TABLES["identity"])
    print(
        "PASS first target committed; migration process exits before remaining targets"
    )


def migrate():
    source = db("restore")
    for name, tables in TABLES.items():
        copy_missing(source, db(name), tables)
    prepare_gates(db("events"), db("ticketing"))
    for name, tables in TABLES.items():
        copy_missing(source, db(name), tables)
    prepare_gates(db("events"), db("ticketing"))
    with db("identity").connect() as c:
        assert c.execute(text("SELECT count(*) FROM users")).scalar_one() == 3
        assert c.execute(text("SELECT count(*) FROM auth_sessions")).scalar_one() == 0
    print("PASS interrupted migration resumed, repeated; sessions invalidated")


def buy():
    prefix = os.environ["PREFIX"]
    identity = httpx.Client(base_url=f"http://{prefix}-identity-api:8001", timeout=10)
    ticketing = httpx.Client(base_url=f"http://{prefix}-ticketing-api:8003", timeout=10)
    login = identity.post(
        "/api/v1/auth/login", json={"username": "customer", "password": PASSWORD}
    )
    assert login.status_code == 200, f"login {login.status_code}"
    headers = {
        "Authorization": "Bearer " + login.json()["access_token"],
        "Idempotency-Key": "rehearsal-http-key",
    }
    body = {
        "items": [
            {"zone_id": ZONE, "quantity": 1},
            {"zone_id": SEAT_ZONE, "quantity": 1, "seat_ids": [SEAT]},
        ]
    }
    order = ticketing.post(f"/api/v1/events/{EVENT}/orders", json=body, headers=headers)
    assert order.status_code == 201, f"purchase {order.status_code}: {order.text}"
    replay = ticketing.post(
        f"/api/v1/events/{EVENT}/orders", json=body, headers=headers
    )
    assert replay.status_code == 200 and replay.json()["id"] == order.json()["id"]
    print("PASS HTTP numbered and general purchase and idempotent replay")


def reconcile():
    target, restored = db("ticketing"), db("restore")
    reconcile_purchases(target, restored)
    reconcile_purchases(target, restored)
    # copy_missing rejects extras or any difference in shared business columns.
    copy_missing(target, restored, TABLES["ticketing"])
    with restored.connect() as c:
        assert c.execute(text("SELECT count(*) FROM orders")).scalar_one() == 2
        assert c.execute(text("SELECT count(*) FROM tickets")).scalar_one() == 3
        assert (
            c.execute(
                text("SELECT available FROM zones WHERE name='General'")
            ).scalar_one()
            == 3
        )
        assert (
            c.execute(
                text("SELECT count(*) FROM tickets WHERE seat_id IS NOT NULL")
            ).scalar_one()
            == 1
        )
    print("PASS purchase reconciled into restored copy twice; stock and seat preserved")


def reject_mismatch():
    target, restored = db("ticketing"), db("restore")
    with target.begin() as c:
        c.execute(text("UPDATE zones SET available=2 WHERE id=:id"), {"id": ZONE})
    try:
        try:
            reconcile_purchases(target, restored)
        except ValueError as error:
            assert "stock delta" in str(error)
        else:
            raise AssertionError("incorrect stock accepted")
        with restored.connect() as c:
            assert c.execute(text("SELECT count(*) FROM orders")).scalar_one() == 1
            assert (
                c.execute(
                    text("SELECT available FROM zones WHERE id=:id"), {"id": ZONE}
                ).scalar_one()
                == 4
            )
        print("PASS discrepancy rejected without writes to restored Legacy")
    finally:
        with target.begin() as c:
            c.execute(text("UPDATE zones SET available=3 WHERE id=:id"), {"id": ZONE})


def legacy_replay():
    client = httpx.Client(
        base_url=f"http://{os.environ['PREFIX']}-legacy-api:8000", timeout=10
    )
    login = client.post(
        "/api/v1/auth/login", json={"username": "customer", "password": PASSWORD}
    )
    assert login.status_code == 200, f"legacy login {login.status_code}"
    headers = {
        "Authorization": "Bearer " + login.json()["access_token"],
        "Idempotency-Key": "rehearsal-http-key",
    }
    body = {
        "event_id": EVENT,
        "items": [
            {"zone_id": ZONE, "quantity": 1},
            {"zone_id": SEAT_ZONE, "quantity": 1, "seat_ids": [SEAT]},
        ],
    }
    r = client.post("/api/v1/orders", json=body, headers=headers)
    assert r.status_code == 200 and r.headers.get("idempotent-replayed") == "true", (
        f"legacy replay {r.status_code}: {r.text}"
    )
    tickets = client.get("/api/v1/me/tickets", headers=headers)
    assert tickets.status_code == 200 and tickets.json()["total"] == 3
    unavailable = client.post(
        "/api/v1/orders",
        json={
            "event_id": EVENT,
            "items": [{"zone_id": SEAT_ZONE, "quantity": 1, "seat_ids": [SEAT]}],
        },
        headers={**headers, "Idempotency-Key": "different-key"},
    )
    assert unavailable.status_code == 409, (
        f"sold seat was not protected: {unavailable.status_code}"
    )
    print("PASS Legacy replay, ticket ownership and sold-seat protection")


if __name__ == "__main__":
    {
        "source-stopped": lambda: assert_stopped("source-api", 8000),
        "target-stopped": lambda: assert_stopped("ticketing-api", 8003),
        "seed": seed,
        "migrate-first": migrate_first,
        "migrate": migrate,
        "buy": buy,
        "reject": reject_mismatch,
        "reconcile": reconcile,
        "legacy-replay": legacy_replay,
    }[os.environ["PHASE"]]()
