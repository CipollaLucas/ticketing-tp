"""Static contract regression for the opt-in H5 Gateway (no running services needed).

Besides route ownership it enforces the caching policy of ADR-0015 (design D8): the shared
``proxy_cache`` may appear ONLY in the two public Events locations, and it must never mix
authenticated and anonymous responses.

The chat location (``stage-ii-event-chat`` design D12) is the only one that may turn
``proxy_buffering`` off or change ``proxy_read_timeout``, and its read timeout must be at least
35 s, above the service's 30 s ceiling for the chat deadline. Every other route keeps the global
5 s, so a slow upstream elsewhere still fails fast.
"""
from pathlib import Path
import re

CONF = Path(__file__).resolve().parents[1] / "gateway" / "three-service-preview.conf"

# The only locations allowed to carry proxy_cache* directives (anonymous public Events reads).
PUBLIC_EVENTS_LOCATIONS = ("= /api/v1/events", "/api/v1/events/")

# Directives every public Events location must carry, verbatim (whitespace-normalised).
REQUIRED_CACHE_DIRECTIVES = (
    "proxy_cache public_events",
    "proxy_cache_bypass $http_authorization",
    "proxy_no_cache $http_authorization",
    "proxy_cache_lock on",
    "proxy_cache_lock_timeout 3s",
    "proxy_cache_revalidate on",
    "proxy_cache_use_stale error timeout updating http_500 http_502 http_503 http_504",
    "add_header X-Cache-Status $upstream_cache_status always",
    # A cache HIT replays the stored upstream headers, including the X-Request-ID of the request
    # that filled the entry. The cached locations hide it and answer with the id of the CURRENT
    # request, the one the Gateway logs (critic S2-GW-CACHE-HIT-STALE-REQUEST-ID).
    "proxy_hide_header X-Request-ID",
    "add_header X-Request-ID $request_id always",
)

# Never allowed, not even inside the public locations: the TTL comes from the upstream
# Cache-Control, revalidation is synchronous, the default key is kept and only GET/HEAD are stored.
FORBIDDEN_CACHE_DIRECTIVES = (
    "proxy_cache_valid",
    "proxy_cache_background_update",
    "proxy_cache_key",
    "proxy_cache_methods",
    "proxy_ignore_headers",
)

# Exact-match locations and the single service that owns each (design D11 hostnames).
EXACT_ROUTE_OWNERS = {
    "= /api/v1/orders": "http://h4-ticketing:8003",
    "= /api/v1/me/tickets": "http://h4-ticketing:8003",
    "= /api/v1/me/recommendations": "http://h5-recommendations:8004",
    "= /api/v1/me/preferences": "http://h5-recommendations:8004",
    "= /api/v1/me/chat": "http://h5-recommendations:8004",
}

# The chat location (stage-ii-event-chat design D12): unbuffered, a longer read timeout and a
# small request body. The global read timeout of every other route stays 5 s.
CHAT_LOCATION = "= /api/v1/me/chat"
CHAT_MIN_READ_TIMEOUT_SECONDS = 35
CHAT_REQUIRED_DIRECTIVES = ("proxy_buffering off", "client_max_body_size 16k")
GLOBAL_READ_TIMEOUT = "server: proxy_read_timeout 5s"

# NGINX time units (https://nginx.org/en/docs/syntax.html); a bare number is seconds.
_TIME_UNITS = {
    "ms": 0.001, "s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800, "M": 2592000, "y": 31536000,
}
_TIME_PART = re.compile(r"(\d+)(ms|s|m|h|d|w|M|y)?")


def _tokenize(text: str):
    """Yield (kind, value) with kind in {'{', '}', ';', 'word'}; comments dropped, quotes kept whole."""
    i, n = 0, len(text)
    word: list[str] = []

    def flush():
        if word:
            token = "".join(word)
            word.clear()
            return token
        return None

    while i < n:
        ch = text[i]
        if ch == "#":
            token = flush()
            if token:
                yield "word", token
            while i < n and text[i] != "\n":
                i += 1
            continue
        if ch in "'\"":
            end = i + 1
            while end < n and text[end] != ch:
                end += 2 if text[end] == "\\" else 1
            word.append(text[i : end + 1])
            i = end + 1
            continue
        if ch in "{};":
            token = flush()
            if token:
                yield "word", token
            yield ch, ch
        elif ch.isspace():
            token = flush()
            if token:
                yield "word", token
        else:
            word.append(ch)
        i += 1
    token = flush()
    if token:
        yield "word", token


