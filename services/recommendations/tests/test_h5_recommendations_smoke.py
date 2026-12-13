"""The pure helpers of the in-container smoke (task 7.4): no network, no stack.

The smoke itself needs the live H5 stack (`docker-compose.h5-gateway-preview.yml`); what can be
decided without it is tested here: the refusal rules, how the mode is read from a response, which
cache status a repeated request must report in each mode, the PASS/FAIL ledger and the recorder
that proves no `/api/v1/me/*` response was ever served from the Gateway cache.
"""

import httpx
import pytest

import h5_recommendations_smoke as smoke

ENV = {
    "H5_DISPOSABLE_UAT": "yes",
    "H5_GATEWAY_URL": "http://h5-gateway:8080",
    "DEMO_SEED_PASSWORD": "Demo-only-0123456789",
    "DEMO_ADMIN_PASSWORD": "Admin-only-0123456789",
}


def body(semantic: str = "disabled", degraded: bool | None = None, items=()) -> dict:
    return {
        "items": [{"event": {"id": i, "name": f"Event {i}"}} for i in items],
        "strategy": "hybrid",
        "degraded": semantic != "ok" if degraded is None else degraded,
        "signals": {
            "semantic": semantic,
            "lexical": "ok",
            "history": "ok",
            "popularity": "ok",
            "preferences": "ok",
        },
        "generated_at": "2026-12-13T12:00:00Z",
    }


# --- Refusal rules -----------------------------------------------------------------------------


def test_a_complete_disposable_environment_is_accepted() -> None:
    config = smoke.validate_environment(ENV)
    assert config.password == ENV["DEMO_SEED_PASSWORD"]
    assert config.admin_password == ENV["DEMO_ADMIN_PASSWORD"]
    assert config.expect_semantic == "auto"


@pytest.mark.parametrize(
    "broken",
    [
        {"H5_DISPOSABLE_UAT": "no"},
        {"H5_DISPOSABLE_UAT": ""},
        {"H5_GATEWAY_URL": "http://localhost:8091"},
        {"H5_GATEWAY_URL": "https://production.example"},
        {"DEMO_SEED_PASSWORD": "short"},
        {"DEMO_SEED_PASSWORD": ""},
        {"DEMO_ADMIN_PASSWORD": ""},
        {"H5_EXPECT_SEMANTIC": "maybe"},
    ],
)
def test_anything_but_the_isolated_disposable_stack_is_refused(broken: dict) -> None:
    with pytest.raises(smoke.SmokeRefused):
        smoke.validate_environment({**ENV, **broken})


def test_a_missing_variable_is_refused_without_a_key_error() -> None:
    env = {k: v for k, v in ENV.items() if k != "DEMO_ADMIN_PASSWORD"}
    with pytest.raises(smoke.SmokeRefused):
        smoke.validate_environment(env)


def test_the_refusal_message_never_contains_a_password() -> None:
    env = {**ENV, "DEMO_SEED_PASSWORD": "tiny-secret"}
    with pytest.raises(smoke.SmokeRefused) as refused:
        smoke.validate_environment(env)
    assert "tiny-secret" not in str(refused.value)


@pytest.mark.parametrize("value", ["ok", "disabled", "auto"])
def test_the_expected_semantic_mode_can_be_pinned(value: str) -> None:
    assert smoke.validate_environment({**ENV, "H5_EXPECT_SEMANTIC": value}).expect_semantic == value


# --- Mode and cache expectations ---------------------------------------------------------------


def test_the_mode_is_read_from_the_semantic_signal() -> None:
    assert smoke.semantic_mode(body("ok")) == "ok"
    assert smoke.semantic_mode(body("disabled")) == "disabled"
    assert smoke.semantic_mode(body("unavailable")) == "unavailable"


def test_a_complete_response_is_cached_so_a_repeat_must_hit() -> None:
    assert smoke.expected_repeat_cache(body("ok")) == "HIT"


@pytest.mark.parametrize("semantic", ["disabled", "unavailable"])
def test_a_degraded_response_is_never_cached_so_a_repeat_must_miss(semantic: str) -> None:
    # design D9: degraded responses are not cached, so a recovered model is used next time.
    assert smoke.expected_repeat_cache(body(semantic)) == "MISS"


def test_an_unrelated_degradation_also_means_no_cached_list() -> None:
    degraded = body("ok", degraded=True)
    assert smoke.expected_repeat_cache(degraded) == "MISS"


@pytest.mark.parametrize(
    ("expect", "observed", "accepted"),
    [
        ("auto", "ok", True),
        ("auto", "disabled", True),
        ("ok", "ok", True),
        ("ok", "disabled", False),
        ("disabled", "disabled", True),
        ("disabled", "ok", False),
    ],
)
def test_a_pinned_mode_must_match_the_observed_one(
    expect: str, observed: str, accepted: bool
) -> None:
    assert smoke.mode_matches(expect, observed) is accepted


