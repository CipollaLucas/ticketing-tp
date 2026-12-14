"""Disposable real-HTTP smoke of Stage II (recommendations and caching) through the Gateway only.

It runs inside a container of the H5 stack (`h5-recommendations-smoke` in
`docker-compose.h5-gateway-preview.yml`), never calls an internal service URL, refuses anything
but the isolated disposable Gateway, and prints PASS or FAIL for every check. Nothing secret is
printed: passwords come from the environment and tokens are never echoed.

It seeds the synthetic demo dataset first (`demo.seed.run`, idempotent), then covers: cold start
against personalized results, a purchased event excluded on the next request, a preference save
that forces `MISS`, a 304 on a matching `ETag`, 401 and 403, the private signals answering 404
through the Gateway, the public catalog `MISS`, `HIT` and the `BYPASS` with `Authorization`, no
`/api/v1/me/*` response served from the Gateway cache, and the rejected purchase of an
unpublished event that the Gateway still shows from its cache.

The embedding provider is optional, so the smoke reads the mode from the responses. With the
semantic signal `ok` a repeated request must report `X-Recommendations-Cache: HIT`. With it
`disabled` or `unavailable` the response is degraded and degraded lists are never cached (design
D9), so a repeated request must report `MISS`. Both are asserted and the mode is printed.

Correlation ID (task 7.6). `H5_RECOMMENDATIONS_TRACE_ID` is the ID of the first request that makes
Recommendations compute (the cold-start customer's), and the Gateway, Recommendations, Identity and
Ticketing always log it. Events only sees it when Recommendations has no catalog copy: the copy lives
60 s in Redis (`rec:v1:catalog`), is not observable from the response, and is warm when another
recommendation request ran in the last 60 s. So that ID is guaranteed to reach Events only on a freshly
brought-up stack, or after `H5_TRACE_COLD_WAIT_SECONDS=61` (the smoke sleeps before that request). 7.6
must run it that way and confirm the ID in the Events log. The smoke cannot assert which path was taken.

`H5_RECOMMENDATIONS_HIT_OBSERVED=true|false` is printed at the end: true only when a
`X-Recommendations-Cache: HIT` was seen. With `H5_EXPECT_SEMANTIC=ok` the run fails unless the first
response is complete (every signal ok) and a HIT was observed, so the run with a model cannot pass
without proving the cache hit. In a degraded mode the invalidation checks (a purchase, a preference
save) only see a MISS that any implementation would give; they are labeled as such and are not proof.

Chat (`stage-ii-event-chat` task 2.8). `H5_EXPECT_CHAT` says which provider the stack runs:
`disabled` (the preview overlay's default, CI) or `model` (the default of `docker-compose.h5-ollama.yml`);
an explicit value from the shell wins over either. The fresh customer, after its purchase, asks for the
event it bought by name, so a missing exclusion would show. Both modes cover 401 without a bearer, 403
for an owner, 422 for 501 characters, 51 shown ids and 4 history items (nothing echoed), 200s with
`no-store` and no Gateway `HIT` on two identical messages, at most 3 events per reply, all in the catalog
and none purchased, a next page that repeats none of the shown events, and 429 with `Retry-After` once a
second fresh customer passes `H5_CHAT_RATE_LIMIT` within one window of `H5_CHAT_RATE_WINDOW_SECONDS`
(both must equal the service's `CHAT_RATE_LIMIT` and `CHAT_RATE_WINDOW_SECONDS`: the preview overlay
passes the same variables to both, and CI lowers the limit). Only the first reply's check depends on
the mode: `disabled` expects the `disabled` fallback with `has_more`; `model` expects a model answer
(`degraded: false`) or a model fallback (`busy`, `unavailable`, `timeout`, `invalid_output`). In `model`
mode a reply may cite no event, and the next-page check is then reported as not observable.

Last, the same customer sends its message once more as a stream (`Accept: text/event-stream`, task
3.1): the Gateway must answer 200 `text/event-stream` with `no-store` and no `HIT`, and the frames
must be, with `disabled`, one `replace` and one `done` (the disabled fallback); with `model`, `token`
frames then `done`, or a `replace` then `done` with a model reason. In both, `done` is the one last
frame and the only one with events (at most 3, none purchased). NGINX consumes the service's
`X-Accel-Buffering: no`, so the smoke does not expect it; it only notes whether it was seen.

A real turn costs up to `CHAT_TIMEOUT_SECONDS`, so the smoke sends as few as the checks allow: the first,
the repeated, the next-page and the streamed message. The limited customer's messages show every
upcoming event of the catalog (when they fit in the 50 `shown_event_ids`), so the service answers each
with the fixed "no tengo más" text and never calls the model; the limiter counts them all the same,
before retrieval. If the window changes between the first and the last limited message, the limit
check is repeated once with a fresh customer.

Every chat message of the run carries one random marker. `H5_CHAT_MARKER=<marker>` and
`H5_CHAT_TRACE_ID=<32 hex>` are printed so that `scripts/verify_h5_correlation.py` can find the chat
request in the Gateway, Recommendations, Identity and Ticketing logs and prove no log holds the text.

Exit status: 0 every check passed; 1 a check failed or a step could not run; 2 refused to run.
"""

import json
import os
import re
import secrets
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx

from demo import dataset, seed

GATEWAY_URL = "http://h5-gateway:8080"
MIN_PASSWORD_LENGTH = seed.MIN_PASSWORD_LENGTH
EXPECT_VALUES = ("auto", "ok", "disabled")
MAX_COLD_WAIT = 300
# What Ticketing answers for an event Events does not list as published (purchase_admission.py):
# PurchaseAdmissionDenied is a 403 with one of these messages.
UNAVAILABLE_EVENT_DETAILS = ("Event is not available", "Event is not eligible for new purchases")
TRACE_ID = re.compile(r"[0-9a-f]{32}\Z")
OWNER = dataset.ORGANIZERS[0].username
COLD_CUSTOMER = dataset.COLD_START.username
PERSONA = dataset.PERSONAS[0].username  # demo-jazz
FORGED_INTERNAL_TOKEN = {"X-Internal-Service-Token": "disposable-forged-internal-token"}
# The chat (stage-ii-event-chat design D9, D10). The limits are the spec's, not imported: the smoke
# checks the Gateway from outside.
CHAT_PATH = "/api/v1/me/chat"
MAX_CHAT_CHARS = 500
MAX_SHOWN_EVENTS = 50
MAX_HISTORY = 3
MAX_CHAT_CARDS = 3
DEFAULT_CHAT_RATE_LIMIT = 20
# The chat checks send four counted messages as one customer (three JSON, one streamed), apart from
# the customer of the limit check.
MIN_CHAT_RATE_LIMIT = 4
MAX_CHAT_RATE_LIMIT = 100
# The service's CHAT_RATE_WINDOW_SECONDS. At least a minute, so the limit check fits in one window.
DEFAULT_CHAT_WINDOW_SECONDS = 600
MIN_CHAT_WINDOW_SECONDS = 60
MAX_CHAT_WINDOW_SECONDS = 86_400
CHAT_MARKER = re.compile(r"chatmark[0-9a-f]{24}\Z")
# The provider the stack runs: the preview overlay passes disabled, docker-compose.h5-ollama.yml model.
EXPECT_CHAT_VALUES = ("disabled", "model")
# The reasons a model turn may fall back with (design D9); `disabled` comes only from no model.
MODEL_FALLBACK_REASONS = ("busy", "unavailable", "timeout", "invalid_output")
# The stream mode (design D9): the frames a chat stream may hold.
EVENT_STREAM = "text/event-stream"
STREAM_FRAMES = ("token", "replace", "done")


