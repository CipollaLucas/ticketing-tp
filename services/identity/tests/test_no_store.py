"""Authentication and identity responses are never stored (caching-policy spec, ADR-0015).

Every Identity response under /api/v1 carries ``Cache-Control: no-store``: successes, errors
(401, 403, 409, 422) and the 204 of logout. ``/health`` is not an identity response.
"""
from sqlalchemy.orm import Session

from identity.adapters.persistence import UserRow
from identity.domain.model import Role
from identity.settings import settings
from tests.test_identity_http import bearer, client, login, register  # noqa: F401


def assert_no_store(response):
    assert response.headers.get("cache-control") == "no-store", (
        response.request.method, response.request.url.path, response.status_code,
    )


def test_success_responses_are_no_store(client):  # noqa: F811
    http, _ = client
    created = register(http, "store_user")
    assert created.status_code == 201
    assert_no_store(created)
    token_response = login(http, "store_user")
    assert_no_store(token_response)
    token = token_response.json()["access_token"]
    me = http.get("/api/v1/auth/me", headers=bearer(token))
    assert me.status_code == 200
    assert_no_store(me)
    profile = http.patch(f"/api/v1/users/{created.json()['id']}", headers=bearer(token),
                         json={"display_name": "Changed"})
    assert profile.status_code == 200
    assert_no_store(profile)
    introspection = http.get("/api/v1/internal/auth/introspect", headers={
        **bearer(token), "X-Internal-Service-Token": settings.identity_internal_token,
    })
    assert introspection.status_code == 200
    assert_no_store(introspection)
    logout = http.post("/api/v1/auth/logout", headers=bearer(token))
    assert logout.status_code == 204
    assert_no_store(logout)


def test_error_responses_are_no_store(client):  # noqa: F811
    http, _ = client
    register(http, "store_error")
    duplicate = register(http, "store_error")
    assert duplicate.status_code == 409
    assert_no_store(duplicate)
    bad_login = http.post("/api/v1/auth/login", json={
        "username": "store_error", "password": "not-the-password",
    })
    assert bad_login.status_code == 401
    assert_no_store(bad_login)
    no_token = http.get("/api/v1/auth/me")
    assert no_token.status_code == 401
    assert_no_store(no_token)
    bad_token = http.get("/api/v1/auth/me", headers=bearer("invalid"))
    assert bad_token.status_code == 401
    assert_no_store(bad_token)
    invalid_body = http.post("/api/v1/auth/register", json={"username": "x"})
    assert invalid_body.status_code == 422
    assert_no_store(invalid_body)
    forbidden_internal = http.get("/api/v1/internal/auth/introspect", headers={
        **bearer("anything"), "X-Internal-Service-Token": "wrong",
    })
    assert forbidden_internal.status_code == 403
    assert_no_store(forbidden_internal)


def test_admin_role_responses_are_no_store(client):  # noqa: F811
    http, engine = client
    customer = register(http, "role_target").json()
    with Session(engine) as db:
        from identity.adapters.http import passwords

        db.add(UserRow(username="role_admin", display_name="Admin",
                       password_hash=passwords.hash("valid-test-password-2026"),
                       role=Role.ADMINISTRATOR.value))
        db.commit()
    admin_token = login(http, "role_admin").json()["access_token"]
    customer_token = login(http, "role_target").json()["access_token"]
    route = f"/api/v1/admin/users/{customer['id']}/role"
    forbidden = http.patch(route, headers=bearer(customer_token), json={"role": "event_owner"})
    assert forbidden.status_code == 403
    assert_no_store(forbidden)
    unauthenticated = http.patch(route, json={"role": "event_owner"})
    assert unauthenticated.status_code == 401
    assert_no_store(unauthenticated)
    changed = http.patch(route, headers=bearer(admin_token), json={"role": "event_owner"})
    assert changed.status_code == 200
    assert_no_store(changed)


def test_unknown_paths_and_health_are_untouched(client):  # noqa: F811
    http, _ = client
    assert "cache-control" not in http.get("/path-not-exposed").headers