def test_items_are_read_as_ids_and_names() -> None:
    reply = body("ok", items=["a", "b"])
    assert smoke.item_ids(reply) == ["a", "b"]
    assert smoke.item_names(reply) == ["Event a", "Event b"]


@pytest.mark.parametrize(
    ("value", "valid"),
    [
        ("a" * 32, True),
        ("0123456789abcdef" * 2, True),
        ("A" * 32, False),
        ("a" * 31, False),
        ("", False),
        (None, False),
        ("g" * 32, False),
    ],
)
def test_the_gateway_correlation_id_is_32_lowercase_hex(value: str | None, valid: bool) -> None:
    assert smoke.is_trace_id(value) is valid


# --- The ledger --------------------------------------------------------------------------------


def test_checks_print_pass_and_fail_lines_and_count_them() -> None:
    lines: list[str] = []
    checks = smoke.Checks(out=lines.append)
    assert checks.check("first", True) is True
    assert checks.check("second", False, "got 500") is False
    assert lines == ["PASS: first", "FAIL: second (got 500)"]
    assert checks.passed == 1
    assert checks.failed == ["second"]
    assert not checks.ok


def test_checks_are_ok_only_when_nothing_failed_and_something_ran() -> None:
    assert not smoke.Checks(out=lambda line: None).ok
    checks = smoke.Checks(out=lambda line: None)
    checks.check("a", True)
    assert checks.ok


def test_a_check_without_detail_has_no_empty_parentheses() -> None:
    lines: list[str] = []
    smoke.Checks(out=lines.append).check("x", False)
    assert lines == ["FAIL: x"]


# --- The recorder of /api/v1/me/* responses ----------------------------------------------------


def make_probe(cache_status: str | None) -> smoke.Probe:
    def handler(request: httpx.Request) -> httpx.Response:
        headers = {"X-Cache-Status": cache_status} if cache_status else {}
        return httpx.Response(200, json={}, headers=headers)

    return smoke.Probe(
        httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(handler))
    )


def test_the_probe_records_only_me_routes() -> None:
    probe = make_probe(None)
    probe.get("/api/v1/events")
    probe.get("/api/v1/me/recommendations")
    probe.put("/api/v1/me/preferences", json={"text": "x"})
    probe.get("/api/v1/me/tickets")
    assert [(method, path) for method, path, _, _ in probe.me_responses] == [
        ("GET", "/api/v1/me/recommendations"),
        ("PUT", "/api/v1/me/preferences"),
        ("GET", "/api/v1/me/tickets"),
    ]


def test_a_me_response_with_a_hit_is_reported() -> None:
    probe = make_probe("HIT")
    probe.get("/api/v1/me/recommendations")
    assert len(probe.me_hits()) == 1


def test_a_me_response_without_a_cache_status_is_not_a_hit() -> None:
    probe = make_probe(None)
    probe.get("/api/v1/me/recommendations?limit=3")
    assert probe.me_hits() == []
    assert probe.me_responses[0][1] == "/api/v1/me/recommendations"  # the query is not recorded


def test_a_public_hit_is_not_counted_against_the_me_routes() -> None:
    probe = make_probe("HIT")
    probe.get("/api/v1/events")
    assert probe.me_hits() == []
    assert probe.me_responses == []


# --- Repeating a request until the expected cache status ---------------------------------------


def recommendations_probe(statuses: list[str]) -> tuple[smoke.Probe, list[str]]:
    """A Gateway that answers recommendations with the given cache statuses, one per request."""
    pending = list(statuses)
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        status = pending.pop(0)
        seen.append(status)
        return httpx.Response(200, json={}, headers={"X-Recommendations-Cache": status})

    client = httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(handler))
    return smoke.Probe(client), seen


def test_a_hit_on_the_first_repeat_costs_one_request() -> None:
    probe, seen = recommendations_probe(["HIT"])
    reply, used = smoke.repeat_until(probe, "token", "HIT")
    assert (smoke.cache_status(reply), used, seen) == ("HIT", 1, ["HIT"])


def test_an_input_that_changed_between_requests_gets_one_more_try() -> None:
    probe, _ = recommendations_probe(["MISS", "HIT"])
    reply, used = smoke.repeat_until(probe, "token", "HIT")
    assert (smoke.cache_status(reply), used) == ("HIT", 2)


def test_a_cache_that_never_hits_is_reported_after_the_attempts_not_hidden() -> None:
    probe, seen = recommendations_probe(["MISS", "MISS", "MISS"])
    reply, used = smoke.repeat_until(probe, "token", "HIT")
    assert (smoke.cache_status(reply), used, len(seen)) == ("MISS", 3, 3)


def test_a_degraded_mode_is_asked_once_and_a_hit_is_returned_for_the_check_to_fail() -> None:
    probe, seen = recommendations_probe(["HIT"])
    reply, used = smoke.repeat_until(probe, "token", "MISS")
    assert (smoke.cache_status(reply), used, len(seen)) == ("HIT", 1, 1)
