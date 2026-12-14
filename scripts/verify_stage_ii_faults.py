"""Stage II fault injection, run from the host against the disposable H5 stack (task 7.5).

It drives the Gateway at http://127.0.0.1:8091 as a seeded demo customer and stops, one at a time,
the two dependencies the cache design says can fail:

1. Redis stopped: `/api/v1/me/recommendations` still answers 200 with `X-Recommendations-Cache:
   BYPASS` (design D9). Redis is restarted and the cache is used again.
2. Events stopped: the public catalog is served by the Gateway from its stored copy with
   `X-Cache-Status: STALE` (D8). Recommendations answers 200 from the Redis catalog copy while it
   exists (`rec:v1:catalog`, 60 s, D9) and 503 once the copy is gone (specification:
   "Events catalog unavailable without a cached copy"). Both states are made explicit: the copy is
   checked with `EXISTS` before each request, and removed with `DEL rec:v1:catalog` (never FLUSHALL).
3. Provider disabled: the default stack runs `EMBEDDING_PROVIDER=disabled`, so the response must be
   degraded with `signals.semantic == "disabled"` (Ollama is not started and its volume is not used).

Whatever was stopped is restarted in a `finally`, also on a failed assertion, Ctrl-C or SIGTERM
(not on SIGKILL, which cannot be handled). A PASS or
FAIL line is printed per check and a final summary; the exit status is 0 only if every check passed.
Never printed: tokens, passwords, response bodies other than a summary of the recommendation body.

Usage (stack already up and seeded; the environment holds the same process-only secrets the stack
was started with, plus DEMO_SEED_PASSWORD):

    H5_DISPOSABLE_UAT=yes python scripts/verify_stage_ii_faults.py [--seed]

`H5_PROJECT` (optional) names the Compose project of the stack: `h5-gateway-uat` (default) or
`h5-gateway-ci` (the CI job); any other value is refused.

`--seed` first runs the in-container smoke (`h5-recommendations-smoke`), which seeds the demo data.

It targets the stack without a model: the three H5 files only, with `EMBEDDING_PROVIDER=disabled`
and the chat provider `disabled`. Check 3 asserts the disabled embedding provider, so its checks fail
on a stack started with `docker-compose.h5-ollama.yml`. The seeding smoke of `--seed` is also run with
the three H5 files only, so it takes `H5_EXPECT_CHAT=disabled` from the preview overlay unless the
shell exports a value: on a stack whose chat runs a model (the Ollama overlay), export
`H5_EXPECT_CHAT=model` first, or the smoke's first chat check expects the disabled fallback. The
script was not run on an Ollama stack.
"""

import json
import os
import random
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROJECT = "h5-gateway-uat"  # the local default; CI runs the same stack as h5-gateway-ci (H5_PROJECT)
ALLOWED_PROJECTS = (PROJECT, "h5-gateway-ci")
COMPOSE_FILES = (
    "docker-compose.h3-contract.yml",
    "docker-compose.h4-live.yml",
    "docker-compose.h5-gateway-preview.yml",
)
GATEWAY = "http://127.0.0.1:8091"
FAULTABLE = ("h5-redis", "h3-events")
REQUIRED_SECRETS = (
    "H3_INTERNAL_TOKEN",
    "H4_SALES_TOKEN",
    "H5_SIGNALS_TOKEN",
    "H3_TEST_PASSWORD",
    "DEMO_SEED_PASSWORD",
)
MIN_PASSWORD_LENGTH = 12
PERSONA = "demo-jazz"
CATALOG_KEY = "rec:v1:catalog"
REDIS_COMMANDS = ("DEL", "EXISTS", "TTL")
GATEWAY_S_MAXAGE = 30  # design D7, D8: the shared copy lives 30 s, then it is only "stale"
SHOWN_HEADERS = (
    "X-Cache-Status",
    "X-Recommendations-Cache",
    "Cache-Control",
    "ETag",
    "Vary",
)


class FaultError(Exception):
    """A setup or environment problem. The message holds no secret."""


# --- Pure helpers ------------------------------------------------------------------------------


