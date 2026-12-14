"""H5 browser API contract ownership against live, disposable OpenAPI schemas.

Exact public methods used by frontend/src/coreApi.ts and, for Stage II, by
frontend/src/recommendationsApi.ts and frontend/src/chatApi.ts. Refuses non-H5
Compose projects and never contacts Legacy or a production URL.
"""
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "frontend" / "src" / "coreApi.ts"
RECOMMENDATIONS_SOURCE = ROOT / "frontend" / "src" / "recommendationsApi.ts"
CHAT_SOURCE = ROOT / "frontend" / "src" / "chatApi.ts"
# Only these disposable Compose projects may be inspected: CI, and the local UAT stack of the guides.
ALLOWED_PROJECTS = ("h5-gateway-ci", "h5-gateway-uat")
PORTS = {"h3-identity": "8001", "h3-events": "8002", "h4-ticketing": "8003", "h5-recommendations": "8004"}
GATEWAY = ROOT / "gateway" / "three-service-preview.conf"
FILES = [
    "-f", "docker-compose.h3-contract.yml",
    "-f", "docker-compose.h4-live.yml",
    "-f", "docker-compose.h5-gateway-preview.yml",
]

# Frontend method name, HTTP verb, actual FastAPI path, owner and source reference.
CONTRACTS = [
    ("register", "POST", "/api/v1/auth/register", "h3-identity", "'/auth/register'"),
    ("login", "POST", "/api/v1/auth/login", "h3-identity", "'/auth/login'"),
    ("me", "GET", "/api/v1/auth/me", "h3-identity", "'/auth/me'"),
    ("logout", "POST", "/api/v1/auth/logout", "h3-identity", "'/auth/logout'"),
    ("changeRole", "PATCH", "/api/v1/admin/users/{user_id}/role", "h3-identity", "/admin/users/"),
    ("ownerEvents", "GET", "/api/v1/owner/events", "h3-events", "'/owner/events'"),
    ("createEvent", "POST", "/api/v1/events", "h3-events", "'/events'"),
    ("createZone", "POST", "/api/v1/events/{event_id}/zones", "h4-ticketing", "/zones"),
    ("publishEvent", "POST", "/api/v1/events/{event_id}/publish", "h3-events", "/publish"),
    ("getInventory", "GET", "/api/v1/events/{event_id}/inventory", "h4-ticketing", "/inventory"),
    ("purchase", "POST", "/api/v1/orders", "h4-ticketing", "'/orders'"),
    ("myTickets", "GET", "/api/v1/me/tickets", "h4-ticketing", "'/me/tickets'"),
]

# Stage II: the same shape, for the methods of frontend/src/recommendationsApi.ts (owner h5-recommendations).
RECOMMENDATIONS_CONTRACTS = [
    ("fetchRecommendations", "GET", "/api/v1/me/recommendations", "h5-recommendations", "/me/recommendations"),
    ("fetchPreferences", "GET", "/api/v1/me/preferences", "h5-recommendations", "'/me/preferences'"),
    ("savePreferences", "PUT", "/api/v1/me/preferences", "h5-recommendations", "'/me/preferences'"),
]

# Stage II: the event chat of frontend/src/chatApi.ts. Both functions use the one chat operation:
# the session's probe (an empty JSON body, answered 422) and the streamed message.
CHAT_CONTRACTS = [
    ("probeChat", "POST", "/api/v1/me/chat", "h5-recommendations", "'/me/chat'"),
    ("streamChat", "POST", "/api/v1/me/chat", "h5-recommendations", "'/me/chat'"),
]