class SmokeRefused(Exception):
    """The environment is not the isolated disposable stack. The message holds no secret."""


class SmokeAbort(Exception):
    """A step the later checks depend on failed. The message holds no secret."""


@dataclass(frozen=True)
class Config:
    password: str
    admin_password: str
    expect_semantic: str
    trace_cold_wait: int = 0
    chat_rate_limit: int = DEFAULT_CHAT_RATE_LIMIT
    expect_chat: str = "disabled"
    chat_window_seconds: int = DEFAULT_CHAT_WINDOW_SECONDS


def validate_environment(env: Mapping[str, str]) -> Config:
    if env.get("H5_DISPOSABLE_UAT") != "yes":
        raise SmokeRefused("REFUSED: the smoke needs H5_DISPOSABLE_UAT=yes (disposable stack only)")
    if env.get("H5_GATEWAY_URL") != GATEWAY_URL:
        raise SmokeRefused(f"REFUSED: H5_GATEWAY_URL must be the isolated {GATEWAY_URL}")
    password = env.get("DEMO_SEED_PASSWORD", "")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise SmokeRefused(
            f"REFUSED: DEMO_SEED_PASSWORD must have at least {MIN_PASSWORD_LENGTH} characters"
        )
    admin_password = env.get("DEMO_ADMIN_PASSWORD", "")
    if not admin_password:
        raise SmokeRefused(
            "REFUSED: DEMO_ADMIN_PASSWORD is required (promotes the demo organizers)"
        )
    expect = env.get("H5_EXPECT_SEMANTIC", "auto") or "auto"
    if expect not in EXPECT_VALUES:
        raise SmokeRefused(f"REFUSED: H5_EXPECT_SEMANTIC must be one of {', '.join(EXPECT_VALUES)}")
    wait_text = env.get("H5_TRACE_COLD_WAIT_SECONDS", "") or "0"
    if not wait_text.isdigit() or not 0 <= int(wait_text) <= MAX_COLD_WAIT:
        raise SmokeRefused(f"REFUSED: H5_TRACE_COLD_WAIT_SECONDS must be 0 to {MAX_COLD_WAIT}")
    limit_text = env.get("H5_CHAT_RATE_LIMIT", "") or str(DEFAULT_CHAT_RATE_LIMIT)
    if (
        not limit_text.isdigit()
        or not MIN_CHAT_RATE_LIMIT <= int(limit_text) <= MAX_CHAT_RATE_LIMIT
    ):
        raise SmokeRefused(
            f"REFUSED: H5_CHAT_RATE_LIMIT must be {MIN_CHAT_RATE_LIMIT} to {MAX_CHAT_RATE_LIMIT}"
            " (the service's CHAT_RATE_LIMIT)"
        )
    window_text = env.get("H5_CHAT_RATE_WINDOW_SECONDS", "") or str(DEFAULT_CHAT_WINDOW_SECONDS)
    if (
        not window_text.isdigit()
        or not MIN_CHAT_WINDOW_SECONDS <= int(window_text) <= MAX_CHAT_WINDOW_SECONDS
    ):
        raise SmokeRefused(
            f"REFUSED: H5_CHAT_RATE_WINDOW_SECONDS must be {MIN_CHAT_WINDOW_SECONDS} to "
            f"{MAX_CHAT_WINDOW_SECONDS} (the service's CHAT_RATE_WINDOW_SECONDS)"
        )
    expect_chat = env.get("H5_EXPECT_CHAT", "")
    if expect_chat not in EXPECT_CHAT_VALUES:
        raise SmokeRefused(
            "REFUSED: H5_EXPECT_CHAT must be disabled or model, the chat provider of the stack "
            "(docker-compose.h5-gateway-preview.yml passes disabled, docker-compose.h5-ollama.yml "
            "passes model; export it to override)"
        )
    return Config(
        password,
        admin_password,
        expect,
        int(wait_text),
        int(limit_text),
        expect_chat,
        int(window_text),
    )


# --- Pure helpers ------------------------------------------------------------------------------


def semantic_mode(body: Mapping[str, Any]) -> str:
    """`ok`, `disabled` or `unavailable`: the state of the semantic signal in a response."""
    return str(body["signals"]["semantic"])


def expected_repeat_cache(body: Mapping[str, Any]) -> str:
    """What the same request must report next: a complete list is cached, a degraded one is not."""
    return "MISS" if body["degraded"] else "HIT"


def complete_when_pinned(expect: str, body: Mapping[str, Any]) -> bool:
    """With the mode pinned to `ok` the response must be complete: otherwise no HIT is possible."""
    return expect != "ok" or not body["degraded"]


def invalidation_note(body: Mapping[str, Any]) -> str:
    """A caveat for the checks that claim a purchase or a preference save invalidates the list."""
    if not body["degraded"]:
        return ""
    return " (degraded list, never cached: the MISS proves nothing about invalidation)"


def hit_summary(observed: bool) -> str:
    return f"H5_RECOMMENDATIONS_HIT_OBSERVED={str(observed).lower()}"


def is_unavailable_event_rejection(reply: httpx.Response) -> bool:
    """The exact answer to a purchase of a draft or unpublished event: 403 and its message."""
    if reply.status_code != 403:
        return False
    try:
        detail = reply.json().get("detail")
    except (ValueError, AttributeError):
        return False
    return detail in UNAVAILABLE_EVENT_DETAILS


def rejection_note(label: str, reply: httpx.Response) -> str:
    """The status and message Ticketing gave, for the transcript (a fixed message, no secret)."""
    try:
        detail = reply.json().get("detail")
    except (ValueError, AttributeError):
        detail = None
    return f"NOTE: {label} answered {reply.status_code} {detail!r}"


def unique_catalog_path() -> str:
    """The Gateway cache key is the full URI: an unused parameter makes it unique per run."""
    return f"/api/v1/events?limit=100&smoke_run={uuid4().hex[:16]}"


def trace_line(trace: str | None) -> str | None:
    return f"H5_RECOMMENDATIONS_TRACE_ID={trace}" if is_trace_id(trace) else None