def parse_compose_ps(text: str) -> list[dict[str, Any]]:
    """`docker compose ps --format json` prints a JSON array or one JSON object per line."""
    stripped = text.strip()
    if not stripped:
        return []
    try:
        if stripped.startswith("["):
            rows = json.loads(stripped)
        else:
            rows = [json.loads(line) for line in stripped.splitlines() if line.strip()]
    except json.JSONDecodeError as error:
        raise FaultError("unreadable output of `docker compose ps`") from error
    if not all(isinstance(row, dict) for row in rows):
        raise FaultError("unexpected shape in the output of `docker compose ps`")
    return rows


def container_name(
    rows: Sequence[Mapping[str, Any]], service: str, project: str | None = None
) -> str:
    """The exact container name of a service; refuses anything outside the H5 project."""
    project = project or PROJECT
    for row in rows:
        if row.get("Service") == service:
            name = str(row.get("Name", ""))
            if not name.startswith(project + "-"):
                raise FaultError(f"{service}: container {name!r} is outside project {project}")
            return name
    raise FaultError(f"{service}: no container in project {project} (is the stack up?)")


def require_faultable(service: str) -> None:
    if service not in FAULTABLE:
        raise FaultError(f"{service}: only {', '.join(FAULTABLE)} may be stopped by this script")


def health_status(inspect_output: str) -> str:
    """`healthy`, `starting`, `unhealthy`, or `none` for a container without a healthcheck."""
    value = inspect_output.strip()
    return "none" if value in ("", "<no value>") else value


def seconds_until_expired(
    primed_at: float, now: float, s_maxage: float = GATEWAY_S_MAXAGE, margin: float = 2.0
) -> float:
    """How long to wait so that a stored copy is just past its shared-cache lifetime."""
    return max(0.0, primed_at + s_maxage + margin - now)


def redis_args(command: str, key: str) -> list[str]:
    """The only Redis commands this script may run: one command on the catalog key."""
    if command not in REDIS_COMMANDS or key != CATALOG_KEY:
        raise FaultError(f"refused: redis {command} {key!r} (only {REDIS_COMMANDS} on {CATALOG_KEY})")
    return ["redis-cli", command, key]


@dataclass
class Ledger:
    """The PASS/FAIL ledger. A detail may name a status or a header, never a secret."""

    out: Callable[[str], Any] = print
    passed: int = 0
    failed: list[str] = field(default_factory=list)

    def check(self, label: str, condition: bool, detail: str = "") -> bool:
        if condition:
            self.passed += 1
            self.out(f"PASS: {label}")
        else:
            self.failed.append(label)
            self.out(f"FAIL: {label}" + (f" ({detail})" if detail else ""))
        return condition

    @property
    def total(self) -> int:
        return self.passed + len(self.failed)

    def exit_status(self) -> int:
        return 0 if self.total > 0 and not self.failed else 1

    def summary(self) -> str:
        if self.exit_status() == 0:
            return f"PASS: all {self.total} Stage II fault-injection checks"
        return f"FAIL: {len(self.failed)} of {self.total} Stage II fault-injection check(s) failed"


def header(headers: Mapping[str, str], name: str) -> str | None:
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value
    return None


def show_headers(headers: Mapping[str, str], names: Sequence[str] = SHOWN_HEADERS) -> str:
    return " ".join(f"{name}={header(headers, name) or '<absent>'}" for name in names)


def summarize_body(body: Any) -> dict[str, Any]:
    """Only counts and signal states of a recommendation body: never an item, never a name."""
    if not isinstance(body, dict):
        return {"items": 0, "degraded": None, "signals": {}}
    items = body.get("items")
    signals = body.get("signals")
    return {
        "items": len(items) if isinstance(items, list) else 0,
        "degraded": body.get("degraded"),
        "signals": dict(signals) if isinstance(signals, dict) else {},
    }


def unavailable_signals(summary: Mapping[str, Any]) -> list[str]:
    return [name for name, state in summary["signals"].items() if state != "ok"]