# Gateway routing priority remains a separate check in h5_gateway_contract_check.
REQUIRED_GATEWAY_FRAGMENTS = [
    "location ^~ /api/v1/internal/",
    "location = /api/v1/orders { proxy_pass http://h4-ticketing:8003; }",
    "location = /api/v1/me/tickets { proxy_pass http://h4-ticketing:8003; }",
    "location = /api/v1/me/recommendations { proxy_pass http://h5-recommendations:8004; }",
    "location = /api/v1/me/preferences { proxy_pass http://h5-recommendations:8004; }",
    "location ~ ^/api/v1/events/[^/]+/inventory/?$",
    "location ~ ^/api/v1/events/[^/]+/zones/?$",
]
# Since the public Events reads are cached, their location is a block, not a one-line rule; so is
# the chat's, which streams.
REQUIRED_GATEWAY_PATTERNS = [
    r"location /api/v1/events/ \{\s*proxy_pass http://h3-events:8002;",
    r"location = /api/v1/me/chat \{\s*proxy_pass http://h5-recommendations:8004;",
]


def project_name(env: dict) -> str:
    """The disposable Compose project to inspect, or a refusal for anything else."""
    project = env.get("H5_PROJECT")
    if project not in ALLOWED_PROJECTS:
        raise SystemExit("REFUSED: only disposable H5 project")
    return project


def schema(project: str, service: str) -> dict:
    result = subprocess.run(
        ["docker", "compose", "-p", project, *FILES, "exec",
         "-T", service, "python", "-c",
         "import json,urllib.request; print(json.dumps(json.load("
         "urllib.request.urlopen('http://127.0.0.1:" + PORTS[service]
         + "/openapi.json',timeout=5))))"],
        cwd=ROOT, capture_output=True, text=True, timeout=20, check=True,
    )
    return json.loads(result.stdout)


def check_contracts(source: str, contracts: list, openapi: dict) -> int:
    """Check each frontend function: it exists, uses its path, and exactly one live schema owns it."""
    for method_name, method, path, owner, needle in contracts:
        function = re.search(r"export async function " + re.escape(method_name) + r"\(", source)
        if not function:
            raise AssertionError("Missing React API function: " + method_name)
        next_function = source.find("export async function ", function.end())
        body = source[function.start():next_function if next_function >= 0 else len(source)]
        if needle not in body:
            raise AssertionError(f"React path changed: {method_name}")
        actual = openapi[owner].get("paths", {}).get(path, {})
        if method.lower() not in actual:
            raise AssertionError(f"OpenAPI method missing in {owner}: {method} {path}")
        for other, schema_doc in openapi.items():
            if other != owner and method.lower() in schema_doc.get("paths", {}).get(path, {}):
                raise AssertionError(f"Ambiguous owner: {method} {path} in {owner} and {other}")
        print(f"PASS: {method} {path} owned by {owner}")
    return len(contracts)


def check_gateway(gateway: str) -> None:
    missing = [fragment for fragment in REQUIRED_GATEWAY_FRAGMENTS if fragment not in gateway]
    missing += [pattern for pattern in REQUIRED_GATEWAY_PATTERNS if not re.search(pattern, gateway)]
    if missing:
        raise AssertionError("Gateway ownership rule missing")
    if "proxy_pass http://backend:" in gateway or "proxy_pass http://legacy" in gateway:
        raise AssertionError("Legacy fallback must not exist")


def main() -> None:
    project = project_name(os.environ)
    source = SOURCE.read_text(encoding="utf-8")
    recommendations_source = RECOMMENDATIONS_SOURCE.read_text(encoding="utf-8")
    chat_source = CHAT_SOURCE.read_text(encoding="utf-8")
    gateway = GATEWAY.read_text(encoding="utf-8")
    openapi = {owner: schema(project, owner) for owner in PORTS}
    checked = check_contracts(source, CONTRACTS, openapi)
    checked += check_contracts(recommendations_source, RECOMMENDATIONS_CONTRACTS, openapi)
    checked += check_contracts(chat_source, CHAT_CONTRACTS, openapi)
    check_gateway(gateway)
    print(f"PASS: {checked} React operations match independently owned OpenAPI methods")
    print("LIMIT: this is method/path ownership, not full response/error-schema parity")


if __name__ == "__main__":
    main()