def mode_matches(expect: str, observed: str) -> bool:
    return expect == "auto" or expect == observed


def item_ids(body: Mapping[str, Any]) -> list[str]:
    return [str(item["event"]["id"]) for item in body["items"]]


def item_names(body: Mapping[str, Any]) -> list[str]:
    return [str(item["event"]["name"]) for item in body["items"]]


def is_trace_id(value: str | None) -> bool:
    return value is not None and TRACE_ID.fullmatch(value) is not None


def chat_marker() -> str:
    """A random word for every chat message of one run; no log may ever hold it."""
    return f"chatmark{secrets.token_hex(12)}"


def chat_marker_line(marker: str) -> str:
    return f"H5_CHAT_MARKER={marker}"


def chat_trace_line(trace: str | None) -> str | None:
    return f"H5_CHAT_TRACE_ID={trace}" if is_trace_id(trace) else None


def too_long_message(marker: str) -> str:
    """One character over the limit, with the marker."""
    return f"{marker} " + "x" * (MAX_CHAT_CHARS + 1 - len(marker) - 1)


def too_many_shown_ids() -> list[str]:
    return [str(uuid4()) for _ in range(MAX_SHOWN_EVENTS + 1)]


def too_much_history(marker: str) -> list[str]:
    return [f"Mensaje anterior {n} {marker}" for n in range(MAX_HISTORY + 1)]


def chat_event_ids(body: Mapping[str, Any]) -> list[str]:
    return [str(event["id"]) for event in body["events"]]


def is_disabled_fallback(body: Mapping[str, Any]) -> bool:
    """The `disabled` provider's answer: the fixed text, 1 to 3 events of the page, more to come."""
    return (
        body.get("degraded") is True
        and body.get("fallback_reason") == "disabled"
        and body.get("has_more") is True
        and isinstance(body.get("answer"), str)
        and bool(body["answer"])
        and 1 <= len(body.get("events", [])) <= MAX_CHAT_CARDS
    )


def is_model_reply(body: Mapping[str, Any]) -> bool:
    """A model turn's answer: `degraded: false` with no reason (grounded, or a fixed answer), or a
    fallback with a model reason; a non-empty answer and at most 3 events either way."""
    events = body.get("events")
    if not isinstance(events, list) or len(events) > MAX_CHAT_CARDS:
        return False
    if not isinstance(body.get("answer"), str) or not body["answer"]:
        return False
    if body.get("degraded") is False:
        return body.get("fallback_reason") is None
    if body.get("degraded") is True:
        return body.get("fallback_reason") in MODEL_FALLBACK_REASONS
    return False


def chat_reply_ok(body: Mapping[str, Any], expect_chat: str) -> bool:
    """The first reply's check, the only one that depends on the provider."""
    return is_disabled_fallback(body) if expect_chat == "disabled" else is_model_reply(body)


def reply_outcome(body: Mapping[str, Any]) -> str:
    if body.get("degraded") is True:
        return f"a fallback ({body.get('fallback_reason')})"
    return "an answer without fallback"


def sse_frames(text: str) -> list[tuple[str, dict[str, Any]]] | None:
    """The frames of a chat stream, or None when the body is not one: every frame is an `event:`
    line naming `token`, `replace` or `done` and one `data:` line with a JSON object, ended by a
    blank line, and nothing else."""
    if not text.endswith("\n\n"):
        return None
    frames: list[tuple[str, dict[str, Any]]] = []
    for block in text.removesuffix("\n\n").split("\n\n"):
        lines = block.split("\n")
        if (
            len(lines) != 2
            or not lines[0].startswith("event: ")
            or not lines[1].startswith("data: ")
        ):
            return None
        name = lines[0].removeprefix("event: ")
        try:
            data = json.loads(lines[1].removeprefix("data: "))
        except ValueError:
            return None
        if name not in STREAM_FRAMES or not isinstance(data, dict):
            return None
        frames.append((name, data))
    return frames


def stream_ok(frames: list[tuple[str, dict[str, Any]]], expect_chat: str) -> bool:
    """A chat stream as design D9 says. In both modes: `done` once and last, at most one `replace`
    and right before `done`, every other frame a non-empty `text` and nothing else (cards only in
    `done`), at most 3 cards. `disabled`: exactly a `replace` and a `done` with the disabled
    fallback (degraded, `disabled`, `has_more`, 1 to 3 events). `model`: `token` frames and a
    `done` without fallback, or a `replace` (after any retracted tokens) and a `done` with a model
    reason."""
    names = [name for name, _ in frames]
    if not names or names.count("done") != 1 or names[-1] != "done" or names.count("replace") > 1:
        return False
    if "replace" in names and names.index("replace") != len(names) - 2:
        return False
    *before, (_, done) = frames
    if any(set(data) != {"text"} or not data["text"] or not isinstance(data["text"], str)
           for _, data in before):  # fmt: skip
        return False
    events = done.get("events")
    if not isinstance(events, list) or len(events) > MAX_CHAT_CARDS:
        return False
    if expect_chat == "disabled":
        return (
            names == ["replace", "done"]
            and done.get("degraded") is True
            and done.get("fallback_reason") == "disabled"
            and done.get("has_more") is True
            and len(events) >= 1
        )
    if "replace" in names:
        return (
            done.get("degraded") is True and done.get("fallback_reason") in MODEL_FALLBACK_REASONS
        )
    return (
        "token" in names and done.get("degraded") is False and done.get("fallback_reason") is None
    )


def retry_after_ok(reply: httpx.Response, window: int = DEFAULT_CHAT_WINDOW_SECONDS) -> bool:
    """`Retry-After` in whole seconds, at least 1 and within the window."""
    value = reply.headers.get("Retry-After", "")
    return value.isdigit() and 1 <= int(value) <= window


