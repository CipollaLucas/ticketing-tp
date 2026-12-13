"""The demo seed against a fake Gateway (no network): what it creates, and that it is idempotent.

The fake mirrors only the public routes the seed may use. Every request is recorded so the tests
can prove that nothing goes past the Gateway paths, nothing is deleted and a second run changes
nothing.
"""

import io
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import pytest

from demo import dataset, seed

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)
PASSWORD = "Demo-only-0123456789"
ADMIN = "h5admin"
ADMIN_PASSWORD = "Admin-only-0123456789"


class FakeGateway:
    """Identity, Events and Ticketing behind one Gateway, in memory."""

    def __init__(self) -> None:
        self.users: dict[str, dict] = {}
        self.passwords: dict[str, str] = {}
        self.tokens: dict[str, str] = {}
        self.events: dict[str, dict] = {}
        self.zones: dict[str, list[dict]] = {}
        self.orders: dict[tuple[str, str], dict] = {}
        self.stock: dict[str, int] = {}
        self.requests: list[tuple[str, str]] = []
        self.bodies: list[tuple[str, str, dict]] = []
        self.add_user(ADMIN, ADMIN_PASSWORD, "administrator")

    def add_user(self, username: str, password: str, role: str = "customer") -> dict:
        user = {"id": str(uuid4()), "username": username, "display_name": username, "role": role}
        self.users[username] = user
        self.passwords[username] = password
        return user

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def principal(self, request: httpx.Request) -> dict | None:
        header = request.headers.get("authorization", "")
        username = self.tokens.get(header.removeprefix("Bearer "))
        return self.users.get(username) if username else None

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.requests.append((request.method, path))
        body = json.loads(request.content) if request.content else {}
        if body:
            self.bodies.append((request.method, path, body))
        who = self.principal(request)
        if path == "/api/v1/auth/register":
            return self.register(body)
        if path == "/api/v1/auth/login":
            return self.login(body)
        if path.endswith("/inventory"):  # public, like the Gateway's inventory read
            return self.inventory(path.split("/")[4])
        if who is None:
            return httpx.Response(401, json={"detail": "Invalid or expired credentials"})
        if path == "/api/v1/auth/me":
            return httpx.Response(200, json=who)
        if path.startswith("/api/v1/admin/users/") and path.endswith("/role"):
            return self.set_role(who, path, body)
        if path == "/api/v1/owner/events":
            return self.owner_events(who, request)
        if path == "/api/v1/events" and request.method == "POST":
            return self.create_event(who, body)
        if path.endswith("/zones"):
            return self.create_zone(who, path.split("/")[4], body)
        if path.endswith("/publish"):
            return self.publish(who, path.split("/")[4])
        if path == "/api/v1/orders":
            return self.order(who, request, body)
        return httpx.Response(503, json={"detail": "route not extracted"})

    def register(self, body: dict) -> httpx.Response:
        if body["username"] in self.users:
            return httpx.Response(409, json={"detail": "Username already exists"})
        assert len(body["password"]) >= 12
        user = self.add_user(body["username"], body["password"])
        user["display_name"] = body["display_name"]
        return httpx.Response(201, json=user)

    def login(self, body: dict) -> httpx.Response:
        if self.passwords.get(body["username"]) != body["password"]:
            return httpx.Response(401, json={"detail": "Invalid credentials"})
        token = f"token-{uuid4().hex}"
        self.tokens[token] = body["username"]
        return httpx.Response(200, json={"access_token": token, "token_type": "bearer"})

    def set_role(self, who: dict, path: str, body: dict) -> httpx.Response:
        if who["role"] != "administrator":
            return httpx.Response(403, json={"detail": "forbidden"})
        user_id = path.split("/")[5]
        user = next(u for u in self.users.values() if u["id"] == user_id)
        user["role"] = body["role"]
        return httpx.Response(200, json=user)

    def owner_events(self, who: dict, request: httpx.Request) -> httpx.Response:
        if who["role"] not in {"event_owner", "administrator"}:
            return httpx.Response(403, json={"detail": "Event owner role required"})
        limit = int(request.url.params.get("limit", 20))
        offset = int(request.url.params.get("offset", 0))
        mine = [e for e in self.events.values() if e["owner_id"] == who["id"]]
        return httpx.Response(
            200,
            json={
                "items": mine[offset : offset + limit],
                "total": len(mine),
                "limit": limit,
                "offset": offset,
            },
        )

    def create_event(self, who: dict, body: dict) -> httpx.Response:
        if who["role"] != "event_owner":
            return httpx.Response(403, json={"detail": "Event owner role required"})
        if datetime.fromisoformat(body["start_at"]) <= NOW:
            return httpx.Response(422, json={"detail": "Event start must be in the future"})
        event = {"id": str(uuid4()), "owner_id": who["id"], "status": "draft", **body}
        self.events[event["id"]] = event
        self.zones[event["id"]] = []
        return httpx.Response(201, json=event)

    def create_zone(self, who: dict, event_id: str, body: dict) -> httpx.Response:
        event = self.events[event_id]
        if event["owner_id"] != who["id"] or event["status"] != "draft":
            return httpx.Response(409, json={"detail": "Event sales already open"})
        if any(z["name"] == body["name"] for z in self.zones[event_id]):
            return httpx.Response(409, json={"detail": "Zone conflicts with existing inventory"})
        zone = {"id": str(uuid4()), **body, "available": body["capacity"]}
        self.zones[event_id].append(zone)
        return httpx.Response(201, json=zone)

    def publish(self, who: dict, event_id: str) -> httpx.Response:
        event = self.events[event_id]
        if event["owner_id"] != who["id"] or not self.zones[event_id]:
            return httpx.Response(409, json={"detail": "cannot publish"})
        event["status"] = "published"
        return httpx.Response(200, json=event)

    def inventory(self, event_id: str) -> httpx.Response:
        event = self.events.get(event_id)
        if event is None or event["status"] != "published":
            return httpx.Response(404, json={"detail": "Event not found"})
        return httpx.Response(200, json={"event_id": event_id, "zones": self.zones[event_id]})

    def order(self, who: dict, request: httpx.Request, body: dict) -> httpx.Response:
        key = request.headers["idempotency-key"]
        existing = self.orders.get((who["id"], key))
        if existing is not None:
            return httpx.Response(200, json=existing, headers={"Idempotent-Replayed": "true"})
        for item in body["items"]:
            zone = next(z for z in self.zones[body["event_id"]] if z["id"] == item["zone_id"])
            if zone["available"] < item["quantity"]:
                return httpx.Response(409, json={"detail": "Insufficient stock"})
            zone["available"] -= item["quantity"]
        order = {"id": str(uuid4()), "status": "confirmed", "event_id": body["event_id"]}
        self.orders[(who["id"], key)] = order
        return httpx.Response(201, json=order, headers={"Idempotent-Replayed": "false"})

    def count(self, method: str, path_part: str) -> int:
        return sum(1 for m, p in self.requests if m == method and path_part in p)


