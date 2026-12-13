"""The pure helpers of the in-container smoke (task 7.4): no network, no stack.

The smoke itself needs the live H5 stack (`docker-compose.h5-gateway-preview.yml`); what can be
decided without it is tested here: the refusal rules, how the mode is read from a response, which
cache status a repeated request must report in each mode, the PASS/FAIL ledger and the recorder
that proves no `/api/v1/me/*` response was ever served from the Gateway cache.
"""

import json
from uuid import UUID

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
    # What the cache does (a pure helper); whether such a response is acceptable for a run that
    # must observe a HIT is decided by `complete_when_pinned`, below.
    degraded = body("ok", degraded=True)
    assert smoke.expected_repeat_cache(degraded) == "MISS"


def test_pinning_the_mode_to_ok_requires_a_complete_response() -> None:
    assert smoke.complete_when_pinned("ok", body("ok")) is True
    # semantic ok but another signal degraded: no HIT could ever be asserted, so it is a failure
    assert smoke.complete_when_pinned("ok", body("ok", degraded=True)) is False
    assert smoke.complete_when_pinned("ok", body("disabled")) is False


@pytest.mark.parametrize("expect", ["auto", "disabled"])
def test_only_the_ok_pin_demands_completeness(expect: str) -> None:
    assert smoke.complete_when_pinned(expect, body("disabled")) is True
    assert smoke.complete_when_pinned(expect, body("ok", degraded=True)) is True


def test_a_degraded_list_cannot_prove_invalidation() -> None:
    note = smoke.invalidation_note(body("disabled"))
    assert "never cached" in note and "proves nothing about invalidation" in note


def test_a_complete_list_can_prove_invalidation_so_there_is_no_caveat() -> None:
    assert smoke.invalidation_note(body("ok")) == ""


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


# --- HIT observation, the summary line and main() ----------------------------------------------


def probe_with(statuses: list[str]) -> smoke.Probe:
    probe, _ = recommendations_probe(statuses)
    for _ in statuses:
        probe.get("/api/v1/me/recommendations")
    return probe


def test_a_hit_on_the_recommendations_route_is_observed() -> None:
    assert probe_with(["MISS", "HIT"]).hit_observed() is True


def test_no_hit_means_not_observed() -> None:
    assert probe_with(["MISS", "MISS", "BYPASS"]).hit_observed() is False


def test_a_hit_header_on_another_me_route_does_not_count() -> None:
    probe, _ = recommendations_probe(["HIT"])
    probe.get("/api/v1/me/preferences")
    assert probe.hit_observed() is False


def test_the_summary_line_states_the_observation() -> None:
    assert smoke.hit_summary(True) == "H5_RECOMMENDATIONS_HIT_OBSERVED=true"
    assert smoke.hit_summary(False) == "H5_RECOMMENDATIONS_HIT_OBSERVED=false"


def test_the_rejection_of_a_purchase_of_an_unavailable_event_is_exact() -> None:
    def reply(status: int, detail: str) -> httpx.Response:
        return httpx.Response(status, json={"detail": detail})

    assert smoke.is_unavailable_event_rejection(reply(403, "Event is not available"))
    assert smoke.is_unavailable_event_rejection(
        reply(403, "Event is not eligible for new purchases")
    )
    assert not smoke.is_unavailable_event_rejection(reply(422, "Event is not available"))
    assert not smoke.is_unavailable_event_rejection(reply(401, "Invalid or expired credentials"))
    assert not smoke.is_unavailable_event_rejection(reply(403, "Customer role required"))
    assert not smoke.is_unavailable_event_rejection(httpx.Response(403, text="not json"))


def test_the_catalog_key_is_unique_per_run() -> None:
    first, second = smoke.unique_catalog_path(), smoke.unique_catalog_path()
    assert first != second
    assert first.startswith("/api/v1/events?limit=")


def test_the_trace_line_is_printed_only_for_a_real_correlation_id() -> None:
    assert smoke.trace_line("a" * 32) == "H5_RECOMMENDATIONS_TRACE_ID=" + "a" * 32
    assert smoke.trace_line(None) is None
    assert smoke.trace_line("not-an-id") is None


