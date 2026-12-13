"""Seed the synthetic demo dataset through the Gateway only (design D13).

    DEMO_SEED_PASSWORD=... DEMO_ADMIN_PASSWORD=... python -m demo.seed [--gateway-url URL]

It talks to the public Gateway routes like a user would, so the demo and the smoke exercise the
real path: Identity registers and logs in the customers and the organizers, an administrator
promotes the organizers (as the H5 smoke does), the organizers create events and zones through
Events and Ticketing and publish them, and each persona buys its tickets through the Gateway.

Safe to repeat: users, events and purchases are looked up first (by username, by event name for
the organizer, and by a deterministic idempotency key), a 409 on register or on a zone is not an
error, and nothing is ever deleted. Passwords come from the environment; nothing secret is
printed or stored.

Exit status: 0 done; 1 the seed failed (a message says where, never a secret); 2 bad configuration.
"""

import argparse
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, TextIO

import httpx

from demo import dataset

DEFAULT_GATEWAY_URL = "http://localhost:8091"
DEFAULT_ADMIN_USERNAME = "h5admin"
MIN_PASSWORD_LENGTH = 12  # Identity's own minimum for a registration
OWNER_ROLE = "event_owner"
PAGE = 100


class SeedError(Exception):
    """The seed cannot go on. The message never contains a password or a token."""


@dataclass
class SeedReport:
    users_created: int = 0
    users_existing: int = 0
    organizers_promoted: int = 0
    events_created: int = 0
    events_existing: int = 0
    events_completed: int = 0
    purchases_placed: int = 0
    purchases_replayed: int = 0

    def summary(self) -> str:
        return (
            f"seed done: users created {self.users_created}, existing {self.users_existing}; "
            f"organizers promoted {self.organizers_promoted}; "
            f"events created {self.events_created}, existing {self.events_existing}, "
            f"completed {self.events_completed}; "
            f"purchases placed {self.purchases_placed}, already recorded {self.purchases_replayed}"
        )


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _detail(response: httpx.Response) -> str:
    try:
        detail = response.json().get("detail")
    except (ValueError, AttributeError):
        return ""
    return f": {detail[:120]}" if isinstance(detail, str) else ""


def _expect(response: httpx.Response, ok: set[int], label: str) -> httpx.Response:
    if response.status_code not in ok:
        raise SeedError(f"{label}: unexpected HTTP {response.status_code}{_detail(response)}")
    return response