def window_index(timestamp: float, window: int) -> int:
    """The service's fixed window: `floor(now / window)`."""
    return int(timestamp // window)


def shown_without_model(reply: httpx.Response, draft_event_id: str) -> list[str] | None:
    """Every upcoming event of the catalog, plus the smoke's own unpublished event (Recommendations'
    catalog copy may still list it for up to 60 s), when they fit in `shown_event_ids`. With them all
    shown no event is left, so the service answers without the model. None when they do not fit or
    the catalog page is not whole."""
    if reply.status_code != 200:
        return None
    body = reply.json()
    ids = [str(item["id"]) for item in body.get("items", [])]
    if len(ids) != body.get("total"):
        return None
    shown = list(dict.fromkeys([*ids, draft_event_id]))
    return shown if len(shown) <= MAX_SHOWN_EVENTS else None


def no_store(reply: httpx.Response) -> bool:
    return reply.headers.get("Cache-Control") == "no-store"


@dataclass
class Checks:
    """The PASS/FAIL ledger. A detail may name a status or an id, never a secret."""

    out: Callable[[str], Any] = print
    passed: int = 0
    failed: list[str] = field(default_factory=list)

    def check(self, label: str, condition: bool, detail: str = "") -> bool:
        if condition:
            self.passed += 1
            self.out(f"PASS: {label}")
        else:
            self.failed.append(label)
            self.out(f"FAIL: {label} ({detail})" if detail else f"FAIL: {label}")
        return condition

    @property
    def ok(self) -> bool:
        return self.passed > 0 and not self.failed


class Probe:
    """A Gateway client that remembers every `/api/v1/me/*` response it saw."""

    def __init__(self, client: httpx.Client) -> None:
        self.client = client
        # (method, path without the query, status, X-Cache-Status or None)
        self.me_responses: list[tuple[str, str, int, str | None]] = []
        # X-Recommendations-Cache of every answer of the recommendations route
        self.recommendation_cache: list[str] = []

    def request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        reply = self.client.request(method, path, **kwargs)
        route = path.split("?", 1)[0]
        if route.startswith("/api/v1/me/"):
            self.me_responses.append(
                (method, route, reply.status_code, reply.headers.get("X-Cache-Status"))
            )
            if route == "/api/v1/me/recommendations":
                self.recommendation_cache.append(reply.headers.get("X-Recommendations-Cache", ""))
        return reply

    def get(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", path, **kwargs)

    def post(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", path, **kwargs)

    def put(self, path: str, **kwargs: Any) -> httpx.Response:
        return self.request("PUT", path, **kwargs)

    def hit_observed(self) -> bool:
        return "HIT" in self.recommendation_cache

    def me_hits(self) -> list[tuple[str, str, int, str | None]]:
        return [seen for seen in self.me_responses if seen[3] == "HIT"]


# --- Steps -------------------------------------------------------------------------------------


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def must(reply: httpx.Response, status: int, label: str) -> Any:
    """A step the rest depends on: anything else aborts the run (the body is not echoed)."""
    if reply.status_code != status:
        raise SmokeAbort(f"{label}: expected {status}, got {reply.status_code}")
    return reply.json() if reply.content else None


def login(probe: Probe, username: str, password: str) -> str:
    reply = probe.post("/api/v1/auth/login", json={"username": username, "password": password})
    return str(must(reply, 200, f"login {username}")["access_token"])


def register_customer(probe: Probe, prefix: str) -> str:
    """A customer of this run only (a random name and password, never printed); its token."""
    name = f"{prefix}{uuid4().hex[:12]}"
    password = secrets.token_urlsafe(24)
    must(
        probe.post(
            "/api/v1/auth/register",
            json={"username": name, "password": password, "display_name": "Smoke customer (demo)"},
        ),
        201,
        f"register the {prefix} customer",
    )
    return login(probe, name, password)


def recommendations(
    probe: Probe, token: str, *, limit: int | None = None, etag: str | None = None
) -> httpx.Response:
    headers = bearer(token) | ({"If-None-Match": etag} if etag else {})
    query = f"?limit={limit}" if limit is not None else ""
    return probe.get(f"/api/v1/me/recommendations{query}", headers=headers)


def cache_status(reply: httpx.Response) -> str:
    return reply.headers.get("X-Recommendations-Cache", "")


def repeat_until(
    probe: Probe, token: str, expected: str, attempts: int = 3
) -> tuple[httpx.Response, int]:
    """Ask again until the cache status is the expected one (at most `attempts` times).

    A real input can change between two requests (the catalog copy lives 60 s, the popularity
    figures 5 min), so one extra request is not a failure; the count is printed.
    """
    reply = recommendations(probe, token)
    for used in range(1, attempts + 1):
        if cache_status(reply) == expected or expected != "HIT" or used == attempts:
            return reply, used
        reply = recommendations(probe, token)
    return reply, attempts


def zone_of(probe: Probe, event_id: str, name: str | None = None) -> str | None:
    reply = probe.get(f"/api/v1/events/{event_id}/inventory")
    if reply.status_code != 200:
        return None
    for zone in reply.json()["zones"]:
        if zone["available"] > 0 and (name is None or zone["name"] == name):
            return str(zone["id"])
    return None


def buy(probe: Probe, token: str, event_id: str, zone_id: str) -> httpx.Response:
    return probe.post(
        "/api/v1/orders",
        json={"event_id": event_id, "items": [{"zone_id": zone_id, "quantity": 1, "seat_ids": []}]},
        headers=bearer(token) | {"Idempotency-Key": f"smoke-{uuid4()}"},
    )


def section_signals_and_auth(probe: Probe, checks: Checks, owner_token: str) -> None:
    for path in (
        "/api/v1/internal/recommendation-signals/popularity",
        f"/api/v1/internal/recommendation-signals/customers/{UUID(int=1)}/purchases",
    ):
        for label, headers in (
            ("without a credential", {}),
            ("with a forged token", FORGED_INTERNAL_TOKEN),
        ):
            reply = probe.get(path, headers=headers)
            checks.check(
                f"the private signals answer 404 through the Gateway {label}: {path.rsplit('/', 1)[-1]}",
                reply.status_code == 404
                and reply.headers.get("Cache-Control") == "no-store"
                and "forged" not in reply.text,
                f"status {reply.status_code}",
            )
    anonymous = probe.get("/api/v1/me/recommendations")
    checks.check(
        "401 with a Bearer challenge for recommendations without a token",
        anonymous.status_code == 401
        and anonymous.headers.get("WWW-Authenticate") == "Bearer"
        and anonymous.headers.get("Cache-Control") == "no-store",
        f"status {anonymous.status_code}",
    )
    invalid = recommendations(probe, "invalid-disposable-token")
    checks.check(
        "401 for recommendations with a token Identity rejects",
        invalid.status_code == 401 and invalid.headers.get("WWW-Authenticate") == "Bearer",
        f"status {invalid.status_code}",
    )
    checks.check(
        "401 for preferences without a token",
        probe.get("/api/v1/me/preferences").status_code == 401,
    )
    forbidden = recommendations(probe, owner_token)
    checks.check(
        "403 for recommendations of an account that is not a customer (event_owner)",
        forbidden.status_code == 403 and forbidden.headers.get("Cache-Control") == "no-store",
        f"status {forbidden.status_code}",
    )
    checks.check(
        "403 for preferences of an account that is not a customer (event_owner)",
        probe.get("/api/v1/me/preferences", headers=bearer(owner_token)).status_code == 403,
    )


def section_cold_vs_personalized(
    probe: Probe, checks: Checks, config: Config, cold_token: str, persona_token: str
) -> str:
    """Returns the observed semantic mode."""
    if config.trace_cold_wait:
        print(f"NOTE: waiting {config.trace_cold_wait} s so the catalog copy expires", flush=True)
        time.sleep(config.trace_cold_wait)
    # The first request that makes Recommendations compute: the one whose ID is printed (7.6).
    cold = recommendations(probe, cold_token)
    persona = recommendations(probe, persona_token)
    must(cold, 200, "cold-start recommendations")
    must(persona, 200, "persona recommendations")
    cold_body, persona_body = cold.json(), persona.json()
    mode = semantic_mode(persona_body)
    print(
        f"H5_RECOMMENDATIONS_SEMANTIC_MODE={mode} degraded={str(persona_body['degraded']).lower()}",
        flush=True,
    )
    checks.check(
        f"the observed semantic mode ({mode}) matches the expected one ({config.expect_semantic})",
        mode_matches(config.expect_semantic, mode),
    )
    checks.check(
        "a cold-start customer gets the popularity strategy",
        cold_body["strategy"] == "popularity" and len(cold_body["items"]) > 0,
        f"strategy {cold_body['strategy']}",
    )
    checks.check(
        "every cold-start item is popular or starting soon",
        all(
            {r["kind"] for r in item["reasons"]} & {"popular", "starting_soon"}
            for item in cold_body["items"]
        ),
    )
    checks.check(
        "a persona with purchases gets the hybrid strategy",
        persona_body["strategy"] == "hybrid",
        f"strategy {persona_body['strategy']}",
    )
    checks.check(
        "the personalized list differs from the cold-start list",
        item_ids(persona_body) != item_ids(cold_body),
    )
    own_theme = {"similar_to_purchase", "same_venue", "same_organizer"}
    checks.check(
        "the persona list has items explained by its purchases",
        any({r["kind"] for r in item["reasons"]} & own_theme for item in persona_body["items"]),
    )
    bought = {
        event.name
        for purchase in next(p for p in dataset.PERSONAS if p.username == PERSONA).purchases
        for event in dataset.EVENTS
        if event.key == purchase.event
    }
    checks.check(
        "the persona list excludes the events it already holds tickets for",
        not bought & set(item_names(persona_body)),
    )
    checks.check(
        "every recommended event is in the future and the list has at most 10 items",
        len(persona_body["items"]) <= 10
        and all(
            datetime.fromisoformat(item["event"]["start_at"]) > datetime.now(UTC)
            for item in persona_body["items"]
        ),
    )
    checks.check(
        "recommendations are private: no-cache, an ETag and Vary: Authorization",
        persona.headers.get("Cache-Control") == "private, no-cache"
        and bool(persona.headers.get("ETag"))
        and "authorization" in persona.headers.get("Vary", "").lower(),
    )
    trace = cold.headers.get("X-Request-ID")
    line = trace_line(trace)
    checks.check(
        "the Gateway correlation ID reaches the recommendation response",
        line is not None,
        "missing or malformed",
    )
    # Task 7.6 correlates this request across the logs. It reaches Events only when the catalog
    # copy was cold (a fresh stack, or H5_TRACE_COLD_WAIT_SECONDS=61); see the module docstring.
    if line is not None:
        print(line, flush=True)
    limit_reply = recommendations(probe, persona_token, limit=50)
    checks.check("limit=50 is rejected with 422", limit_reply.status_code == 422)
    return mode


def section_cache_and_purchase(
    probe: Probe, checks: Checks, config: Config, token: str, draft_event_id: str
) -> tuple[str, str]:
    """One fresh customer: MISS, repeat, 304, a purchase, a preference save. Returns the id and the
    name of the event it bought."""
    first = recommendations(probe, token)
    must(first, 200, "recommendations of the fresh customer")
    first_body = first.json()
    checks.check(
        "a fresh customer is a cold start and the first request is a MISS",
        first_body["strategy"] == "popularity" and cache_status(first) == "MISS",
        f"{first_body['strategy']} {cache_status(first)}",
    )
    if config.expect_semantic == "ok":
        checks.check(
            f"the list of the fresh customer is complete, as the pinned mode {config.expect_semantic} needs",
            complete_when_pinned(config.expect_semantic, first_body),
            f"degraded, signals {first_body['signals']}",
        )
    expected = expected_repeat_cache(first_body)
    repeat, attempts = repeat_until(probe, token, expected)
    checks.check(
        f"the repeated request reports {expected} "
        f"({'complete list, cached' if expected == 'HIT' else 'degraded list, never cached'}; "
        f"{attempts} request{'s' if attempts > 1 else ''})",
        cache_status(repeat) == expected,
        f"got {cache_status(repeat) or 'no header'}",
    )
    etag = repeat.headers.get("ETag", "")
    revalidated = recommendations(probe, token, etag=etag)
    checks.check(
        "a matching If-None-Match gets 304 without a body and keeps the ETag",
        revalidated.status_code == 304
        and revalidated.content == b""
        and revalidated.headers.get("ETag") == etag
        and revalidated.headers.get("Cache-Control") == "private, no-cache",
        f"status {revalidated.status_code}",
    )
    stale = recommendations(probe, token, etag='"not-the-current-etag"')
    checks.check("a non-matching If-None-Match gets the full 200", stale.status_code == 200)

    # A draft event is never recommended, on a computed or on a cached response alike.
    ids = item_ids(first_body) + item_ids(repeat.json()) + item_ids(stale.json())
    checks.check("a draft event is not in any recommendation response", draft_event_id not in ids)

    purchased: str | None = None
    tickets_before = must(probe.get("/api/v1/me/tickets", headers=bearer(token)), 200, "tickets")[
        "total"
    ]
    names = dict(zip(item_ids(repeat.json()), item_names(repeat.json()), strict=True))
    for candidate in item_ids(repeat.json()):
        zone_id = zone_of(probe, candidate)
        if zone_id is None:
            continue
        order = buy(probe, token, candidate, zone_id)
        if order.status_code == 201:
            purchased = candidate
            break
    checks.check("the customer buys a ticket for a recommended event", purchased is not None)
    if purchased is None:
        raise SmokeAbort("no recommended event could be bought")
    after = recommendations(probe, token)
    must(after, 200, "recommendations after the purchase")
    checks.check(
        "the purchased event is excluded from the next recommendations",
        purchased not in item_ids(after.json()),
    )
    checks.check(
        "a purchase invalidates the cached list: the next response is a MISS"
        + invalidation_note(first_body),
        cache_status(after) == "MISS",
        f"got {cache_status(after) or 'no header'}",
    )
    again, attempts = repeat_until(probe, token, expected_repeat_cache(after.json()))
    checks.check(
        f"the purchased event is still excluded on the repeated request ({cache_status(again)})",
        purchased not in item_ids(again.json())
        and cache_status(again) == expected_repeat_cache(after.json()),
    )
    tickets_after = must(probe.get("/api/v1/me/tickets", headers=bearer(token)), 200, "tickets")[
        "total"
    ]
    checks.check("the purchase created exactly one ticket", tickets_after == tickets_before + 1)

    saved = probe.put(
        "/api/v1/me/preferences",
        json={"text": "jazz en vivo con saxo y piano"},
        headers=bearer(token),
    )
    checks.check(
        "preferences are saved with no-store",
        saved.status_code == 200 and saved.headers.get("Cache-Control") == "no-store",
        f"status {saved.status_code}",
    )
    forced = recommendations(probe, token)
    must(forced, 200, "recommendations after saving preferences")
    checks.check(
        "a preference save forces a MISS" + invalidation_note(first_body),
        cache_status(forced) == "MISS",
        f"got {cache_status(forced) or 'no header'}",
    )
    expected = expected_repeat_cache(forced.json())
    following, attempts = repeat_until(probe, token, expected)
    checks.check(
        f"the request after the MISS reports {expected} ({attempts} request{'s' if attempts > 1 else ''})",
        cache_status(following) == expected,
        f"got {cache_status(following) or 'no header'}",
    )
    checks.check(
        "the purchased event stays excluded after the preference save",
        purchased not in item_ids(forced.json()) and purchased not in item_ids(following.json()),
    )
    return purchased, names[purchased]


def create_draft_event(probe: Probe, owner_token: str) -> tuple[str, str]:
    start = datetime.now(UTC) + timedelta(days=21)
    event = must(
        probe.post(
            "/api/v1/events",
            json={
                "name": f"Smoke draft event {uuid4().hex[:10]} (demo)",
                "description": "Disposable event of the Stage II smoke, never recommended.",
                "venue": "Disposable fixture",
                "start_at": start.isoformat(),
                "end_at": (start + timedelta(hours=2)).isoformat(),
            },
            headers=bearer(owner_token),
        ),
        201,
        "create the smoke event",
    )
    event_id = str(event["id"])
    zone = must(
        probe.post(
            f"/api/v1/events/{event_id}/zones",
            json={
                "name": "General",
                "mode": "general",
                "price_minor": 2500,
                "currency": "ARS",
                "capacity": 5,
                "seats": [],
            },
            headers=bearer(owner_token),
        ),
        201,
        "create the zone of the smoke event",
    )
    return event_id, str(zone["id"])


def section_unpublished(
    probe: Probe, checks: Checks, owner_token: str, customer_token: str, event_id: str, zone_id: str
) -> None:
    """The event is a draft, is published, read through the Gateway cache, then unpublished."""
    owner = bearer(owner_token)

    def tickets() -> int:
        reply = probe.get("/api/v1/me/tickets", headers=bearer(customer_token))
        return int(must(reply, 200, "tickets")["total"])

    before = tickets()
    draft = buy(probe, customer_token, event_id, zone_id)
    print(rejection_note("the purchase of the draft event", draft), flush=True)
    checks.check(
        "a purchase of a draft event is rejected: 403 and its message",
        is_unavailable_event_rejection(draft),
        f"status {draft.status_code}",
    )
    must(probe.post(f"/api/v1/events/{event_id}/publish", json={}, headers=owner), 200, "publish")
    first = probe.get(f"/api/v1/events/{event_id}")
    second = probe.get(f"/api/v1/events/{event_id}")
    checks.check(
        "the published detail is read through the Gateway: MISS, then HIT",
        (
            first.status_code,
            first.headers.get("X-Cache-Status"),
            second.headers.get("X-Cache-Status"),
        )
        == (200, "MISS", "HIT"),
        f"{first.headers.get('X-Cache-Status')} then {second.headers.get('X-Cache-Status')}",
    )
    must(
        probe.post(f"/api/v1/events/{event_id}/unpublish", json={}, headers=owner), 200, "unpublish"
    )
    cached = probe.get(f"/api/v1/events/{event_id}")
    checks.check(
        "the Gateway still shows the unpublished event from its cache (HIT, 200)",
        cached.status_code == 200 and cached.headers.get("X-Cache-Status") == "HIT",
        f"{cached.status_code} {cached.headers.get('X-Cache-Status')}",
    )
    fresh = probe.get(f"/api/v1/events/{event_id}", headers=bearer(customer_token))
    checks.check(
        "an authenticated read bypasses the cache and sees the truth (BYPASS, 404)",
        fresh.status_code == 404 and fresh.headers.get("X-Cache-Status") == "BYPASS",
        f"{fresh.status_code} {fresh.headers.get('X-Cache-Status')}",
    )
    rejected = buy(probe, customer_token, event_id, zone_id)
    print(rejection_note("the purchase of the unpublished event", rejected), flush=True)
    checks.check(
        "the purchase of the unpublished event is rejected (403 and its message) "
        "although the cache still shows it",
        is_unavailable_event_rejection(rejected),
        f"status {rejected.status_code}",
    )
    checks.check("no ticket was created by either rejected purchase", tickets() == before)
    listing = recommendations(probe, customer_token, limit=20)
    must(listing, 200, "recommendations after the rejections")
    checks.check(
        "the smoke event is not recommended (draft-state exclusion only)",
        event_id not in item_ids(listing.json()),
    )


def section_catalog(probe: Probe, checks: Checks, customer_token: str) -> None:
    # The Gateway cache key is the whole URI (no proxy_cache_key), so an unused parameter that is
    # unique to this run makes the first read a MISS even on a rerun.
    path = unique_catalog_path()
    first, second = probe.get(path), probe.get(path)
    checks.check(
        "the anonymous public catalog is a MISS, then a HIT",
        (
            first.status_code,
            first.headers.get("X-Cache-Status"),
            second.headers.get("X-Cache-Status"),
        )
        == (200, "MISS", "HIT"),
        f"{first.status_code} {first.headers.get('X-Cache-Status')} then "
        f"{second.headers.get('X-Cache-Status')}",
    )
    checks.check(
        "the public catalog carries the shared-cache policy and an ETag",
        first.headers.get("Cache-Control") == "public, max-age=10, s-maxage=30"
        and bool(first.headers.get("ETag")),
        str(first.headers.get("Cache-Control")),
    )
    bypassed = probe.get(path, headers=bearer(customer_token))
    checks.check(
        "the catalog read with Authorization is a BYPASS",
        bypassed.status_code == 200 and bypassed.headers.get("X-Cache-Status") == "BYPASS",
        f"{bypassed.status_code} {bypassed.headers.get('X-Cache-Status')}",
    )
    after = probe.get(path)
    checks.check(
        "the Authorization read neither stored nor replaced the shared copy",
        after.headers.get("X-Cache-Status") == "HIT",
        str(after.headers.get("X-Cache-Status")),
    )


def chat(
    probe: Probe,
    token: str | None,
    message: str,
    shown: list[str] | None = None,
    history: list[str] | None = None,
) -> httpx.Response:
    body: dict[str, Any] = {"message": message}
    if shown is not None:
        body["shown_event_ids"] = shown
    if history is not None:
        body["history"] = history
    return probe.post(CHAT_PATH, json=body, headers=bearer(token) if token else {})


def section_chat(
    probe: Probe,
    checks: Checks,
    config: Config,
    owner_token: str,
    token: str,
    purchased_id: str,
    purchased_name: str,
    draft_event_id: str,
    now: Callable[[], float] = time.time,
) -> None:
    """The chat through the Gateway (task 2.8), with the provider `config.expect_chat` names.
    `token` belongs to a customer who bought `purchased_id`; its message names that event, so the
    event would be first on the page if the exclusion were missing. `draft_event_id` is the smoke's
    own event, unpublished a moment ago. `now` is the wall clock the service's window follows."""
    model = config.expect_chat == "model"
    marker = chat_marker()
    # Printed so that the correlation check can prove no service log holds the message text.
    checks.out(chat_marker_line(marker))
    message = f"Quiero ir a '{purchased_name}' o a algo parecido, ¿qué me recomendás? {marker}"

    anonymous = chat(probe, None, message)
    checks.check(
        "chat: 401 with a Bearer challenge without a token, no-store",
        anonymous.status_code == 401
        and anonymous.headers.get("WWW-Authenticate") == "Bearer"
        and no_store(anonymous),
        f"status {anonymous.status_code}",
    )
    owner = chat(probe, owner_token, message)
    checks.check(
        "chat: 403 for an account that is not a customer (event_owner), no-store",
        owner.status_code == 403 and no_store(owner),
        f"status {owner.status_code}",
    )
    for label, reply in (
        ("a message of 501 characters", chat(probe, token, too_long_message(marker))),
        ("51 shown event ids", chat(probe, token, message, shown=too_many_shown_ids())),
        ("4 history items", chat(probe, token, message, history=too_much_history(marker))),
    ):
        checks.check(
            f"chat: 422 for {label}, no-store, nothing echoed",
            reply.status_code == 422 and no_store(reply) and marker not in reply.text,
            f"status {reply.status_code}",
        )

    first = chat(probe, token, message)
    first_body = must(first, 200, "the first chat message")
    checks.check(
        "chat: 200 with a model answer (degraded false) or a model fallback "
        f"({', '.join(MODEL_FALLBACK_REASONS)})"
        if model
        else "chat: 200 with the disabled fallback (degraded, fallback_reason disabled, has_more)",
        chat_reply_ok(first_body, config.expect_chat),
        f"degraded {first_body.get('degraded')}, reason {first_body.get('fallback_reason')}, "
        f"has_more {first_body.get('has_more')}, {len(first_body.get('events', []))} events",
    )
    checks.out(
        f"NOTE: chat: the first reply is {reply_outcome(first_body)} with "
        f"{len(first_body.get('events', []))} events"
    )
    trace = chat_trace_line(first.headers.get("X-Request-ID"))
    checks.check("chat: the Gateway correlation ID reaches the chat response", trace is not None)
    if trace is not None:
        checks.out(trace)

    repeat = chat(probe, token, message)
    repeat_body = must(repeat, 200, "the repeated chat message")
    checks.check(
        "chat: two identical messages are both no-store, neither a Gateway HIT, and "
        "Recommendations answered both",
        no_store(first)
        and no_store(repeat)
        and "HIT" not in (first.headers.get("X-Cache-Status"), repeat.headers.get("X-Cache-Status"))
        and first.headers.get("X-Request-ID") != repeat.headers.get("X-Request-ID"),
        f"Cache-Control {first.headers.get('Cache-Control')} / {repeat.headers.get('Cache-Control')}, "
        f"X-Cache-Status {first.headers.get('X-Cache-Status')} / "
        f"{repeat.headers.get('X-Cache-Status')}",
    )

    bodies = [first_body, repeat_body]
    shown = list(dict.fromkeys(chat_event_ids(first_body) + chat_event_ids(repeat_body)))
    if shown or not model:
        more = chat(probe, token, message, shown=shown, history=[message])
        more_body = must(more, 200, "the chat message with shown events")
        bodies.append(more_body)
        again = chat_event_ids(more_body)
        checks.check(
            f"chat: the next page holds none of the shown events ({len(shown)} shown, "
            f"{len(again)} returned)",
            (model or bool(again)) and not set(again) & set(shown) and no_store(more),
            f"{len(set(again) & set(shown))} repeated",
        )
    else:  # a model may cite nothing; the disabled fallback always returns events
        checks.out(
            "NOTE: chat: the next-page exclusion is not observable: the model cited no event in "
            "either reply (not counted)"
        )

    returned = {event_id for body in bodies for event_id in chat_event_ids(body)}
    names = {str(event["id"]): event["name"] for body in bodies for event in body["events"]}
    in_catalog = [
        event_id
        for event_id in sorted(returned)
        if (detail := probe.get(f"/api/v1/events/{event_id}", headers=bearer(token))).status_code
        == 200
        and detail.json().get("name") == names[event_id]
    ]
    checks.check(
        f"chat: every reply has at most 3 events, all in the catalog ({len(in_catalog)} of "
        f"{len(returned)})",
        all(len(body["events"]) <= MAX_CHAT_CARDS for body in bodies)
        and len(in_catalog) == len(returned)
        and (model or len(returned) > 0),
    )
    checks.check(
        "chat: no chat event is purchased (the event the customer bought, named in the message, "
        "is excluded)",
        purchased_id not in returned,
    )
    section_chat_limit(probe, checks, config, token, marker, draft_event_id, now)
    section_chat_stream(probe, checks, config, token, message, purchased_id)


def section_chat_stream(
    probe: Probe, checks: Checks, config: Config, token: str, message: str, purchased_id: str
) -> None:
    """The customer's message once more, as a stream through the Gateway's chat location
    (task 3.1). Its frames are checked whole: the provider `disabled` answers at once, and a model
    turn ends within `CHAT_TIMEOUT_SECONDS`, below the client's timeout."""
    reply = probe.post(
        CHAT_PATH, json={"message": message}, headers={**bearer(token), "Accept": EVENT_STREAM}
    )
    media_type = reply.headers.get("Content-Type", "").split(";")[0].strip()
    checks.check(
        "chat stream: 200 text/event-stream through the Gateway, no-store, not a Gateway HIT",
        reply.status_code == 200
        and media_type == EVENT_STREAM
        and no_store(reply)
        and reply.headers.get("X-Cache-Status") != "HIT",
        f"status {reply.status_code}, Content-Type {reply.headers.get('Content-Type')}, "
        f"Cache-Control {reply.headers.get('Cache-Control')}, "
        f"X-Cache-Status {reply.headers.get('X-Cache-Status')}",
    )
    frames = sse_frames(reply.text) if reply.status_code == 200 else None
    names = [name for name, _ in frames or []]
    checks.check(
        "chat stream: token frames then done, or one replace then done with a model reason"
        if config.expect_chat == "model"
        else "chat stream: one replace (the fixed answer) and one done (the disabled fallback)",
        frames is not None and stream_ok(frames, config.expect_chat),
        "not a chat stream"
        if frames is None
        else f"frames {names}, done {[data for name, data in frames if name == 'done'][-1:]}",
    )
    if not frames or names[-1] != "done":
        return
    done = frames[-1][1]
    cards = done.get("events")
    cards = cards if isinstance(cards, list) else []
    events = [str(card.get("id")) if isinstance(card, dict) else "?" for card in cards]
    checks.check(
        "chat stream: done holds at most 3 events and not the purchased one",
        isinstance(done.get("events"), list)
        and len(events) <= MAX_CHAT_CARDS
        and purchased_id not in events,
        f"{len(events)} events",
    )
    checks.out(
        f"NOTE: chat stream: {names.count('token')} token, {names.count('replace')} replace and "
        f"1 done frames; done degraded {done.get('degraded')}, reason "
        f"{done.get('fallback_reason')}, {len(events)} events; X-Accel-Buffering "
        f"{'seen' if 'X-Accel-Buffering' in reply.headers else 'not seen'} (NGINX consumes it)"
    )


def section_chat_limit(
    probe: Probe,
    checks: Checks,
    config: Config,
    token: str,
    marker: str,
    draft_event_id: str,
    now: Callable[[], float],
) -> None:
    """A fresh customer sends `chat_rate_limit` messages, all answered, then one more: 429. The
    messages show every upcoming event when they fit, so no model is called. A window that ends
    between the first and the last message resets the counter, so that attempt is repeated once
    with another fresh customer."""
    limit, window = config.chat_rate_limit, config.chat_window_seconds
    shown = shown_without_model(
        probe.get("/api/v1/events?limit=100", headers=bearer(token)), draft_event_id
    )
    if shown is None:
        checks.out(
            "NOTE: chat: the catalog has more upcoming events than fit in shown_event_ids: every "
            "limited message reaches the chat provider"
        )
    replies: list[httpx.Response] = []
    refused: httpx.Response | None = None
    rolled = True
    for attempt in (1, 2):
        start = window_index(now(), window)
        limited = register_customer(probe, "smokechat")
        replies = [
            chat(probe, limited, f"Busco algo para el fin de semana, mensaje {n} {marker}", shown)
            for n in range(1, limit + 1)
        ]
        refused = chat(probe, limited, f"Uno más, por favor {marker}", shown)
        rolled = window_index(now(), window) != start
        if not rolled:
            break
        checks.out(
            f"NOTE: chat: the rate-limit window changed during attempt {attempt}: "
            + ("repeating with a fresh customer" if attempt == 1 else "giving up")
        )
    assert refused is not None
    statuses = [reply.status_code for reply in replies]
    fixed = sum(
        1
        for reply in replies
        if reply.status_code == 200
        and not reply.json().get("events")
        and reply.json().get("has_more") is False
    )
    checks.out(
        f"NOTE: chat: {fixed} of {limit} limited messages got the fixed answer without events "
        "(the model is not called for them)"
    )
    window_note = ", the window changed in both attempts" if rolled else ""
    checks.check(
        f"chat: the first {limit} messages of a customer are answered",
        statuses == [200] * limit and not rolled,
        f"statuses {sorted(set(statuses))}{window_note}",
    )
    checks.check(
        f"chat: message {limit + 1} gets 429 with Retry-After and no-store",
        refused.status_code == 429
        and retry_after_ok(refused, window)
        and no_store(refused)
        and not rolled,
        f"status {refused.status_code}, Retry-After {refused.headers.get('Retry-After')}"
        f"{window_note}",
    )


def section_revocation(probe: Probe, checks: Checks, token: str) -> None:
    must(probe.post("/api/v1/auth/logout", headers=bearer(token)), 204, "logout")
    revoked = recommendations(probe, token)
    checks.check(
        "a revoked session gets 401: no cached authorization is involved",
        revoked.status_code == 401 and revoked.headers.get("WWW-Authenticate") == "Bearer",
        f"status {revoked.status_code}",
    )


def run(client: httpx.Client, config: Config, out: Callable[[str], Any] = print) -> Checks:
    checks = Checks(out=out)
    probe = Probe(client)
    must(probe.get("/health"), 200, "Gateway health")
    lines: list[str] = []
    seed.run(
        client,
        password=config.password,
        admin_password=config.admin_password,
        out=lines.append,
    )
    checks.check(
        f"the demo dataset is seeded through the Gateway ({lines[-1] if lines else ''})", True
    )

    owner_token = login(probe, OWNER, config.password)
    cold_token = login(probe, COLD_CUSTOMER, config.password)
    persona_token = login(probe, PERSONA, config.password)
    fresh_token = register_customer(probe, "smoke")
    event_id, zone_id = create_draft_event(probe, owner_token)

    section_signals_and_auth(probe, checks, owner_token)
    section_cold_vs_personalized(probe, checks, config, cold_token, persona_token)
    purchased_id, purchased_name = section_cache_and_purchase(
        probe, checks, config, fresh_token, event_id
    )
    section_unpublished(probe, checks, owner_token, fresh_token, event_id, zone_id)
    section_catalog(probe, checks, fresh_token)
    section_chat(
        probe, checks, config, owner_token, fresh_token, purchased_id, purchased_name, event_id
    )
    section_revocation(probe, checks, fresh_token)

    if config.expect_semantic == "ok":
        checks.check(
            "a complete response was served from the cache (HIT observed, as the pinned mode needs)",
            probe.hit_observed(),
        )
    out(hit_summary(probe.hit_observed()))
    hits = probe.me_hits()
    checks.check(
        f"no /api/v1/me/* response was served from the Gateway cache ({len(probe.me_responses)} seen)",
        not hits and len(probe.me_responses) > 0,
        f"{len(hits)} with X-Cache-Status HIT",
    )
    return checks


def main(env: Mapping[str, str] | None = None) -> int:
    try:
        config = validate_environment(os.environ if env is None else env)
    except SmokeRefused as refused:
        print(refused, file=sys.stderr)
        return 2
    try:
        with httpx.Client(base_url=GATEWAY_URL, timeout=20, trust_env=False) as client:
            checks = run(client, config)
    except (SmokeAbort, seed.SeedError) as error:
        print(f"FAIL: the smoke could not go on: {error}")
        return 1
    except httpx.RequestError as error:
        print(f"FAIL: the Gateway is unreachable ({type(error).__name__})")
        return 1
    if not checks.ok:
        print(f"FAIL: {len(checks.failed)} check(s) failed, {checks.passed} passed")
        return 1
    print(f"PASS: all {checks.passed} Stage II recommendation, cache and chat checks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