def run_seed(
    gateway: FakeGateway,
    *,
    admin_password: str | None = ADMIN_PASSWORD,
    password: str = PASSWORD,
) -> tuple[seed.SeedReport, list[str]]:
    lines: list[str] = []
    with httpx.Client(base_url="http://gateway.test", transport=gateway.transport()) as client:
        report = seed.run(
            client,
            password=password,
            admin_username=ADMIN,
            admin_password=admin_password,
            clock=lambda: NOW,
            out=lines.append,
        )
    return report, lines


def total_purchases() -> int:
    return sum(len(p.purchases) for p in dataset.PERSONAS)


def test_the_first_run_creates_users_events_zones_and_purchases():
    gateway = FakeGateway()
    report, _ = run_seed(gateway)

    assert report.users_created == 3 + len(dataset.PERSONAS) + 1
    assert report.organizers_promoted == 3
    assert report.events_created == 24 and report.events_existing == 0
    assert report.purchases_placed == total_purchases() and report.purchases_replayed == 0
    assert len(gateway.events) == 24
    assert all(e["status"] == "published" for e in gateway.events.values())
    assert sum(len(z) for z in gateway.zones.values()) == 48
    assert gateway.users["demo-recien-llegado"]["role"] == "customer"
    assert {gateway.users[o.username]["role"] for o in dataset.ORGANIZERS} == {"event_owner"}


