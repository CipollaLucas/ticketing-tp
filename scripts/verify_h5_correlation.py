"""CI-only check of H5 correlation across the processes of the disposable stack.

Stage I (unchanged): two requests of the Gateway smoke are traced, one publish command and one new
purchase, in the logs of the Gateway, Identity, Events and Ticketing. The purchase trace proves
that Ticketing forwards the correlation ID on its Events hop.

Stage II (task 7.6): with a third argument, the ID printed by the Recommendations smoke as
`H5_RECOMMENDATIONS_TRACE_ID=<32 hex>` must also be in the logs of the Gateway, Recommendations
(`h5-recommendations`), Identity, Events and Ticketing. A missing service is a failure that names it.

When the Events line is expected: the smoke traces the first request that makes Recommendations
compute. Recommendations keeps a copy of the Events catalog in Redis (`rec:v1:catalog`, TTL 60 s)
and calls Events only when the copy is absent. So the Events line exists only if the traced request
ran on a fresh stack or after the copy expired (run the smoke with `H5_TRACE_COLD_WAIT_SECONDS=61`).
The check never relaxes this: a missing Events line is a failure, with that explanation in its text.

Chat (`stage-ii-event-chat` task 2.8): the same smoke log also carries `H5_CHAT_TRACE_ID=<32 hex>`,
the ID of its first chat message, which must be in the logs of the Gateway, Recommendations, Identity
and Ticketing with a duration (Events only sees it when the catalog copy was cold, so it is not
required), and `H5_CHAT_MARKER=<marker>`, a random word that every chat message of the run carried.
No collected log may hold the marker, nor the fixed answer of the `disabled` provider: the spec says
none of them contains the message or the answer.

Usage: verify_h5_correlation.py <h5-project> <stage-i-smoke-log> [<recommendations-smoke-log>]
(the two logs may be the same file).
"""
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

STAGE_I_SERVICES = ("h5-gateway", "h3-identity", "h3-events", "h4-ticketing")
RECOMMENDATIONS_SERVICES = (
    "h5-gateway",
    "h5-recommendations",
    "h3-identity",
    "h3-events",
    "h4-ticketing",
)

CHAT_SERVICES = ("h5-gateway", "h5-recommendations", "h3-identity", "h4-ticketing")
# The answer every chat turn gets with the `disabled` provider (domain/chat.py FALLBACK_ANSWER).
CHAT_ANSWER = "No pude preparar una respuesta automática en este momento."
CHAT_MARKER = re.compile(r"H5_CHAT_MARKER=(chatmark[0-9a-f]{24})(?![0-9a-f])")

EVENTS_SERVICE = "h3-events"
EVENTS_HINT = (
    " (Recommendations calls Events only when its catalog copy rec:v1:catalog, TTL 60 s, is absent:"
    " run the smoke on a fresh stack or with H5_TRACE_COLD_WAIT_SECONDS=61)"
)


class CorrelationError(Exception):
    """A correlation requirement is not met."""


def extract_trace_id(text: str, label: str) -> str:
    """The single `H5_<LABEL>_TRACE_ID=<32 hex>` value of a smoke log."""
    found = re.findall(rf"H5_{label}_TRACE_ID=([a-f0-9]{{32}})(?![a-f0-9])", text)
    if len(found) != 1:
        raise CorrelationError(f"Exactly one H5 {label.lower()} correlation ID is required")
    return found[0]


def extract_chat_marker(text: str) -> str:
    """The single `H5_CHAT_MARKER=chatmark<24 hex>` value of the Recommendations smoke log."""
    found = CHAT_MARKER.findall(text)
    if len(found) != 1:
        raise CorrelationError("Exactly one H5 chat marker is required")
    return found[0]


