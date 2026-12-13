"""The pure helpers of the in-container smoke (task 7.4): no network, no stack.

The smoke itself needs the live H5 stack (`docker-compose.h5-gateway-preview.yml`); what can be
decided without it is tested here: the refusal rules, how the mode is read from a response, which
cache status a repeated request must report in each mode, the PASS/FAIL ledger and the recorder
that proves no `/api/v1/me/*` response was ever served from the Gateway cache.
"""

import itertools
import json
from collections.abc import Callable
from uuid import UUID

import httpx
import pytest

import h5_recommendations_smoke as smoke

ENV = {
    "H5_DISPOSABLE_UAT": "yes",
    "H5_GATEWAY_URL": "http://h5-gateway:8080",
    "DEMO_SEED_PASSWORD": "Demo-only-0123456789",
    "DEMO_ADMIN_PASSWORD": "Admin-only-0123456789",
    "H5_EXPECT_CHAT": "disabled",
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


@pytest.mark.parametrize("bad", ["0", "2", "3", "101", "-5", "five", "5.0"])
def test_a_chat_limit_the_smoke_cannot_use_is_refused(bad: str) -> None:
    # The chat checks send four counted messages as one customer (three JSON, one streamed).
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


# --- What the chat must answer in each mode (fix round 1, review I1 and M9) -------------------


@pytest.mark.parametrize("mode", ["disabled", "model"])
def test_the_chat_expectation_is_read_from_the_environment(mode: str) -> None:
    assert smoke.validate_environment({**ENV, "H5_EXPECT_CHAT": mode}).expect_chat == mode


@pytest.mark.parametrize("bad", [None, "", "ollama", "Model", "auto", "openai_compat"])
def test_an_unknown_chat_expectation_is_refused_with_a_usage_message(bad: str | None) -> None:
    env = {k: v for k, v in ENV.items() if k != "H5_EXPECT_CHAT"}
    if bad is not None:
        env["H5_EXPECT_CHAT"] = bad
    with pytest.raises(smoke.SmokeRefused) as refused:
        smoke.validate_environment(env)
    message = str(refused.value)
    assert "H5_EXPECT_CHAT must be disabled or model" in message
    assert "docker-compose.h5-ollama.yml" in message


def test_an_unknown_chat_expectation_exits_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert smoke.main({**ENV, "H5_EXPECT_CHAT": "ollama"}) == 2
    assert "H5_EXPECT_CHAT must be disabled or model" in capsys.readouterr().err


def test_the_chat_window_defaults_to_the_service_default() -> None:
    assert smoke.validate_environment(ENV).chat_window_seconds == 600
    window = {**ENV, "H5_CHAT_RATE_WINDOW_SECONDS": "120"}
    assert smoke.validate_environment(window).chat_window_seconds == 120


@pytest.mark.parametrize("bad", ["0", "59", "86401", "ten", "-600"])
def test_a_chat_window_the_smoke_cannot_use_is_refused(bad: str) -> None:
    with pytest.raises(smoke.SmokeRefused) as refused:
        smoke.validate_environment({**ENV, "H5_CHAT_RATE_WINDOW_SECONDS": bad})
    assert "H5_CHAT_RATE_WINDOW_SECONDS" in str(refused.value)


def grounded(events: list[str], has_more: bool = True) -> dict:
    return {**fallback(events, has_more=has_more, reason=None), "answer": "Te recomiendo 'E'."}


@pytest.mark.parametrize(
    "body",
    [
        grounded(["a", "b"]),
        grounded([]),
        grounded(["a"], has_more=False),
        *(fallback(["a", "b", "c"], reason=reason) for reason in smoke.MODEL_FALLBACK_REASONS),
    ],
)
def test_a_model_answer_or_a_model_fallback_is_a_model_reply(body: dict) -> None:
    assert smoke.is_model_reply(body)
    assert smoke.chat_reply_ok(body, "model")
    assert not smoke.chat_reply_ok(body, "disabled")


@pytest.mark.parametrize(
    "body",
    [
        fallback(["a"]),  # the disabled provider's fallback is not a model reply
        fallback(["a"], reason="rate_limited"),
        {**grounded(["a"]), "fallback_reason": "timeout"},
        {**fallback(["a"], reason="timeout"), "degraded": False},
        {**grounded(["a"]), "answer": ""},
        grounded(["a", "b", "c", "d"]),
        {**grounded(["a"]), "degraded": None},
    ],
)
def test_anything_else_is_not_a_model_reply(body: dict) -> None:
    assert not smoke.is_model_reply(body)


def test_the_disabled_fallback_is_accepted_in_disabled_mode_only() -> None:
    assert smoke.chat_reply_ok(fallback(["a", "b", "c"]), "disabled")
    assert not smoke.chat_reply_ok(fallback(["a", "b", "c"]), "model")


def test_retry_after_is_bounded_by_the_configured_window() -> None:
    reply = httpx.Response(429, headers={"Retry-After": "100"})
    assert smoke.retry_after_ok(reply, 120)
    assert not smoke.retry_after_ok(reply, 60)


def test_the_window_index_is_the_service_s_fixed_window() -> None:
    assert smoke.window_index(599.999, 600) == 0
    assert smoke.window_index(600.0, 600) == 1
    assert smoke.window_index(1_765_000_000.0, 600) == 2_941_666


DRAFT = str(UUID(int=999))


# --- The streamed message (stage-ii-event-chat task 3.1) ------------------------------------------


def frame(name: str, data: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def done(reply: dict) -> dict:
    return {key: value for key, value in reply.items() if key != "answer"}


def as_stream(reply: dict, *, cards_early: bool = False) -> str:
    """A chat answer as the stream mode sends it: a `replace` on a fallback, else one `token` per
    word; then `done`. With `cards_early` the first frame carries the cards too."""
    if reply["degraded"]:
        texts = [("replace", reply["answer"])]
    else:
        texts = [("token", word + " ") for word in reply["answer"].split()]
    frames = [
        frame(
            name, {"text": text, **({"events": reply["events"]} if cards_early and not n else {})}
        )
        for n, (name, text) in enumerate(texts)
    ]
    return "".join(frames) + frame("done", done(reply))


def test_a_chat_stream_is_read_frame_by_frame() -> None:
    text = frame("token", {"text": "Hola "}) + frame("done", done(grounded(["a"])))
    assert smoke.sse_frames(text) == [("token", {"text": "Hola "}), ("done", done(grounded(["a"])))]


@pytest.mark.parametrize(
    "text",
    [
        "",
        '{"answer": "x"}',
        frame("token", {"text": "Hola "}).removesuffix("\n"),  # not ended by a blank line
        "event: token\ndata: {not json}\n\n",
        'event: token\ndata: ["a list"]\n\n',
        'event: cards\ndata: {"events": []}\n\n',
        'data: {"text": "no event line"}\n\n',
        'event: token\nid: 1\ndata: {"text": "x"}\n\n',
    ],
)
def test_anything_else_is_not_a_chat_stream(text: str) -> None:
    assert smoke.sse_frames(text) is None


DISABLED_STREAM = [("replace", {"text": "No pude."}), ("done", done(fallback(["a", "b", "c"])))]


def test_the_disabled_stream_is_one_replace_and_one_done() -> None:
    assert smoke.stream_ok(DISABLED_STREAM, "disabled")


@pytest.mark.parametrize(
    "frames",
    [
        [("token", {"text": "Hola "}), *DISABLED_STREAM],  # text before the replace
        [*DISABLED_STREAM[:1], *DISABLED_STREAM],  # two replaces
        [DISABLED_STREAM[1], DISABLED_STREAM[0]],  # done not last
        [("replace", {"text": "x"}), ("done", done(fallback(["a"], reason="timeout")))],
        [("replace", {"text": "x"}), ("done", done(fallback(["a"], has_more=False)))],
        [("replace", {"text": "x"}), ("done", done(fallback([])))],
        [("replace", {"text": "x"}), ("done", done(fallback(["a", "b", "c", "d"])))],
        [("replace", {"text": "x", "events": ["a"]}), DISABLED_STREAM[1]],  # a card too early
        [("replace", {"text": ""}), DISABLED_STREAM[1]],
        [("token", {"text": "Hola "}), ("done", done(grounded(["a"])))],
        [DISABLED_STREAM[1]],
    ],
)
def test_anything_else_fails_the_disabled_stream_check(frames: list) -> None:
    assert not smoke.stream_ok(frames, "disabled")


@pytest.mark.parametrize(
    "frames",
    [
        [
            ("token", {"text": "Te "}),
            ("token", {"text": "recomiendo."}),
            ("done", done(grounded(["a"]))),
        ],
        [("token", {"text": "Ninguno sirve."}), ("done", done(grounded([])))],
        *(
            [("replace", {"text": "No pude."}), ("done", done(fallback(["a"], reason=reason)))]
            for reason in smoke.MODEL_FALLBACK_REASONS
        ),
        [  # text shown, then retracted
            ("token", {"text": "Te recomiendo "}),
            ("replace", {"text": "No pude."}),
            ("done", done(fallback(["a"], reason="invalid_output"))),
        ],
    ],
)
def test_a_model_stream_is_tokens_then_done_or_a_replace_then_done(frames: list) -> None:
    assert smoke.stream_ok(frames, "model")


@pytest.mark.parametrize(
    "frames",
    [
        DISABLED_STREAM,  # the disabled fallback is not a model turn
        [("done", done(grounded(["a"])))],  # no text at all
        [("token", {"text": "Hola "}), ("done", done(fallback(["a"], reason="timeout")))],
        [("replace", {"text": "x"}), ("done", done(grounded(["a"])))],
        [("replace", {"text": "x"}), ("token", {"text": "y "}), ("done", done(grounded([])))],
        [("token", {"text": "Hola ", "events": [{"id": "a"}]}), ("done", done(grounded(["a"])))],
        [("token", {"text": "Hola "}), ("done", done(grounded(["a", "b", "c", "d"])))],
        [],
    ],
)
def test_anything_else_fails_the_model_stream_check(frames: list) -> None:
    assert not smoke.stream_ok(frames, "model")


def listing(ids: list[str], status: int = 200) -> httpx.Response:
    return httpx.Response(status, json={"items": [{"id": i} for i in ids], "total": len(ids)})


def test_every_upcoming_event_and_the_draft_are_shown_when_they_fit() -> None:
    ids = [str(UUID(int=n)) for n in range(1, 50)]
    assert smoke.shown_without_model(listing(ids), DRAFT) == [*ids, DRAFT]


def test_a_catalog_too_big_to_show_whole_gives_no_shown_list() -> None:
    ids = [str(UUID(int=n)) for n in range(1, 51)]
    assert smoke.shown_without_model(listing(ids), DRAFT) is None


def test_an_unavailable_catalog_gives_no_shown_list() -> None:
    assert smoke.shown_without_model(listing([], status=503), DRAFT) is None


def test_a_partial_page_of_the_catalog_gives_no_shown_list() -> None:
    reply = httpx.Response(200, json={"items": [{"id": DRAFT}], "total": 2})
    assert smoke.shown_without_model(reply, str(UUID(int=7))) is None


# A fake Gateway that answers the chat as design D9 says, for the chat section of the smoke.

CATALOG = [str(UUID(int=n)) for n in range(1, 13)]
PURCHASED = CATALOG[0]
OWNER_TOKEN = "owner-token"
MODEL_REPLIES = ("grounded", "grounded_empty", *smoke.MODEL_FALLBACK_REASONS)


class FakeClock:
    """Wall-clock seconds the fake Gateway moves forward on every chat request."""

    def __init__(self, now: float = 1_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


class FakeGateway:
    """Chat, the catalog, event details, registration and login. `reply` is what a page that is not
    empty gets: `disabled`, `grounded` (cites two), `grounded_empty` (cites none) or a model
    fallback reason. The counter is a fixed window on `clock`. Flags break one rule at a time."""

    def __init__(
        self,
        limit: int = 5,
        reply: str = "disabled",
        *,
        catalog: list[str] | None = None,
        clock: FakeClock | None = None,
        step: float = 0.0,
        window: int = 600,
        **breaks: bool,
    ) -> None:
        self.limit = limit
        self.reply = reply
        self.catalog = CATALOG if catalog is None else catalog
        self.clock = clock or FakeClock()
        self.step = step
        self.window = window
        self.breaks = breaks
        self.counts: dict[tuple[str, int], int] = {}
        self.chat_bodies: list[dict] = []
        self.chat_tokens: list[str] = []
        self.model_turns = 0
        self.request_ids = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == smoke.CHAT_PATH:
            return self.chat(request)
        if path == "/api/v1/auth/register":
            return httpx.Response(201, json={})
        if path == "/api/v1/auth/login":
            username = json.loads(request.content)["username"]
            return httpx.Response(200, json={"access_token": username})
        if path == "/api/v1/events":
            return listing(self.catalog[:100])
        event_id = path.rsplit("/", 1)[-1]
        if path.startswith("/api/v1/events/") and event_id in self.catalog:
            return httpx.Response(200, json={"id": event_id, "name": f"Event {event_id}"})
        return httpx.Response(404, json={"detail": "Not found"})

    def chat(self, request: httpx.Request) -> httpx.Response:
        reply = self.chat_json(request)
        wanted = request.headers.get("Accept") == smoke.EVENT_STREAM
        if not wanted or reply.status_code != 200 or self.breaks.get("stream_as_json"):
            return reply
        answer = reply.json()
        if self.breaks.get("stream_purchased"):
            answer["events"] = [{"id": PURCHASED, "name": "Event 1"}]
        if self.breaks.get("stream_events_not_a_list"):
            answer["events"] = None
        text = as_stream(answer, cards_early=bool(self.breaks.get("cards_early")))
        headers = {
            name: value
            for name, value in reply.headers.items()
            if name not in ("content-type", "content-length")
        }
        headers["Content-Type"] = smoke.EVENT_STREAM
        return httpx.Response(200, content=text.encode(), headers=headers)

    def chat_json(self, request: httpx.Request) -> httpx.Response:
        self.clock.now += self.step
        store = {"Cache-Control": "no-store"}
        if self.breaks.get("cacheable"):
            store = {"Cache-Control": "private, max-age=60"}
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        body = json.loads(request.content)
        self.chat_bodies.append(body)
        self.chat_tokens.append(token)
        if not token:
            headers = {**store, "WWW-Authenticate": "Bearer"}
            return httpx.Response(401, json={"detail": "x"}, headers=headers)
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
        key = (token, int(self.clock.now // self.window))
        self.counts[key] = self.counts.get(key, 0) + 1
        if self.counts[key] > self.limit and not self.breaks.get("no_limit"):
            left = self.window - self.clock.now % self.window
            headers = {**store, "Retry-After": str(max(1, int(-(-left // 1))))}
            return httpx.Response(429, json={"detail": "x"}, headers=headers)
        shown = set(body.get("shown_event_ids", []))
        if self.breaks.get("shown_ignored"):
            shown = set()
        excluded = shown if self.breaks.get("purchased_offered") else shown | {PURCHASED}
        page = [e for e in self.catalog if e not in excluded][:5]
        self.request_ids += 1
        headers = {**store, "X-Request-ID": f"{self.request_ids:032x}"}
        if self.breaks.get("hit"):
            headers["X-Cache-Status"] = "HIT"
        if not page:  # the fixed "no tengo más" answer: the model is not called
            answer = {**grounded([], has_more=False), "answer": "No tengo más eventos."}
            return httpx.Response(200, json=answer, headers=headers)
        if self.reply != "disabled":
            self.model_turns += 1
        if self.reply == "grounded":
            answer = grounded(page[:2], has_more=len(page) > 2)
        elif self.reply == "grounded_empty":
            answer = grounded([], has_more=True)
        elif self.reply == "too_many_cards":
            answer = grounded(page[:4])
        else:
            answer = fallback(page[:3], reason=self.reply)
        return httpx.Response(200, json=answer, headers=headers)


def run_chat_section(
    gateway: FakeGateway,
    limit: int = 5,
    expect_chat: str = "disabled",
    window: int = 600,
    now: Callable[[], float] | None = None,
) -> tuple[smoke.Checks, list[str]]:
    lines: list[str] = []
    checks = smoke.Checks(out=lines.append)
    probe = smoke.Probe(
        httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(gateway))
    )
    config = smoke.Config(
        "p" * 20,
        "a" * 20,
        "auto",
        chat_rate_limit=limit,
        expect_chat=expect_chat,
        chat_window_seconds=window,
    )
    smoke.section_chat(
        probe,
        checks,
        config,
        OWNER_TOKEN,
        "customer-token",
        PURCHASED,
        "Event 1",
        DRAFT,
        now=now or gateway.clock,
    )
    return checks, lines


def limited_counts(gateway: FakeGateway) -> list[int]:
    return sorted(n for (token, _), n in gateway.counts.items() if token != "customer-token")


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
    assert limited_counts(gateway) == [6]
    # The customer of the other checks: first, repeat, next page and the streamed message.
    assert sum(n for (token, _), n in gateway.counts.items() if token == "customer-token") == 4
    assert any("chat stream: one replace (the fixed answer) and one done" in line for line in lines)


def test_the_chat_section_names_the_purchased_event_in_its_message() -> None:
    gateway = FakeGateway()
    run_chat_section(gateway)
    answered = [
        body["message"]
        for token, body in zip(gateway.chat_tokens, gateway.chat_bodies, strict=True)
        if token == "customer-token" and len(body["message"]) <= 500
    ]
    assert answered and all("'Event 1'" in message for message in answered)


def test_the_limited_messages_show_every_upcoming_event_so_no_model_is_called() -> None:
    gateway = FakeGateway(limit=5, reply="grounded")
    checks, lines = run_chat_section(gateway, expect_chat="model")
    assert checks.failed == [], lines
    limited = [
        body
        for token, body in zip(gateway.chat_tokens, gateway.chat_bodies, strict=True)
        if token.startswith("smokechat")
    ]
    assert len(limited) == 6
    assert all(set(body["shown_event_ids"]) == {*CATALOG, DRAFT} for body in limited)
    # first, repeat, the next page and the streamed message: the only turns that reach the model
    assert gateway.model_turns == 4
    assert any("5 of 5 limited messages got the fixed answer" in line for line in lines)


def test_with_a_catalog_too_big_to_show_the_limited_messages_reach_the_model() -> None:
    catalog = [str(UUID(int=n)) for n in range(1, 61)]
    gateway = FakeGateway(limit=5, reply="grounded", catalog=catalog)
    checks, lines = run_chat_section(gateway, expect_chat="model")
    assert checks.failed == [], lines
    assert gateway.model_turns == 4 + 5
    assert any("more upcoming events than fit in shown_event_ids" in line for line in lines)


@pytest.mark.parametrize("reply", ["grounded", *smoke.MODEL_FALLBACK_REASONS])
def test_the_chat_section_passes_in_model_mode_on_a_model_reply(reply: str) -> None:
    checks, lines = run_chat_section(FakeGateway(reply=reply), expect_chat="model")
    assert checks.failed == [], lines
    assert any(line.startswith("NOTE: chat: the first reply is") for line in lines)
    assert any(line.startswith("NOTE: chat stream: ") for line in lines)


def test_a_model_reply_that_cites_nothing_passes_and_skips_the_unobservable_next_page() -> None:
    gateway = FakeGateway(reply="grounded_empty")
    checks, lines = run_chat_section(gateway, expect_chat="model")
    assert checks.failed == [], lines
    assert any("the next-page exclusion is not observable" in line for line in lines)
    assert gateway.model_turns == 3  # first, repeat and the stream: no next-page turn


def test_the_disabled_fallback_fails_in_model_mode() -> None:
    checks, _ = run_chat_section(FakeGateway(reply="disabled"), expect_chat="model")
    assert any("a model answer" in label for label in checks.failed)


@pytest.mark.parametrize("reply", ["grounded", *smoke.MODEL_FALLBACK_REASONS])
def test_a_model_reply_fails_in_disabled_mode(reply: str) -> None:
    checks, _ = run_chat_section(FakeGateway(reply=reply), expect_chat="disabled")
    assert any("disabled fallback" in label for label in checks.failed)


def test_more_than_3_events_fail_in_model_mode() -> None:
    checks, _ = run_chat_section(FakeGateway(reply="too_many_cards"), expect_chat="model")
    assert any("at most 3 events" in label for label in checks.failed)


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
        ("stream_as_json", "chat stream: 200 text/event-stream"),
        ("cards_early", "chat stream: "),
        ("stream_purchased", "not the purchased one"),
        ("stream_events_not_a_list", "not the purchased one"),
    ],
)
@pytest.mark.parametrize(("mode", "reply"), [("disabled", "disabled"), ("model", "grounded")])
def test_the_chat_section_fails_on_a_gateway_that_breaks_a_rule(
    broken: str, failed_check: str, mode: str, reply: str
) -> None:
    gateway = FakeGateway(limit=5, reply=reply)
    gateway.breaks = {broken: True}
    checks, lines = run_chat_section(gateway, expect_chat=mode)
    assert any(failed_check in label for label in checks.failed), lines


def test_the_chat_limit_of_the_smoke_must_match_the_service() -> None:
    # The service allows 20 but the smoke believes 5: the 6th message is not refused.
    checks, _ = run_chat_section(FakeGateway(limit=20), limit=5)
    assert any("429" in label for label in checks.failed)


def test_the_429_check_survives_a_window_that_ends_during_the_limited_messages() -> None:
    # 8 chat requests before the limited ones, one second each: the first attempt's messages
    # straddle the end of a window (its 6th message would be the 4th of a fresh window, a 200).
    gateway = FakeGateway(limit=5, clock=FakeClock(600.0 - 8 - 3), step=1.0)
    checks, lines = run_chat_section(gateway)
    assert checks.failed == [], lines
    assert any("window changed during attempt 1" in line for line in lines)
    assert limited_counts(gateway) == [2, 4, 6]  # attempt 1 split 2 + 4, attempt 2 whole


def test_a_window_that_ends_during_both_attempts_fails_the_limit_checks() -> None:
    gateway = FakeGateway(limit=5, clock=FakeClock(0.0), step=11.0, window=60)
    checks, lines = run_chat_section(gateway, window=60)
    failed = " ".join(checks.failed)
    assert "429" in failed and "answered" in failed, lines


def test_a_429_seen_across_a_window_change_is_not_counted_as_a_pass() -> None:
    # The fake Gateway's clock stands still, so it answers 5 and refuses the 6th in both attempts;
    # the smoke's clock moves a whole window per read, so neither attempt sat inside one window and
    # its 200s and 429 prove nothing about the limit.
    ticks = itertools.count(0.0, 600.0)
    gateway = FakeGateway(limit=5)
    checks, lines = run_chat_section(gateway, now=lambda: next(ticks))
    failed = " ".join(checks.failed)
    assert "429" in failed and "answered" in failed, lines
    assert any("window changed during attempt 2: giving up" in line for line in lines)
    assert limited_counts(gateway) == [6, 6]  # two fresh customers, each refused at its 6th