def _parse(text: str):
    """Return (top_directives, locations) where each directive is a whitespace-joined string.

    top_directives are the directives outside any ``location`` (http and server level, with a
    ``server:`` prefix for the ones inside ``server``). locations maps the normalised location
    header (e.g. ``= /api/v1/events``) to the list of its directives.
    """
    stack: list[str] = []  # block headers currently open
    words: list[str] = []
    top: list[str] = []
    locations: dict[str, list[str]] = {}
    for kind, value in _tokenize(text):
        if kind == "word":
            words.append(value)
        elif kind == ";":
            directive = " ".join(words)
            words = []
            if not directive:
                continue
            in_location = next((b for b in stack if b.startswith("location ")), None)
            if in_location is not None:
                locations.setdefault(in_location[len("location ") :], []).append(directive)
            else:
                top.append(("server: " if "server" in stack else "") + directive)
        elif kind == "{":
            header = " ".join(words)
            words = []
            stack.append(header)
            if header.startswith("location "):
                locations.setdefault(header[len("location ") :], [])
        else:  # "}"
            words = []
            stack.pop()
    return top, locations


def _name(directive: str) -> str:
    return directive.removeprefix("server: ").split(" ", 1)[0]


def _seconds(value: str) -> float:
    """An NGINX time (``35s``, ``1m30s``, ``35000ms``, ``35``) in seconds; AssertionError otherwise."""
    parts = list(_TIME_PART.finditer(value))
    if not value or "".join(part.group(0) for part in parts) != value:
        raise AssertionError(f"proxy_read_timeout {value!r} is not an NGINX time")
    return sum(int(part.group(1)) * _TIME_UNITS[part.group(2) or "s"] for part in parts)


def _check_chat_location(top: list[str], locations: dict[str, list[str]]) -> None:
    """Only the chat location streams unbuffered and waits longer than the global 5 s."""
    for directive in top:
        name = _name(directive)
        assert directive.removeprefix("server: ").lower() != "proxy_buffering off", (
            f"proxy_buffering off at server or http level; only {CHAT_LOCATION} may set it"
        )
        if name == "proxy_read_timeout":
            assert directive == GLOBAL_READ_TIMEOUT, (
                f"{directive!r}: the global read timeout must stay 'proxy_read_timeout 5s' inside "
                f"server; only {CHAT_LOCATION} may change it"
            )
    assert sum(1 for d in top if d == GLOBAL_READ_TIMEOUT) == 1, (
        "the server must keep the global 'proxy_read_timeout 5s'"
    )
    for header, body in locations.items():
        if header == CHAT_LOCATION:
            continue
        for directive in body:
            assert directive.lower() != "proxy_buffering off", (
                f"proxy_buffering off in location {header}; only {CHAT_LOCATION} may set it"
            )
            assert _name(directive) != "proxy_read_timeout", (
                f"proxy_read_timeout in location {header}; only {CHAT_LOCATION} may change it"
            )
    assert CHAT_LOCATION in locations, f"missing route location {CHAT_LOCATION}"
    chat = locations[CHAT_LOCATION]
    for required in CHAT_REQUIRED_DIRECTIVES:
        assert required in chat, f"{CHAT_LOCATION} must contain '{required};'"
    timeouts = [d.partition(" ")[2] for d in chat if _name(d) == "proxy_read_timeout"]
    assert len(timeouts) == 1, f"{CHAT_LOCATION} must set exactly one proxy_read_timeout"
    assert _seconds(timeouts[0]) >= CHAT_MIN_READ_TIMEOUT_SECONDS, (
        f"{CHAT_LOCATION} must wait at least {CHAT_MIN_READ_TIMEOUT_SECONDS}s "
        f"(proxy_read_timeout {timeouts[0]})"
    )