def check_text_absent(
    name: str, needle: str, logs: Mapping[str, Sequence[str]], services: Sequence[str]
) -> list[str]:
    """Require that no line of any service log holds `needle`; return PASS lines. The failure
    names the service, never the line (it could hold more than the needle)."""
    if not needle:
        raise ValueError("an empty text is in every line")
    for service in services:
        if any(needle in line for line in logs.get(service, ())):
            raise CorrelationError(f"The {name} text appears in the {service} log")
    return [f"PASS: no {service} log line holds the {name}" for service in services]


def check_trace(
    name: str,
    trace: str,
    logs: Mapping[str, Sequence[str]],
    services: Sequence[str],
) -> list[str]:
    """Require `request_id=<trace>` and a duration in the log of every service; return PASS lines."""
    passed = []
    for service in services:
        records = [line for line in logs.get(service, ()) if "request_id=" + trace in line]
        if not records:
            hint = EVENTS_HINT if service == EVENTS_SERVICE and name == "recommendations" else ""
            raise CorrelationError(f"Missing end-to-end {name} correlation in {service}{hint}")
        expected = r"request_time=\d+\.\d+" if service == "h5-gateway" else r"duration_ms=\d+\.\d+"
        if not any(re.search(expected, record) for record in records):
            raise CorrelationError(f"No duration for {name} correlation in {service}")
        passed.append(f"PASS: {service} emits correlated {name} request and duration")
    return passed


def _collect_logs(project: str, services: Sequence[str]) -> dict[str, list[str]]:
    overlays = [
        "-f", "docker-compose.h3-contract.yml",
        "-f", "docker-compose.h4-live.yml",
        "-f", "docker-compose.h5-gateway-preview.yml",
    ]
    logs = {}
    for service in services:
        result = subprocess.run(
            ["docker", "compose", "-p", project, *overlays, "logs",
             "--no-color", "--no-log-prefix", service],
            check=True,
            capture_output=True,
            text=True,
        )
        logs[service] = result.stdout.splitlines()
    return logs


def main() -> None:
    if len(sys.argv) not in (3, 4):
        raise SystemExit("Expected: project-name smoke-log-path [recommendations-smoke-log-path]")
    project, smoke_path = sys.argv[1:3]
    recommendations_path = sys.argv[3] if len(sys.argv) == 4 else None
    if not re.fullmatch(r"h5-[a-z0-9-]+", project):
        raise SystemExit("Refusing non-disposable Compose project")
    try:
        smoke = Path(smoke_path).read_text(encoding="utf-8")
        traces = {
            label.lower(): extract_trace_id(smoke, label) for label in ("PUBLISH", "PURCHASE")
        }
        recommendations_trace = chat_trace = chat_marker = None
        if recommendations_path is not None:
            recommendations_log = Path(recommendations_path).read_text(encoding="utf-8")
            recommendations_trace = extract_trace_id(recommendations_log, "RECOMMENDATIONS")
            chat_trace = extract_trace_id(recommendations_log, "CHAT")
            chat_marker = extract_chat_marker(recommendations_log)
        services = RECOMMENDATIONS_SERVICES if recommendations_trace else STAGE_I_SERVICES
        logs = _collect_logs(project, services)
        for name, trace in traces.items():
            for line in check_trace(name, trace, logs, STAGE_I_SERVICES):
                print(line)
        print("PASS: H5 publication and purchase correlated across four process logs")
        if recommendations_trace:
            for line in check_trace(
                "recommendations", recommendations_trace, logs, RECOMMENDATIONS_SERVICES
            ):
                print(line)
            print("PASS: H5 recommendation request correlated across five process logs")
        if chat_trace and chat_marker:
            for line in check_trace("chat", chat_trace, logs, CHAT_SERVICES):
                print(line)
            for line in check_text_absent("chat message", chat_marker, logs, services):
                print(line)
            for line in check_text_absent("chat answer", CHAT_ANSWER, logs, services):
                print(line)
            print(
                "PASS: H5 chat request correlated across four process logs; no log holds the "
                "message or the answer"
            )
    except CorrelationError as error:
        raise SystemExit(str(error)) from None


if __name__ == "__main__":
    main()