def test_events_belong_to_their_organizers_and_start_in_the_future_by_their_offsets():
    gateway = FakeGateway()
    run_seed(gateway)
    by_name = {e["name"]: e for e in gateway.events.values()}
    for event in dataset.EVENTS:
        posted = by_name[event.name]
        organizer = next(o for o in dataset.ORGANIZERS if o.key == event.organizer)
        assert posted["owner_id"] == gateway.users[organizer.username]["id"]
        start, end = dataset.schedule(event, NOW)
        assert datetime.fromisoformat(posted["start_at"]) == start > NOW
        assert datetime.fromisoformat(posted["end_at"]) == end
        assert posted["venue"] == event.venue and posted["description"] == event.description


def test_each_persona_ends_with_its_own_purchases_and_the_cold_start_with_none():
    gateway = FakeGateway()
    run_seed(gateway)
    names = {e["id"]: e["name"] for e in gateway.events.values()}
    keys = {e.key: e.name for e in dataset.EVENTS}
    for persona in dataset.PERSONAS:
        owner = gateway.users[persona.username]["id"]
        bought = {names[o["event_id"]] for (cid, _), o in gateway.orders.items() if cid == owner}
        assert bought == {keys[p.event] for p in persona.purchases}
    cold = gateway.users[dataset.COLD_START.username]["id"]
    assert not [1 for (cid, _) in gateway.orders if cid == cold]


def test_stock_goes_down_by_the_tickets_bought():
    gateway = FakeGateway()
    run_seed(gateway)
    by_name = {e["name"]: e["id"] for e in gateway.events.values()}
    event = next(e for e in dataset.EVENTS if e.key == "jazz-cuarteto")
    general = next(z for z in gateway.zones[by_name[event.name]] if z["name"] == "General")
    bought = sum(
        pu.tickets for p in dataset.PERSONAS for pu in p.purchases if pu.event == event.key
    )
    assert bought > 0
    assert general["available"] == event.zones[0].capacity - bought


def test_a_second_run_changes_nothing():
    gateway = FakeGateway()
    run_seed(gateway)
    before = (len(gateway.users), len(gateway.events), dict(gateway.orders))
    posts = gateway.count("POST", "/events")
    calls = len(gateway.requests)

    report, lines = run_seed(gateway)

    assert report.users_created == 0 and report.users_existing == 7
    assert report.organizers_promoted == 0
    assert report.events_created == 0 and report.events_existing == 24
    assert report.purchases_placed == 0 and report.purchases_replayed == total_purchases()
    assert (len(gateway.users), len(gateway.events), dict(gateway.orders)) == before
    assert gateway.count("POST", "/events") == posts
    assert gateway.count("PATCH", "/role") == 3  # only the first run's promotions
    assert len(gateway.requests) > calls
    assert any(line.startswith("event exists") for line in lines)
    assert not any(line.startswith("event created") for line in lines)


def test_a_second_run_needs_no_administrator():
    gateway = FakeGateway()
    run_seed(gateway)
    logins = gateway.count("POST", "/auth/login")
    _, _ = run_seed(gateway, admin_password=None)
    assert gateway.count("POST", "/auth/login") == logins + 7
    assert not [b for m, p, b in gateway.bodies[-60:] if b.get("username") == ADMIN]


def test_the_first_run_without_an_administrator_password_says_what_is_missing():
    with pytest.raises(seed.SeedError, match="DEMO_ADMIN_PASSWORD"):
        run_seed(FakeGateway(), admin_password=None)


def test_nothing_is_ever_deleted_and_only_public_gateway_paths_are_used():
    gateway = FakeGateway()
    run_seed(gateway)
    run_seed(gateway)
    assert not [r for r in gateway.requests if r[0] in {"DELETE", "PUT"}]
    for _, path in gateway.requests:
        assert path.startswith("/api/v1/") and "/internal/" not in path


def test_the_output_never_shows_a_password_or_a_token():
    gateway = FakeGateway()
    _, first = run_seed(gateway)
    _, second = run_seed(gateway)
    text = "\n".join(first + second)
    assert PASSWORD not in text and ADMIN_PASSWORD not in text
    assert "token-" not in text and "Bearer" not in text
    assert "user created: demo-jazz" in first
    assert "user exists: demo-jazz" in second


def test_an_existing_user_with_another_password_stops_with_a_safe_message():
    gateway = FakeGateway()
    gateway.add_user("demo-jazz", "Some-other-pass-123")
    with pytest.raises(seed.SeedError) as error:
        run_seed(gateway)
    assert "demo-jazz" in str(error.value)
    assert PASSWORD not in str(error.value) and "Some-other-pass-123" not in str(error.value)


