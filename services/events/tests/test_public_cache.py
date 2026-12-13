"""caching-policy: public Events reads are cacheable and revalidatable (design D7, D10)."""
import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from events_service.commands import identity_port
from events_service.commands import session_scope as commands_session_scope
from events_service.identity import Principal
from events_service.main import app, session_scope
from events_service.persistence import Base, EventRow
from events_service.settings import settings

CATALOG_CC = "public, max-age=10, s-maxage=30"
DETAIL_CC = "public, max-age=15, s-maxage=30"


@pytest.fixture
def ctx():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    now = datetime.now(UTC)
    ids = {"a": uuid4(), "draft": uuid4()}
    with Session(engine) as db:
        for kind, status in (("a", "published"), ("draft", "draft")):
            db.add(EventRow(
                id=ids[kind], owner_id=uuid4(), name=f"Event {kind}",
                description="Description", venue="Hall",
                start_at=now + timedelta(days=2), end_at=now + timedelta(days=2, hours=2),
                status=status,
            ))
        db.commit()

    def session():
        with Session(engine) as db:
            yield db

    app.dependency_overrides[session_scope] = session
    app.dependency_overrides[commands_session_scope] = session
    try:
        with TestClient(app) as client:
            yield client, engine, ids
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def add_published(engine, name="Event b"):
    start = datetime.now(UTC) + timedelta(days=3)
    with Session(engine) as db:
        db.add(EventRow(
            id=uuid4(), owner_id=uuid4(), name=name, description="D", venue="V",
            start_at=start, end_at=start + timedelta(hours=1), status="published",
        ))
        db.commit()


def test_first_read_of_catalog_is_cacheable_with_etag(ctx):
    client, _, _ = ctx
    res = client.get("/api/v1/events")
    assert res.status_code == 200
    assert res.headers["cache-control"] == CATALOG_CC
    etag = res.headers["etag"]
    assert etag.startswith('"') and etag.endswith('"') and not etag.startswith("W/")
    assert etag == '"' + hashlib.sha256(res.content).hexdigest()[:32] + '"'


def test_detail_is_cacheable_with_etag(ctx):
    client, _, ids = ctx
    res = client.get(f"/api/v1/events/{ids['a']}")
    assert res.status_code == 200
    assert res.headers["cache-control"] == DETAIL_CC
    assert res.headers["etag"] == '"' + hashlib.sha256(res.content).hexdigest()[:32] + '"'


def test_response_bodies_are_unchanged(ctx):
    client, _, ids = ctx
    detail = client.get(f"/api/v1/events/{ids['a']}")
    assert set(detail.json()) == {
        "id", "owner_id", "name", "description", "venue", "start_at", "end_at",
        "status", "created_at", "updated_at",
    }
    assert detail.json()["id"] == str(ids["a"])
    catalog = client.get("/api/v1/events?limit=5&offset=0")
    body = catalog.json()
    assert set(body) == {"items", "total", "limit", "offset"}
    assert (body["total"], body["limit"], body["offset"]) == (1, 5, 0)
    assert body["items"] == [detail.json()]
    assert detail.headers["content-type"] == "application/json"
    # Deterministic serialization: sorted keys, ISO timestamps.
    assert list(detail.json()) == sorted(detail.json())
    assert json.loads(detail.content)["start_at"] == detail.json()["start_at"]


def test_etag_is_stable_across_identical_responses(ctx):
    client, _, ids = ctx
    for url in ("/api/v1/events", f"/api/v1/events/{ids['a']}"):
        first, second = client.get(url), client.get(url)
        assert first.content == second.content
        assert first.headers["etag"] == second.headers["etag"]


def test_detail_revalidation_without_changes_is_304_without_body(ctx):
    client, _, ids = ctx
    url = f"/api/v1/events/{ids['a']}"
    etag = client.get(url).headers["etag"]
    res = client.get(url, headers={"If-None-Match": etag})
    assert res.status_code == 304
    assert res.content == b""
    assert res.headers["etag"] == etag
    assert res.headers["cache-control"] == DETAIL_CC


def test_catalog_revalidation_without_changes_is_304(ctx):
    client, _, _ = ctx
    etag = client.get("/api/v1/events").headers["etag"]
    res = client.get("/api/v1/events", headers={"If-None-Match": etag})
    assert res.status_code == 304
    assert res.content == b""
    assert res.headers["etag"] == etag
    assert res.headers["cache-control"] == CATALOG_CC


def test_catalog_revalidation_after_a_new_event_is_200_with_new_etag(ctx):
    client, engine, _ = ctx
    old = client.get("/api/v1/events")
    add_published(engine)
    res = client.get("/api/v1/events", headers={"If-None-Match": old.headers["etag"]})
    assert res.status_code == 200
    assert res.json()["total"] == 2
    assert res.headers["etag"] != old.headers["etag"]
    assert res.headers["cache-control"] == CATALOG_CC


