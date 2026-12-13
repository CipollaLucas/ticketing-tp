"""QA helpers (stdlib only). Never prints tokens or passwords."""
import json
import os
import subprocess
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta

GW = "http://127.0.0.1:8091"
SNAP = "/tmp/claude-1000/s/257222097916/scratchpad/qa-7f3/snap"
PROJECT = "h5-gateway-uat"
BASE_FILES = ["docker-compose.h3-contract.yml", "docker-compose.h4-live.yml",
              "docker-compose.h5-gateway-preview.yml"]
EXTRA_FILES = [f for f in os.environ.get("QA_EXTRA_COMPOSE", "").split(":") if f]

RESULTS = []


def log(msg):
    print(msg, flush=True)


def check(cid, scenario, ok, observed, expected=""):
    RESULTS.append({"id": cid, "scenario": scenario, "ok": bool(ok), "observed": observed,
                    "expected": expected})
    log(f"{'PASS' if ok else 'FAIL'} [{cid}] {scenario} :: observed={observed}"
        + (f" expected={expected}" if expected and not ok else ""))
    return ok


def info(msg):
    log(f"INFO {msg}")


class Resp:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = {k.lower(): v for k, v in headers}
        self.body = body

    def json(self):
        return json.loads(self.body.decode() or "null")

    def h(self, name):
        return self.headers.get(name.lower())


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def http(method, path, token=None, body=None, headers=None, raw_body=None):
    url = path if path.startswith("http") else GW + path
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        hdrs["Content-Type"] = "application/json"
    if raw_body is not None:
        data = raw_body
        hdrs.setdefault("Content-Type", "application/json")
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with _opener.open(req, timeout=30) as r:
            return Resp(r.status, r.getheaders(), r.read())
    except urllib.error.HTTPError as e:
        return Resp(e.code, e.headers.items(), e.read())


def login(username, password):
    r = http("POST", "/api/v1/auth/login", body={"username": username, "password": password})
    if r.status != 200:
        raise SystemExit(f"login {username} failed: HTTP {r.status}")
    return r.json()["access_token"]


def register(username, password, display="QA (demo)"):
    r = http("POST", "/api/v1/auth/register",
             body={"username": username, "password": password, "display_name": display})
    if r.status not in (201, 409):
        raise SystemExit(f"register {username}: HTTP {r.status}")
    return login(username, password)


def me(token):
    return http("GET", "/api/v1/auth/me", token=token).json()


def promote_owner(admin_token, user_token):
    uid = me(user_token)["id"]
    r = http("PATCH", f"/api/v1/admin/users/{uid}/role", token=admin_token,
             body={"role": "event_owner"})
    if r.status != 200:
        raise SystemExit(f"promote: HTTP {r.status}")


def iso(dt):
    return dt.astimezone(UTC).isoformat()


def create_published_event(owner_token, name, venue, description, start, end=None,
                           capacity=50, publish=True):
    end = end or (start + timedelta(hours=2))
    r = http("POST", "/api/v1/events", token=owner_token,
             body={"name": name, "description": description, "venue": venue,
                   "start_at": iso(start), "end_at": iso(end)})
    if r.status != 201:
        raise SystemExit(f"create event {name}: HTTP {r.status} {r.body[:200]!r}")
    eid = r.json()["id"]
    z = http("POST", f"/api/v1/events/{eid}/zones", token=owner_token,
             body={"name": "General", "mode": "general", "price_minor": 1000, "currency": "ARS",
                   "capacity": capacity, "seats": []})
    if z.status not in (201, 409):
        raise SystemExit(f"zone {name}: HTTP {z.status} {z.body[:200]!r}")
    if publish:
        p = http("POST", f"/api/v1/events/{eid}/publish", token=owner_token, body={})
        if p.status != 200:
            raise SystemExit(f"publish {name}: HTTP {p.status} {p.body[:200]!r}")
    return eid


def buy(token, event_id, qty=1, key=None):
    inv = http("GET", f"/api/v1/events/{event_id}/inventory").json()
    zone = inv["zones"][0]["id"]
    return http("POST", "/api/v1/orders", token=token,
                headers={"Idempotency-Key": key or f"qa-{event_id}-{time.time_ns()}"},
                body={"event_id": event_id,
                      "items": [{"zone_id": zone, "quantity": qty, "seat_ids": []}]})


def recs(token, limit=None, headers=None):
    q = "" if limit is None else f"?limit={limit}"
    return http("GET", f"/api/v1/me/recommendations{q}", token=token, headers=headers)


def rec_ids(resp):
    return [i["event"]["id"] for i in resp.json()["items"]]


def dc(*args, check_rc=False, capture=True):
    cmd = ["docker", "compose", "-p", PROJECT]
    for f in BASE_FILES + EXTRA_FILES:
        cmd += ["-f", f]
    cmd += list(args)
    p = subprocess.run(cmd, cwd=SNAP, capture_output=capture, text=True)
    if check_rc and p.returncode != 0:
        raise SystemExit(f"dc {' '.join(args)} failed rc={p.returncode}: {p.stderr[-500:]}")
    return p


def container(service):
    return f"{PROJECT}-{service}-1"


def service_logs(service, since=None):
    cmd = ["docker", "logs", container(service)]
    if since:
        cmd[2:2] = ["--since", since]
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.stdout + p.stderr


def now_docker_ts():
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def redis(*args):
    p = subprocess.run(["docker", "exec", container("h5-redis"), "redis-cli", *args],
                       capture_output=True, text=True)
    return p.stdout.strip()


def in_recs_container(code):
    """Run python code inside h5-recommendations (it holds the signals token in its env)."""
    p = subprocess.run(["docker", "exec", container("h5-recommendations"), "python", "-c", code],
                       capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def summary():
    total = len(RESULTS)
    failed = [r for r in RESULTS if not r["ok"]]
    log(f"SUMMARY: {total - len(failed)}/{total} PASS, {len(failed)} FAIL")
    for r in failed:
        log(f"  FAILED [{r['id']}] {r['scenario']}")
    return failed