def check(contents: str) -> None:
    """Raise AssertionError when the Gateway configuration breaks the contract."""
    assert "http://backend:" not in contents and "http://legacy" not in contents
    top, locations = _parse(contents)

    # Caching policy: directives only in the two public Events locations.
    for header, body in locations.items():
        if header in PUBLIC_EVENTS_LOCATIONS:
            continue
        for directive in body:
            assert not _name(directive).startswith("proxy_cache") and _name(directive) != "proxy_no_cache", (
                f"cache directive {directive!r} found in location {header}, "
                "outside the public Events locations"
            )
    for directive in top:
        name = _name(directive)
        if name == "proxy_cache_path":
            continue
        assert not name.startswith("proxy_cache") and name != "proxy_no_cache", (
            f"cache directive {directive!r} found outside the public Events locations"
        )
    paths = [d for d in top if d.startswith("proxy_cache_path ")]
    assert len(paths) == 1, "exactly one proxy_cache_path must be declared at http level (outside server)"
    assert "keys_zone=public_events:" in paths[0], "proxy_cache_path must define the public_events zone"
    assert not any(_name(d) == "proxy_cache_path" for d in top if d.startswith("server: ")), (
        "proxy_cache_path must be declared at http level, not inside server"
    )

    for header in PUBLIC_EVENTS_LOCATIONS:
        assert header in locations, f"missing public Events location {header}"
        body = locations[header]
        assert "proxy_pass http://h3-events:8002" in body, f"{header} must be owned by Events"
        for required in REQUIRED_CACHE_DIRECTIVES:
            assert required in body, f"{header} must contain '{required};'"
        for directive in body:
            assert _name(directive) not in FORBIDDEN_CACHE_DIRECTIVES, (
                f"{header} must not use {_name(directive)} (design D8)"
            )

    # The forbidden directives must not exist anywhere, comments aside.
    flat = list(top) + [d for body in locations.values() for d in body]
    for directive in flat:
        assert _name(directive) not in ("proxy_cache_valid", "proxy_cache_background_update"), (
            f"{_name(directive)} is forbidden (design D8)"
        )

    # Route ownership (unchanged Stage I contract).
    assert "location ^~ /api/v1/internal/" in contents
    assert "location ^~ /api/v1/auth/" in contents
    assert "location ^~ /api/v1/owner/events" in contents
    assert "location = /api/v1/events" in contents
    assert "location /api/v1/events/" in contents
    assert "Idempotency-Key $http_idempotency_key" in contents
    assert "request_time=$request_time" in contents
    assert "location = /api/v1/orders { proxy_pass http://h4-ticketing:8003; }" in contents
    assert "location = /api/v1/me/tickets { proxy_pass http://h4-ticketing:8003; }" in contents
    assert "location ~ ^/api/v1/events/[^/]+/inventory/?$" in contents
    assert "location ~ ^/api/v1/events/[^/]+/zones/?$" in contents
    assert contents.index("location ~ ^/api/v1/events/[^/]+/inventory") < contents.index("location /api/v1/events/")
    assert "proxy_set_header Authorization $http_authorization;" in contents
    assert re.search(r"location ~ \^/api/v1/events/\[\^/\]\+/orders/\?\$\s*\{\s*proxy_pass http://h4-ticketing:8003;", contents)
    assert contents.index("location ~ ^/api/v1/events/") < contents.index("location /api/v1/events/")

    # Stage II: each exact customer route has exactly one owner and forwards Authorization.
    for header, upstream in EXACT_ROUTE_OWNERS.items():
        assert header in locations, f"missing route location {header}"
        body = locations[header]
        assert f"proxy_pass {upstream}" in body, f"{header} must be owned by {upstream}"
        for directive in body:
            if _name(directive) == "proxy_set_header" and directive.split()[1].lower() == "authorization":
                raise AssertionError(f"{header} must inherit the Authorization forwarding, not override it")
    assert "server: proxy_set_header Authorization $http_authorization" in top, (
        "the server must forward Authorization to every upstream"
    )

    # Stage II chat: the only unbuffered location, and the only one with a longer read timeout.
    _check_chat_location(top, locations)

    # Browsers never reach service-to-service endpoints; unknown API routes stay fail-closed.
    internal = locations.get("^~ /api/v1/internal/", [])
    assert any(d.startswith("return 404") for d in internal), "/api/v1/internal/ must answer 404"
    fallback = locations.get("/api/", [])
    assert any(d.startswith("return 503") for d in fallback), "the /api/ fallback must answer 503"


def main() -> None:
    check(CONF.read_text(encoding="utf-8"))
    print("PASS: H5 preview routing declaration and fail-closed defaults")


if __name__ == "__main__":
    main()