def test_a_refused_environment_exits_with_2_and_names_no_secret(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = smoke.main({**ENV, "DEMO_SEED_PASSWORD": "tiny-secret"})
    captured = capsys.readouterr()
    assert code == 2
    assert "REFUSED" in captured.err
    assert "tiny-secret" not in captured.out + captured.err


def test_the_cold_wait_is_a_bounded_number_of_seconds() -> None:
    assert smoke.validate_environment(ENV).trace_cold_wait == 0
    assert (
        smoke.validate_environment({**ENV, "H5_TRACE_COLD_WAIT_SECONDS": "61"}).trace_cold_wait
        == 61
    )
    for bad in ("-1", "301", "abc", ""):
        if bad == "":
            assert (
                smoke.validate_environment(
                    {**ENV, "H5_TRACE_COLD_WAIT_SECONDS": bad}
                ).trace_cold_wait
                == 0
            )
            continue
        with pytest.raises(smoke.SmokeRefused):
            smoke.validate_environment({**ENV, "H5_TRACE_COLD_WAIT_SECONDS": bad})


def test_the_rejection_note_names_the_status_and_the_message() -> None:
    reply = httpx.Response(403, json={"detail": "Event is not available"})
    assert smoke.rejection_note("x", reply) == "NOTE: x answered 403 'Event is not available'"
    assert smoke.rejection_note("x", httpx.Response(502, text="bad")) == "NOTE: x answered 502 None"


# --- The chat (stage-ii-event-chat task 2.8) ---------------------------------------------------


def test_the_chat_limit_defaults_to_the_service_default() -> None:
    assert smoke.validate_environment(ENV).chat_rate_limit == 20
    assert smoke.validate_environment({**ENV, "H5_CHAT_RATE_LIMIT": ""}).chat_rate_limit == 20


def test_the_chat_limit_can_be_lowered_for_the_smoke() -> None:
    assert smoke.validate_environment({**ENV, "H5_CHAT_RATE_LIMIT": "5"}).chat_rate_limit == 5


@pytest.mark.parametrize("bad", ["0", "2", "101", "-5", "five", "5.0"])
def test_a_chat_limit_the_smoke_cannot_use_is_refused(bad: str) -> None:
    # The chat checks send three counted messages as one customer before the limit check.
    with pytest.raises(smoke.SmokeRefused) as refused:
        smoke.validate_environment({**ENV, "H5_CHAT_RATE_LIMIT": bad})
    assert "H5_CHAT_RATE_LIMIT" in str(refused.value)


def test_the_chat_marker_is_random_and_recognisable() -> None:
    first, second = smoke.chat_marker(), smoke.chat_marker()
    assert first != second
    assert smoke.CHAT_MARKER.fullmatch(first)
    assert smoke.chat_marker_line(first) == f"H5_CHAT_MARKER={first}"


def test_the_chat_trace_line_is_printed_only_for_a_real_correlation_id() -> None:
    assert smoke.chat_trace_line("b" * 32) == "H5_CHAT_TRACE_ID=" + "b" * 32
    assert smoke.chat_trace_line(None) is None
    assert smoke.chat_trace_line("x" * 32) is None


def test_every_invalid_chat_body_carries_the_marker() -> None:
    marker = smoke.chat_marker()
    long_message = smoke.too_long_message(marker)
    assert len(long_message) == 501 and marker in long_message
    shown = smoke.too_many_shown_ids()
    assert len(shown) == 51 and len(set(shown)) == 51
    history = smoke.too_much_history(marker)
    assert len(history) == 4 and all(marker in item and len(item) <= 500 for item in history)


def fallback(events: list[str], has_more: bool = True, reason: str | None = "disabled") -> dict:
    return {
        "answer": "No pude preparar una respuesta automática en este momento.",
        "events": [{"id": e, "name": f"Event {e}"} for e in events],
        "degraded": reason is not None,
        "fallback_reason": reason,
        "has_more": has_more,
        "generated_at": "2026-12-13T12:00:00Z",
    }


def test_the_disabled_fallback_is_recognised() -> None:
    assert smoke.is_disabled_fallback(fallback(["a", "b", "c"]))


@pytest.mark.parametrize(
    "body",
    [
        fallback(["a"], has_more=False),
        fallback(["a"], reason="busy"),
        fallback(["a"], reason=None),
        fallback([]),
        fallback(["a", "b", "c", "d"]),
        {**fallback(["a"]), "answer": ""},
    ],
)
def test_anything_but_the_disabled_fallback_with_more_events_is_not_it(body: dict) -> None:
    assert not smoke.is_disabled_fallback(body)


@pytest.mark.parametrize(
    ("value", "valid"),
    [
        ("1", True),
        ("600", True),
        ("120", True),
        ("0", False),
        ("601", False),
        ("", False),
        ("soon", False),
        (None, False),
    ],
)
def test_retry_after_is_whole_seconds_within_the_window(value: str | None, valid: bool) -> None:
    headers = {} if value is None else {"Retry-After": value}
    assert smoke.retry_after_ok(httpx.Response(429, headers=headers)) is valid


# A fake Gateway that answers the chat as design D9 says, for the chat section of the smoke.

CATALOG = [str(UUID(int=n)) for n in range(1, 13)]
PURCHASED = CATALOG[0]
OWNER_TOKEN = "owner-token"


class FakeGateway:
    """Chat, event details, registration and login. Flags break one rule at a time."""

    def __init__(self, limit: int = 5, **breaks: bool) -> None:
        self.limit = limit
        self.breaks = breaks
        self.counts: dict[str, int] = {}
        self.chat_bodies: list[dict] = []
        self.chat_tokens: list[str] = []
        self.request_ids = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == smoke.CHAT_PATH:
            return self.chat(request)
        if request.url.path == "/api/v1/auth/register":
            return httpx.Response(201, json={})
        if request.url.path == "/api/v1/auth/login":
            return httpx.Response(
                200, json={"access_token": json.loads(request.content)["username"]}
            )
        event_id = request.url.path.rsplit("/", 1)[-1]
        if request.url.path.startswith("/api/v1/events/") and event_id in CATALOG:
            return httpx.Response(200, json={"id": event_id, "name": f"Event {event_id}"})
        return httpx.Response(404, json={"detail": "Not found"})

    def chat(self, request: httpx.Request) -> httpx.Response:
        store = {"Cache-Control": "no-store"}
        if self.breaks.get("cacheable"):
            store = {"Cache-Control": "private, max-age=60"}
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        body = json.loads(request.content)
        self.chat_bodies.append(body)
        self.chat_tokens.append(token)
        if not token:
            return httpx.Response(
                401, json={"detail": "x"}, headers={**store, "WWW-Authenticate": "Bearer"}
            )
        too_long = len(body["message"]) > 500
        if (
            (too_long and not self.breaks.get("long_accepted"))
            or len(body.get("shown_event_ids", [])) > 50
            or len(body.get("history", [])) > 3
        ):
            echo = body["message"] if self.breaks.get("echo") else "invalid"
            return httpx.Response(422, json={"detail": [{"msg": echo}]}, headers=store)
        if token == OWNER_TOKEN:
            return httpx.Response(403, json={"detail": "Customer role required"}, headers=store)
        self.counts[token] = self.counts.get(token, 0) + 1
        if self.counts[token] > self.limit and not self.breaks.get("no_limit"):
            return httpx.Response(
                429, json={"detail": "x"}, headers={**store, "Retry-After": "120"}
            )
        shown = set(body.get("shown_event_ids", []))
        if self.breaks.get("shown_ignored"):
            shown = set()
        excluded = shown if self.breaks.get("purchased_offered") else shown | {PURCHASED}
        page = [e for e in CATALOG if e not in excluded][:5]
        self.request_ids += 1
        headers = {**store, "X-Request-ID": f"{self.request_ids:032x}"}
        if self.breaks.get("hit"):
            headers["X-Cache-Status"] = "HIT"
        return httpx.Response(200, json=fallback(page[:3]), headers=headers)


def run_chat_section(gateway: FakeGateway, limit: int = 5) -> tuple[smoke.Checks, list[str]]:
    lines: list[str] = []
    checks = smoke.Checks(out=lines.append)
    probe = smoke.Probe(
        httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(gateway))
    )
    config = smoke.Config("p" * 20, "a" * 20, "auto", chat_rate_limit=limit)
    smoke.section_chat(probe, checks, config, OWNER_TOKEN, "customer-token", PURCHASED, "Event 1")
    return checks, lines