@dataclass(frozen=True)
class Config:
    password: str
    gateway: str = GATEWAY
    project: str = PROJECT


def validate_environment(env: Mapping[str, str]) -> Config:
    if env.get("H5_DISPOSABLE_UAT") != "yes":
        raise FaultError("REFUSED: fault injection needs H5_DISPOSABLE_UAT=yes (disposable stack only)")
    for name in REQUIRED_SECRETS:
        if not env.get(name):
            raise FaultError(f"REFUSED: {name} must be set in the process environment")
    password = env["DEMO_SEED_PASSWORD"]
    if len(password) < MIN_PASSWORD_LENGTH:
        raise FaultError(f"REFUSED: DEMO_SEED_PASSWORD must have at least {MIN_PASSWORD_LENGTH} characters")
    project = env.get("H5_PROJECT") or PROJECT
    if project not in ALLOWED_PROJECTS:
        raise FaultError(f"REFUSED: H5_PROJECT must be one of {', '.join(ALLOWED_PROJECTS)}")
    return Config(password=password, project=project)


class StopGuard:
    """Remembers what was stopped and restores it, last stopped first, whatever happens."""

    def __init__(
        self,
        *,
        start: Callable[[str], Any],
        wait_healthy: Callable[[str], Any],
        out: Callable[[str], Any] = print,
    ) -> None:
        self._start = start
        self._wait = wait_healthy
        self._out = out
        self.pending: list[str] = []

    def stopped(self, name: str) -> None:
        if name not in self.pending:
            self.pending.append(name)

    def restarted(self, name: str) -> None:
        if name in self.pending:
            self.pending.remove(name)

    def restore(self) -> list[str]:
        """Restart everything still stopped; keeps going after any failure and returns them.

        SIGINT and SIGTERM are ignored while it runs, so a second Ctrl-C or SIGTERM cannot abort
        the loop and leave a container stopped; the previous handlers are put back afterwards.
        """
        failures: list[str] = []
        previous = {sig: signal.signal(sig, signal.SIG_IGN) for sig in (signal.SIGINT, signal.SIGTERM)}
        try:
            for name in list(reversed(self.pending)):
                try:
                    self._out(f"restoring {name}")
                    self._start(name)
                    self._wait(name)
                    self.restarted(name)
                except Exception as error:  # noqa: BLE001 - one container must not stop the others
                    detail = str(error) or type(error).__name__
                    failures.append(f"{name}: {detail}")
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
        return failures


# --- Docker and HTTP (side effects) ------------------------------------------------------------


REPO_ROOT = Path(__file__).resolve().parent.parent


def run(args: Sequence[str], *, timeout: float = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed argument vectors, no shell
        list(args), cwd=REPO_ROOT, capture_output=True, text=True, timeout=timeout, check=False
    )


def compose(*args: str, timeout: float = 300) -> subprocess.CompletedProcess[str]:
    files = [part for f in COMPOSE_FILES for part in ("-f", f)]
    return run(["docker", "compose", "-p", PROJECT, *files, *args], timeout=timeout)


def stderr_tail(result: subprocess.CompletedProcess[str]) -> str:
    return result.stderr.strip()[-300:] or f"exit {result.returncode}"


def stack_rows() -> list[dict[str, Any]]:
    result = compose("ps", "--all", "--format", "json", timeout=60)
    if result.returncode != 0:
        raise FaultError(f"docker compose ps failed: {stderr_tail(result)}")
    return parse_compose_ps(result.stdout)


def container_health(name: str) -> str:
    result = run(
        ["docker", "inspect", "-f", "{{if .State.Health}}{{.State.Health.Status}}{{end}}", name],
        timeout=30,
    )
    if result.returncode != 0:
        raise FaultError(f"{name}: docker inspect failed")
    return health_status(result.stdout)


def wait_healthy(name: str, timeout: float = 120.0) -> None:
    deadline = time.monotonic() + timeout
    status = "unknown"
    while time.monotonic() < deadline:
        status = container_health(name)
        if status == "healthy":
            print(f"  {name} is healthy")
            return
        time.sleep(1.0)
    raise FaultError(f"{name}: not healthy after {timeout:.0f} s (last status {status})")