class _Seeder:
    def __init__(
        self,
        client: httpx.Client,
        password: str,
        admin_username: str,
        admin_password: str | None,
        clock: Callable[[], datetime],
        out: Callable[[str], Any],
    ) -> None:
        self.client = client
        self.password = password
        self.admin_username = admin_username
        self.admin_password = admin_password
        self.clock = clock
        self.out = out
        self.report = SeedReport()
        self.tokens: dict[str, str] = {}
        self.admin_token: str | None = None
        self.event_ids: dict[str, str] = {}

    # Identity -------------------------------------------------------------------------------

    def ensure_user(self, username: str, display_name: str) -> None:
        reply = self.client.post(
            "/api/v1/auth/register",
            json={"username": username, "password": self.password, "display_name": display_name},
        )
        _expect(reply, {201, 409}, f"register {username}")
        if reply.status_code == 201:
            self.report.users_created += 1
            self.out(f"user created: {username}")
        else:
            self.report.users_existing += 1
            self.out(f"user exists: {username}")
        self.tokens[username] = self.login(username, self.password)

    def login(self, username: str, password: str) -> str:
        reply = self.client.post(
            "/api/v1/auth/login", json={"username": username, "password": password}
        )
        if reply.status_code == 401:
            raise SeedError(
                f"login {username}: the password does not match; "
                "use the DEMO_SEED_PASSWORD the user was created with"
            )
        _expect(reply, {200}, f"login {username}")
        return str(reply.json()["access_token"])

    def administrator(self) -> str:
        if self.admin_token is None:
            if not self.admin_password:
                raise SeedError(
                    "an organizer must be promoted and no administrator password is set: "
                    "set DEMO_ADMIN_PASSWORD (or H3_TEST_PASSWORD)"
                )
            self.admin_token = self.login(self.admin_username, self.admin_password)
        return self.admin_token

    def ensure_organizer_role(self, organizer: dataset.Organizer) -> None:
        token = self.tokens[organizer.username]
        me = _expect(
            self.client.get("/api/v1/auth/me", headers=_bearer(token)),
            {200},
            f"identity of {organizer.username}",
        ).json()
        if me["role"] == OWNER_ROLE:
            return
        reply = self.client.patch(
            f"/api/v1/admin/users/{me['id']}/role",
            json={"role": OWNER_ROLE},
            headers=_bearer(self.administrator()),
        )
        _expect(reply, {200}, f"promote {organizer.username}")
        self.report.organizers_promoted += 1
        self.out(f"organizer promoted: {organizer.username}")

    # Events and Ticketing -------------------------------------------------------------------

    def owned_events(self, token: str) -> dict[str, dict[str, Any]]:
        found: dict[str, dict[str, Any]] = {}
        offset = 0
        while True:
            page = _expect(
                self.client.get(
                    "/api/v1/owner/events",
                    params={"limit": PAGE, "offset": offset},
                    headers=_bearer(token),
                ),
                {200},
                "list owner events",
            ).json()
            found.update({item["name"]: item for item in page["items"]})
            offset += PAGE
            if offset >= page["total"] or not page["items"]:
                return found

    def create_event(self, event: dataset.DemoEvent, token: str) -> str:
        start, end = dataset.schedule(event, self.clock())
        reply = self.client.post(
            "/api/v1/events",
            json={
                "name": event.name,
                "description": event.description,
                "venue": event.venue,
                "start_at": start.isoformat(),
                "end_at": end.isoformat(),
            },
            headers=_bearer(token),
        )
        return str(_expect(reply, {201}, f"create event {event.key}").json()["id"])

    def add_zones(self, event: dataset.DemoEvent, event_id: str, token: str) -> None:
        for zone in event.zones:
            reply = self.client.post(
                f"/api/v1/events/{event_id}/zones",
                json={
                    "name": zone.name,
                    "mode": "general",
                    "price_minor": zone.price_minor,
                    "currency": zone.currency,
                    "capacity": zone.capacity,
                    "seats": [],
                },
                headers=_bearer(token),
            )
            _expect(reply, {201, 409}, f"zone {zone.name} of {event.key}")  # 409: already there

    def publish(self, event: dataset.DemoEvent, event_id: str, token: str) -> None:
        reply = self.client.post(
            f"/api/v1/events/{event_id}/publish", json={}, headers=_bearer(token)
        )
        _expect(reply, {200}, f"publish {event.key}")

    def ensure_events(self, organizer: dataset.Organizer) -> None:
        token = self.tokens[organizer.username]
        existing = self.owned_events(token)
        for event in (e for e in dataset.EVENTS if e.organizer == organizer.key):
            found = existing.get(event.name)
            if found is None:
                event_id = self.create_event(event, token)
                self.add_zones(event, event_id, token)
                self.publish(event, event_id, token)
                self.report.events_created += 1
                self.out(f"event created: {event.name}")
            elif found["status"] == "published":
                event_id = str(found["id"])
                self.report.events_existing += 1
                self.out(f"event exists: {event.name}")
            else:
                event_id = str(found["id"])
                self.add_zones(event, event_id, token)
                self.publish(event, event_id, token)
                self.report.events_completed += 1
                self.out(f"event completed: {event.name}")
            self.event_ids[event.key] = event_id

    def zone_ids(self, event_id: str) -> dict[str, str]:
        inventory = _expect(
            self.client.get(f"/api/v1/events/{event_id}/inventory"), {200}, "read inventory"
        ).json()
        return {zone["name"]: str(zone["id"]) for zone in inventory["zones"]}

    def ensure_purchases(self, persona: dataset.Persona) -> None:
        token = self.tokens[persona.username]
        for purchase in persona.purchases:
            event_id = self.event_ids[purchase.event]
            zone_id = self.zone_ids(event_id)[purchase.zone]
            reply = self.client.post(
                "/api/v1/orders",
                json={
                    "event_id": event_id,
                    "items": [{"zone_id": zone_id, "quantity": purchase.tickets, "seat_ids": []}],
                },
                headers=_bearer(token)
                | {"Idempotency-Key": f"demo-seed-{persona.username}-{purchase.event}"},
            )
            _expect(reply, {200, 201}, f"purchase of {persona.username} for {purchase.event}")
            if reply.status_code == 201:
                self.report.purchases_placed += 1
                self.out(
                    f"purchase placed: {persona.username} x{purchase.tickets} {purchase.event}"
                )
            else:
                self.report.purchases_replayed += 1
                self.out(f"purchase recorded: {persona.username} {purchase.event}")

    def run(self) -> SeedReport:
        for organizer in dataset.ORGANIZERS:
            self.ensure_user(organizer.username, organizer.display_name)
        for persona in (*dataset.PERSONAS, dataset.COLD_START):
            self.ensure_user(persona.username, persona.display_name)
        for organizer in dataset.ORGANIZERS:
            self.ensure_organizer_role(organizer)
            self.ensure_events(organizer)
        for persona in dataset.PERSONAS:
            self.ensure_purchases(persona)
        self.out(self.report.summary())
        return self.report


def run(
    client: httpx.Client,
    *,
    password: str,
    admin_username: str = DEFAULT_ADMIN_USERNAME,
    admin_password: str | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    out: Callable[[str], Any] = print,
) -> SeedReport:
    """Seed through `client` (a Gateway client). Repeating it creates nothing new."""
    return _Seeder(client, password, admin_username, admin_password, clock, out).run()


def _default_client(url: str) -> httpx.Client:
    return httpx.Client(base_url=url, timeout=15, trust_env=False)


def main(
    argv: list[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
    client_factory: Callable[[str], httpx.Client] = _default_client,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> int:
    env = os.environ if env is None else env
    out = out or sys.stdout
    err = err or sys.stderr
    parser = argparse.ArgumentParser(prog="python -m demo.seed", description=__doc__)
    parser.add_argument(
        "--gateway-url",
        default=env.get("DEMO_GATEWAY_URL", DEFAULT_GATEWAY_URL),
        help=f"Gateway base URL (env DEMO_GATEWAY_URL, default {DEFAULT_GATEWAY_URL})",
    )
    args = parser.parse_args(argv)
    password = env.get("DEMO_SEED_PASSWORD", "")
    if len(password) < MIN_PASSWORD_LENGTH:
        print(
            f"DEMO_SEED_PASSWORD is missing or too short (at least {MIN_PASSWORD_LENGTH} "
            "characters); it is the password of every demo user",
            file=err,
        )
        return 2
    try:
        with client_factory(args.gateway_url) as client:
            run(
                client,
                password=password,
                admin_username=env.get("DEMO_ADMIN_USERNAME", DEFAULT_ADMIN_USERNAME),
                admin_password=env.get("DEMO_ADMIN_PASSWORD") or env.get("H3_TEST_PASSWORD"),
                clock=clock,
                out=lambda line: print(line, file=out),
            )
    except SeedError as error:
        print(f"seed failed: {error}", file=err)
        return 1
    except httpx.RequestError as error:
        print(f"seed failed: the Gateway is unreachable ({type(error).__name__})", file=err)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