def test_the_chat_section_passes_on_a_gateway_that_keeps_the_contract() -> None:
    gateway = FakeGateway(limit=5)
    checks, lines = run_chat_section(gateway)
    assert checks.failed == [], lines
    assert checks.passed >= 12
    marker_lines = [line for line in lines if line.startswith("H5_CHAT_MARKER=")]
    trace_lines = [line for line in lines if line.startswith("H5_CHAT_TRACE_ID=")]
    assert len(marker_lines) == 1 and len(trace_lines) == 1
    marker = marker_lines[0].removeprefix("H5_CHAT_MARKER=")
    # Every chat message of the run carries the marker, so no log may hold any of them.
    assert all(marker in body["message"] for body in gateway.chat_bodies)
    # The limit check used its own customer: limit answered, then one refused.
    assert sorted(gateway.counts.values()) == [3, 6]


def test_the_chat_section_names_the_purchased_event_in_its_message() -> None:
    gateway = FakeGateway()
    run_chat_section(gateway)
    answered = [
        body["message"]
        for token, body in zip(gateway.chat_tokens, gateway.chat_bodies, strict=True)
        if token == "customer-token" and len(body["message"]) <= 500
    ]
    assert answered and all("'Event 1'" in message for message in answered)


@pytest.mark.parametrize(
    ("broken", "failed_check"),
    [
        ("hit", "neither a Gateway HIT"),
        ("cacheable", "no-store"),
        ("shown_ignored", "none of the shown events"),
        ("purchased_offered", "no chat event is purchased"),
        ("no_limit", "429"),
        ("long_accepted", "501 characters"),
        ("echo", "501 characters"),
    ],
)
def test_the_chat_section_fails_on_a_gateway_that_breaks_a_rule(
    broken: str, failed_check: str
) -> None:
    checks, lines = run_chat_section(FakeGateway(limit=5, **{broken: True}))
    assert any(failed_check in label for label in checks.failed), lines


def test_the_chat_limit_of_the_smoke_must_match_the_service() -> None:
    # The service allows 20 but the smoke believes 5: the 6th message is not refused.
    checks, _ = run_chat_section(FakeGateway(limit=20), limit=5)
    assert any("429" in label for label in checks.failed)