def docker_start(name: str) -> None:
    result = run(["docker", "start", name], timeout=60)
    if result.returncode != 0:
        raise FaultError(f"docker start {name} failed: {stderr_tail(result)}")


def docker_stop(name: str) -> None:
    result = run(["docker", "stop", "-t", "5", name], timeout=60)
    if result.returncode != 0:
        raise FaultError(f"docker stop {name} failed: {stderr_tail(result)}")


def redis(redis_container: str, command: str, key: str = CATALOG_KEY) -> str:
    result = run(["docker", "exec", redis_container, *redis_args(command, key)], timeout=30)
    if result.returncode != 0:
        raise FaultError(f"redis {command} failed: {stderr_tail(result)}")
    return result.stdout.strip()


@dataclass(frozen=True)
class Reply:
    status: int
    headers: dict[str, str]
    body: Any


def http(method: str, path: str, *, token: str = "", payload: Any = None) -> Reply:
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(GATEWAY + path, method=method, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - fixed loopback URL
            status, got, raw = response.status, response.headers, response.read()
    except urllib.error.HTTPError as error:
        status, got, raw = error.code, error.headers, error.read()
    try:
        body: Any = json.loads(raw) if raw else None
    except ValueError:
        body = None
    return Reply(status, {k: v for k, v in got.items()}, body)


# --- Scenarios ---------------------------------------------------------------------------------


class Faults:
    def __init__(self, config: Config, ledger: Ledger, guard: StopGuard) -> None:
        self.config = config
        self.ledger = ledger
        self.guard = guard
        self.token = ""
        self.redis_name = ""
        self.events_name = ""
        self.catalog_path = f"/api/v1/events?limit={random.randint(21, 100)}"  # noqa: S311
        self.catalog_primed_at = 0.0

    # Plumbing

    def recommendations(self, label: str) -> Reply:
        reply = http("GET", "/api/v1/me/recommendations", token=self.token)
        summary = summarize_body(reply.body) if reply.status == 200 else None
        extra = f" body={json.dumps(summary, sort_keys=True)}" if summary else ""
        print(f"  [{label}] GET /api/v1/me/recommendations -> {reply.status} "
              f"{show_headers(reply.headers)}{extra}")
        return reply

    def catalog(self, label: str) -> Reply:
        reply = http("GET", self.catalog_path)
        print(f"  [{label}] GET {self.catalog_path} -> {reply.status} {show_headers(reply.headers)}")
        return reply

    def stop(self, service: str, name: str) -> None:
        require_faultable(service)
        print(f"  docker stop {name}")
        self.guard.stopped(name)
        docker_stop(name)

    def restart(self, name: str) -> None:
        print(f"  docker start {name}")
        docker_start(name)
        wait_healthy(name)
        self.guard.restarted(name)

    # Set-up

    def prepare(self, seed: bool) -> None:
        rows = stack_rows()
        self.redis_name = container_name(rows, "h5-redis")
        self.events_name = container_name(rows, "h3-events")
        print(f"containers: redis={self.redis_name} events={self.events_name}")
        for name in (self.redis_name, self.events_name):
            if container_health(name) != "healthy":
                raise FaultError(f"{name} is not healthy: bring the stack up first")
        if seed:
            print("seeding through the in-container smoke (h5-recommendations-smoke)")
            result = compose("run", "--rm", "h5-recommendations-smoke", timeout=900)
            tail = result.stdout.strip().splitlines()[-2:]
            print("  smoke tail: " + " | ".join(tail))
            if result.returncode != 0:
                raise FaultError(f"the seeding smoke failed (exit {result.returncode})")
        health = http("GET", "/health")
        if health.status != 200:
            raise FaultError(f"Gateway /health answered {health.status}")
        login = http(
            "POST", "/api/v1/auth/login",
            payload={"username": PERSONA, "password": self.config.password},
        )
        if login.status != 200 or not isinstance(login.body, dict) or "access_token" not in login.body:
            raise FaultError(
                f"login of {PERSONA} answered {login.status}: seed the demo data first (--seed)"
            )
        self.token = str(login.body["access_token"])

    # 3. Provider disabled (the default stack; no fault to inject)

    def provider_disabled(self) -> None:
        print("\n== 3. Provider disabled (EMBEDDING_PROVIDER=disabled, no Ollama) ==")
        env = run(
            ["docker", "exec", container_name(stack_rows(), "h5-recommendations"),
             "printenv", "EMBEDDING_PROVIDER"],
            timeout=30,
        )
        self.ledger.check(
            "the Recommendations container runs with EMBEDDING_PROVIDER=disabled",
            env.stdout.strip() == "disabled",
            f"value {env.stdout.strip()!r}",
        )
        reply = self.recommendations("provider disabled")
        summary = summarize_body(reply.body)
        self.ledger.check("recommendations answer 200 with the provider disabled", reply.status == 200,
                          f"status {reply.status}")
        self.ledger.check("the response is degraded", summary["degraded"] is True,
                          f"degraded={summary['degraded']}")
        self.ledger.check(
            "signals.semantic is reported as disabled",
            summary["signals"].get("semantic") == "disabled",
            f"semantic={summary['signals'].get('semantic')}",
        )
        self.ledger.check("the list is still served (items present)", summary["items"] > 0,
                          f"items={summary['items']}")
        self.ledger.check(
            "a degraded list is never cached: X-Recommendations-Cache is MISS",
            header(reply.headers, "X-Recommendations-Cache") == "MISS",
            f"header={header(reply.headers, 'X-Recommendations-Cache')}",
        )

    def prime_gateway_catalog(self) -> None:
        print("\n== Prime the Gateway public catalog copy ==")
        reply = self.catalog("prime")
        self.catalog_primed_at = time.monotonic()
        self.ledger.check(
            "the anonymous catalog is stored by the Gateway (MISS or HIT)",
            reply.status == 200 and header(reply.headers, "X-Cache-Status") in ("MISS", "HIT"),
            f"status {reply.status} {header(reply.headers, 'X-Cache-Status')}",
        )
        self.ledger.check(
            "the catalog carries the shared-cache lifetime (s-maxage=30)",
            "s-maxage=30" in (header(reply.headers, "Cache-Control") or ""),
            str(header(reply.headers, "Cache-Control")),
        )

    # 1. Redis stopped

    def redis_down(self) -> None:
        print("\n== 1. Redis stopped: recommendations bypass the cache ==")
        self.stop("h5-redis", self.redis_name)
        for attempt in ("redis down #1", "redis down #2"):
            reply = self.recommendations(attempt)
            self.ledger.check(f"{attempt}: still 200", reply.status == 200, f"status {reply.status}")
            self.ledger.check(
                f"{attempt}: X-Recommendations-Cache is BYPASS",
                header(reply.headers, "X-Recommendations-Cache") == "BYPASS",
                f"header={header(reply.headers, 'X-Recommendations-Cache')}",
            )
            self.ledger.check(f"{attempt}: items are served",
                              summarize_body(reply.body)["items"] > 0)
        self.restart(self.redis_name)
        deadline = time.monotonic() + 15
        reply = self.recommendations("redis back")
        while header(reply.headers, "X-Recommendations-Cache") == "BYPASS" and time.monotonic() < deadline:
            time.sleep(1.0)
            reply = self.recommendations("redis back (retry)")
        self.ledger.check(
            "after the restart the cache is used again (MISS or HIT, not BYPASS)",
            reply.status == 200
            and header(reply.headers, "X-Recommendations-Cache") in ("MISS", "HIT"),
            f"status {reply.status} header={header(reply.headers, 'X-Recommendations-Cache')}",
        )

    # 2. Events stopped

    def events_down(self) -> None:
        print("\n== 2. Events stopped: Gateway STALE, catalog copy or 503 ==")
        wait = seconds_until_expired(self.catalog_primed_at, time.monotonic())
        if wait > 0:
            print(f"  waiting {wait:.1f} s so the stored catalog is past s-maxage=30 (expired, still held)")
            time.sleep(wait)
        # Make the Redis catalog copy exist now (the Redis restart emptied it).
        warm = self.recommendations("warm the catalog copy")
        self.ledger.check("recommendations answer 200 before Events stops", warm.status == 200,
                          f"status {warm.status}")
        self.stop("h3-events", self.events_name)

        stale = self.catalog("events down")
        self.ledger.check(
            "Events down: the public catalog is served 200 with X-Cache-Status STALE",
            stale.status == 200 and header(stale.headers, "X-Cache-Status") == "STALE",
            f"status {stale.status} {header(stale.headers, 'X-Cache-Status')}",
        )

        # State A: with the catalog copy (rec:v1:catalog, 60 s).
        exists = redis(self.redis_name, "EXISTS")
        ttl = redis(self.redis_name, "TTL")
        print(f"  state A (with copy): EXISTS {CATALOG_KEY} = {exists}, TTL = {ttl} s")
        self.ledger.check("state A: the Redis catalog copy exists", exists == "1", f"EXISTS={exists}")
        with_copy = self.recommendations("events down, with copy")
        summary = summarize_body(with_copy.body)
        self.ledger.check("state A: recommendations are still served (200) from the catalog copy",
                          with_copy.status == 200, f"status {with_copy.status}")
        self.ledger.check("state A: the list is not empty", summary["items"] > 0,
                          f"items={summary['items']}")
        print(f"  state A: degraded={summary['degraded']} unavailable signals="
              f"{unavailable_signals(summary) if with_copy.status == 200 else '-'}")

        # State B: no copy at all.
        deleted = redis(self.redis_name, "DEL")
        exists = redis(self.redis_name, "EXISTS")
        print(f"  state B (no copy): DEL {CATALOG_KEY} -> {deleted}, EXISTS = {exists}")
        self.ledger.check("state B: the Redis catalog copy was removed", exists == "0", f"EXISTS={exists}")
        no_copy = self.recommendations("events down, no copy")
        self.ledger.check("state B: no copy and no Events: 503, no invented events",
                          no_copy.status == 503, f"status {no_copy.status}")
        self.ledger.check(
            "state B: the 503 is not stored (no-store)",
            "no-store" in (header(no_copy.headers, "Cache-Control") or ""),
            str(header(no_copy.headers, "Cache-Control")),
        )

        self.restart(self.events_name)
        back = self.recommendations("events back")
        self.ledger.check("after the restart recommendations answer 200 again", back.status == 200,
                          f"status {back.status}")
        fresh = self.catalog("events back")
        self.ledger.check(
            "after the restart the Gateway no longer answers STALE",
            fresh.status == 200 and header(fresh.headers, "X-Cache-Status") != "STALE",
            f"status {fresh.status} {header(fresh.headers, 'X-Cache-Status')}",
        )


def main(argv: Sequence[str]) -> int:
    ledger = Ledger()
    try:
        config = validate_environment(os.environ)
    except FaultError as error:
        print(str(error))
        return 2
    seed = "--seed" in argv
    global PROJECT
    PROJECT = config.project
    guard = StopGuard(start=docker_start, wait_healthy=wait_healthy)
    scenario = Faults(config, ledger, guard)

    def _terminate(_signum: int, _frame: Any) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _terminate)
    try:
        scenario.prepare(seed)
        scenario.provider_disabled()
        scenario.prime_gateway_catalog()
        scenario.redis_down()
        scenario.events_down()
    except KeyboardInterrupt:
        ledger.check("the run was not interrupted", False, "interrupted")
    except FaultError as error:
        ledger.check("the run completed without a setup or docker error", False, str(error))
    except Exception as error:  # noqa: BLE001 - the summary must always print
        ledger.check("the run completed without an unexpected error", False, type(error).__name__)
    finally:
        print("\n== Restoring whatever was stopped ==")
        failures = guard.restore()
        ledger.check("everything stopped was restarted and is healthy", not failures, "; ".join(failures))
    print()
    print(ledger.summary())
    return ledger.exit_status()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