def test_a_draft_left_by_an_interrupted_run_is_completed_not_duplicated():
    gateway = FakeGateway()
    run_seed(gateway)
    victim = next(e for e in gateway.events.values() if e["name"] == dataset.EVENTS[0].name)
    victim["status"] = "draft"
    gateway.zones[victim["id"]] = []  # as if the run died before the zones

    report, _ = run_seed(gateway, admin_password=None)

    assert len(gateway.events) == 24
    assert victim["status"] == "published"
    assert len(gateway.zones[victim["id"]]) == 2
    assert report.events_created == 0 and report.events_completed == 1


def test_a_zone_that_already_exists_is_not_an_error_when_completing_a_draft():
    gateway = FakeGateway()
    run_seed(gateway)
    victim = next(e for e in gateway.events.values() if e["name"] == dataset.EVENTS[1].name)
    victim["status"] = "draft"
    gateway.zones[victim["id"]] = gateway.zones[victim["id"]][:1]  # one zone survived

    run_seed(gateway, admin_password=None)

    assert victim["status"] == "published"
    assert len(gateway.zones[victim["id"]]) == 2


def test_a_failed_publish_stops_the_seed_with_the_status_and_no_secrets():
    gateway = FakeGateway()
    original = gateway.publish
    gateway.publish = lambda who, event_id: httpx.Response(  # type: ignore[method-assign]
        500, json={"detail": "boom"}
    )
    with pytest.raises(seed.SeedError, match="publish") as error:
        run_seed(gateway)
    assert "500" in str(error.value)
    gateway.publish = original  # type: ignore[method-assign]


def run_main(
    argv: list[str], env: dict[str, str], gateway: FakeGateway | None = None
) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    gateway = gateway or FakeGateway()
    seen: list[str] = []

    def factory(url: str) -> httpx.Client:
        seen.append(url)
        return httpx.Client(base_url=url, transport=gateway.transport())

    code = seed.main(argv, env=env, out=out, err=err, client_factory=factory, clock=lambda: NOW)
    return code, out.getvalue() + "|" + ",".join(seen), err.getvalue()


def test_main_defaults_to_the_local_gateway_and_reads_the_passwords_from_the_environment():
    env = {"DEMO_SEED_PASSWORD": PASSWORD, "DEMO_ADMIN_PASSWORD": ADMIN_PASSWORD}
    code, out, err = run_main([], env)
    assert code == 0, err
    assert out.endswith("|http://localhost:8091")
    assert PASSWORD not in out + err and ADMIN_PASSWORD not in out + err


def test_main_takes_the_gateway_from_the_environment_and_the_argument_wins():
    env = {
        "DEMO_SEED_PASSWORD": PASSWORD,
        "DEMO_ADMIN_PASSWORD": ADMIN_PASSWORD,
        "DEMO_GATEWAY_URL": "http://from-env:1",
    }
    assert run_main([], env)[1].endswith("|http://from-env:1")
    assert run_main(["--gateway-url", "http://from-arg:2"], env)[1].endswith("|http://from-arg:2")


def test_main_falls_back_to_the_h5_test_password_for_the_administrator():
    env = {"DEMO_SEED_PASSWORD": PASSWORD, "H3_TEST_PASSWORD": ADMIN_PASSWORD}
    code, _, err = run_main([], env)
    assert code == 0, err


@pytest.mark.parametrize("password", [None, "", "short"])
def test_main_refuses_a_missing_or_short_demo_password(password):
    env = {"DEMO_ADMIN_PASSWORD": ADMIN_PASSWORD}
    if password is not None:
        env["DEMO_SEED_PASSWORD"] = password
    code, _, err = run_main([], env)
    assert code == 2
    assert "DEMO_SEED_PASSWORD" in err


def test_main_reports_a_seed_error_with_exit_code_1():
    gateway = FakeGateway()
    gateway.add_user("demo-jazz", "Some-other-pass-123")
    code, _, err = run_main(
        [], {"DEMO_SEED_PASSWORD": PASSWORD, "DEMO_ADMIN_PASSWORD": ADMIN_PASSWORD}, gateway
    )
    assert code == 1
    assert "demo-jazz" in err


def test_every_start_is_within_four_months_of_the_run():
    gateway = FakeGateway()
    run_seed(gateway)
    latest = max(datetime.fromisoformat(e["start_at"]) for e in gateway.events.values())
    assert latest < NOW + timedelta(days=120)