def test_detail_etag_changes_when_updated_at_changes(ctx):
    client, engine, ids = ctx
    url = f"/api/v1/events/{ids['a']}"
    old = client.get(url)
    with Session(engine) as db:
        row = db.get(EventRow, ids["a"])
        row.updated_at = row.updated_at + timedelta(seconds=5)
        db.commit()
    res = client.get(url, headers={"If-None-Match": old.headers["etag"]})
    assert res.status_code == 200
    assert res.headers["etag"] != old.headers["etag"]


def test_detail_etag_changes_when_name_changes(ctx):
    client, engine, ids = ctx
    url = f"/api/v1/events/{ids['a']}"
    old = client.get(url).headers["etag"]
    with Session(engine) as db:
        db.get(EventRow, ids["a"]).name = "Renamed"
        db.commit()
    assert client.get(url).headers["etag"] != old


def test_different_events_have_different_etags(ctx):
    client, engine, _ = ctx
    add_published(engine)
    items = client.get("/api/v1/events").json()["items"]
    tags = {client.get(f"/api/v1/events/{i['id']}").headers["etag"] for i in items}
    assert len(tags) == 2


def tag_variants(etag):
    other = '"' + "0" * 32 + '"'
    return {
        "weak": "W/" + etag,
        "list": f'{other}, {etag}',
        "list_first": f'{etag},{other}',
        "weak_in_list": f'{other}, W/{etag}',
        "star": "*",
        "padded": f"  {etag}  ",
    }


@pytest.mark.parametrize("variant", ["weak", "list", "list_first", "weak_in_list", "star", "padded"])
@pytest.mark.parametrize("kind", ["catalog", "detail"])
def test_if_none_match_forms_that_match_give_304(ctx, kind, variant):
    client, _, ids = ctx
    url = "/api/v1/events" if kind == "catalog" else f"/api/v1/events/{ids['a']}"
    etag = client.get(url).headers["etag"]
    res = client.get(url, headers={"If-None-Match": tag_variants(etag)[variant]})
    assert res.status_code == 304
    assert res.content == b""
    assert res.headers["etag"] == etag
    assert res.headers["cache-control"] == (CATALOG_CC if kind == "catalog" else DETAIL_CC)


@pytest.mark.parametrize("value", [
    '"' + "0" * 32 + '"',
    'W/"' + "0" * 32 + '"',
    '"' + "0" * 32 + '", "' + "1" * 32 + '"',
    "",
    "garbage",
    "**",
])
def test_if_none_match_that_does_not_match_gives_200(ctx, value):
    client, _, ids = ctx
    res = client.get(f"/api/v1/events/{ids['a']}", headers={"If-None-Match": value})
    assert res.status_code == 200
    assert res.json()["id"] == str(ids["a"])
    assert res.headers["cache-control"] == DETAIL_CC


def test_etag_substring_is_not_a_match(ctx):
    client, _, ids = ctx
    url = f"/api/v1/events/{ids['a']}"
    etag = client.get(url).headers["etag"]
    res = client.get(url, headers={"If-None-Match": etag[1:-1]})  # unquoted
    assert res.status_code == 200


def test_missing_event_is_404_no_store(ctx):
    client, _, _ = ctx
    res = client.get(f"/api/v1/events/{uuid4()}")
    assert res.status_code == 404
    assert res.headers["cache-control"] == "no-store"
    assert "etag" not in res.headers
    assert res.json() == {"detail": "Event not found"}


def test_draft_event_is_404_no_store(ctx):
    client, _, ids = ctx
    res = client.get(f"/api/v1/events/{ids['draft']}")
    assert res.status_code == 404
    assert res.headers["cache-control"] == "no-store"
    assert res.json() == {"detail": "Event not found"}


def test_if_none_match_star_does_not_turn_a_404_into_304(ctx):
    client, _, ids = ctx
    res = client.get(f"/api/v1/events/{ids['draft']}", headers={"If-None-Match": "*"})
    assert res.status_code == 404
    assert res.headers["cache-control"] == "no-store"


def test_owner_listing_and_writes_never_get_public_cache_headers(ctx, monkeypatch):
    client, _, _ = ctx
    owner = uuid4()

    class Identity:
        def introspect(self, token, request_id=None):
            return Principal(owner, "organizer", "event_owner")

    app.dependency_overrides[identity_port] = lambda: Identity()
    monkeypatch.setattr(settings, "protected_drafts_enabled", True)
    auth = {"Authorization": "Bearer remote-access-token"}
    start = datetime.now(UTC) + timedelta(days=5)
    created = client.post("/api/v1/events", headers=auth, json={
        "name": "Mine", "description": "d", "venue": "v",
        "start_at": start.isoformat(), "end_at": (start + timedelta(hours=1)).isoformat(),
    })
    listing = client.get("/api/v1/owner/events", headers=auth)
    for res in (created, listing):
        assert res.status_code in (200, 201), res.text
        assert res.headers["cache-control"] == "no-store"
        assert "etag" not in res.headers
    # A draft created by the owner stays invisible on the public routes.
    assert client.get(f"/api/v1/events/{created.json()['id']}").status_code == 404
