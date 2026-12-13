"""QA part 2: time-based exclusion and dependency faults. Restores whatever it pauses/stops."""
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qa_lib import (RESULTS, check, container, create_published_event, dc, http, in_recs_container,  # noqa: E402
                    info, log, login, promote_owner, rec_ids, recs, redis, register, summary)

PW = os.environ["DEMO_SEED_PASSWORD"]
ADMIN_PW = os.environ["H3_TEST_PASSWORD"]
RUN = os.environ.get("QA_RUN", str(int(time.time())))
OUT = os.environ.get("QA_OUT", ".")
PARTS = os.environ.get("QA_PARTS", "time,identity,ticketing,flagoff").split(",")

admin = login("h5admin", ADMIN_PW)
owner_name = f"qa-org2-{RUN}"
owner = register(owner_name, PW, "QA organizer 2 (demo)")
promote_owner(admin, owner)
owner = login(owner_name, PW)


def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True)


def wait_healthy(service, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        st = docker("inspect", "-f", "{{.State.Health.Status}}", container(service)).stdout.strip()
        if st == "healthy":
            return True
        time.sleep(1)
    return False


if "time" in PARTS:
    log("== time-based exclusion (unpublished within 60 s, started event)")
    cust = register(f"qa-time-{RUN}", PW)
    http("PUT", "/api/v1/me/preferences", token=cust, body={"text": "origami y kamishibai"})
    t0 = datetime.now(UTC)
    u = create_published_event(owner, f"QA muestra de origami {RUN}", "Sala QA Oeste", "Muestra de origami japonés.",
                               t0 + timedelta(days=10))
    v_start = t0 + timedelta(seconds=150)
    v = create_published_event(owner, f"QA función de kamishibai {RUN}", "Sala QA Oeste",
                               "Función de kamishibai para toda la familia.", v_start, end=v_start + timedelta(hours=2))
    info(f"created U (unpublish target) and V (starts at {v_start.isoformat()})")
    time.sleep(61)
    r = recs(cust, 20)
    ids = rec_ids(r)
    pre = u in ids and v in ids
    check("ER-T0", "Precondition: both the to-be-unpublished event and the soon-starting event are recommended",
          pre, f"u_pos={ids.index(u) if u in ids else None} v_pos={ids.index(v) if v in ids else None} cache={r.h('x-recommendations-cache')}")
    un = http("POST", f"/api/v1/events/{u}/unpublish", token=owner, body={})
    t_un = time.time()
    info(f"unpublish U: HTTP {un.status}")
    r = recs(cust, 20)
    info(f"immediately after unpublish: U still recommended={u in rec_ids(r)} (allowed for up to 60 s)")
    pub_now = http("GET", f"/api/v1/events/{u}")
    info(f"Gateway anonymous detail of unpublished U right after: {pub_now.status} X-Cache-Status={pub_now.h('x-cache-status')}")
    # wait for both conditions
    wait_until = max(t_un + 61, v_start.timestamp() + 3)
    time.sleep(max(0, wait_until - time.time()))
    r = recs(cust, 20)
    ids = rec_ids(r)
    check("ER-B3", "Event unpublished: not recommended 60 s or more after the unpublication",
          un.status == 200 and u not in ids, f"unpublish={un.status} u_in_list={u in ids} elapsed={time.time() - t_un:.0f}s")
    check("ER-B2", "Event already started: not recommended (even while the catalog copy may still hold it)",
          v not in ids and datetime.now(UTC) > v_start, f"v_in_list={v in ids} now-start={(datetime.now(UTC) - v_start).total_seconds():.0f}s")
    d = http("GET", f"/api/v1/events/{v}")
    info(f"public detail of the started event: {d.status} (detail stays public after start by design)")

if "identity" in PARTS:
    log("== Identity does not answer within its timeout")
    cust = register(f"qa-idt-{RUN}", PW)
    docker("pause", container("h3-identity"))
    try:
        t = time.time()
        r = recs(cust)
        el = time.time() - t
        p = http("GET", "/api/v1/me/preferences", token=cust)
        check("ER-5", "Identity unavailable (paused, timeout): 503, caller not treated as authenticated",
              r.status == 503 and r.h("cache-control") == "no-store" and b"items" not in r.body,
              f"{r.status} after {el:.1f}s cache-control={r.h('cache-control')} body={r.body[:80]!r}")
        check("CP-IDT", "Preferences with Identity unavailable: 503 (fails closed)", p.status == 503, f"{p.status}")
    finally:
        docker("unpause", container("h3-identity"))
    r = recs(cust)
    check("ER-5b", "After Identity returns, recommendations answer 200 again", r.status == 200, f"{r.status}")

if "ticketing" in PARTS:
    log("== Ticketing signals do not answer within their timeout, no popularity cached")
    cust = register(f"qa-tkt-{RUN}", PW)
    http("PUT", "/api/v1/me/preferences", token=cust, body={"text": "origami y kamishibai, teatro"})
    docker("pause", container("h4-ticketing"))
    try:
        redis("DEL", "rec:v1:popularity:90d")
        t = time.time()
        r = recs(cust, 20)
        el = time.time() - t
        b = r.json() if r.status == 200 else {}
        sig = b.get("signals", {})
        starts = [i["event"]["start_at"] for i in b.get("items", []) if not any(x["kind"] == "matches_preferences" for x in i["reasons"])]
        check("ER-D2", "Ticketing signals unavailable: 200 degraded, history and popularity unavailable, preferences used",
              r.status == 200 and b.get("degraded") is True and sig.get("history") == "unavailable"
              and sig.get("popularity") == "unavailable" and sig.get("preferences") == "ok",
              f"{r.status} after {el:.1f}s degraded={b.get('degraded')} signals={sig} strategy={b.get('strategy')} cache={r.h('x-recommendations-cache')}")
        first = b.get("items", [{}])[0].get("reasons", []) if b.get("items") else []
        check("ER-D2b", "...ranked from the stated preferences and start dates (preference match first, rest by date)",
              any(x["kind"] == "matches_preferences" for x in first) and starts == sorted(starts),
              f"first_reasons={[x['kind'] for x in first]} non-matching_by_date={starts == sorted(starts)} kinds={sorted({x['kind'] for i in b.get('items', []) for x in i['reasons']})}")
        r2 = recs(cust, 20)
        check("ER-D2c", "A degraded list is not served as HIT", r2.h("x-recommendations-cache") != "HIT", f"{r2.h('x-recommendations-cache')}")
    finally:
        docker("unpause", container("h4-ticketing"))
    r = recs(cust)
    check("ER-D2d", "After Ticketing returns, history and popularity are ok again",
          r.status == 200 and r.json()["signals"]["history"] == "ok" and r.json()["signals"]["popularity"] == "ok",
          f"{r.status} {r.json().get('signals')}")

if "flagoff" in PARTS:
    log("== rollback: RECOMMENDATION_SIGNALS_ENABLED=false on Ticketing")
    override = os.path.join(OUT, "qa-signals-off.override.yml")
    with open(override, "w") as f:
        f.write("services:\n  h4-ticketing:\n    environment:\n      RECOMMENDATION_SIGNALS_ENABLED: \"false\"\n")
    import qa_lib
    base = list(qa_lib.EXTRA_FILES)
    cust = register(f"qa-flag-{RUN}", PW)
    http("PUT", "/api/v1/me/preferences", token=cust, body={"text": "teatro y jazz"})
    try:
        qa_lib.EXTRA_FILES[:] = base + [override]
        p = dc("up", "-d", "--wait", "--no-deps", "h4-ticketing")
        info(f"h4-ticketing recreated with the flag off: rc={p.returncode}")
        dc("restart", "h5-gateway")
        time.sleep(2)
        rc, out, err = in_recs_container(r"""
import os, urllib.request, urllib.error
base = os.environ['TICKETING_SERVICE_URL']; tok = os.environ['RECOMMENDATIONS_INTERNAL_TOKEN']
for p in ('/api/v1/internal/recommendation-signals/popularity', '/api/v1/internal/recommendation-signals/customers/00000000-0000-0000-0000-000000000001/purchases'):
    for t in (tok, None):
        req = urllib.request.Request(base + p, headers={} if t is None else {'X-Internal-Service-Token': t})
        try:
            with urllib.request.urlopen(req, timeout=5) as r: print(r.status, r.headers.get('Cache-Control'))
        except urllib.error.HTTPError as e: print(e.code, e.headers.get('Cache-Control'))
""")
        codes = out.split()
        check("TS-3", "Signals disabled: Ticketing answers 404 (with and without the credential)",
              rc == 0 and codes[0::2] == ["404"] * 4, out.strip().replace("\n", " | "))
        redis("DEL", "rec:v1:popularity:90d")
        r = recs(cust, 10)
        b = r.json() if r.status == 200 else {}
        check("RB-1", "Rollback plan: with signals off Recommendations still answers 200, degraded, history and popularity unavailable",
              r.status == 200 and b.get("degraded") is True and b["signals"]["history"] == "unavailable"
              and b["signals"]["popularity"] == "unavailable",
              f"{r.status} signals={b.get('signals')} strategy={b.get('strategy')} items={len(b.get('items', []))}")
    finally:
        qa_lib.EXTRA_FILES[:] = base
        p = dc("up", "-d", "--wait", "--no-deps", "h4-ticketing")
        dc("restart", "h5-gateway")
        info(f"h4-ticketing restored with the flag on: rc={p.returncode}")
        time.sleep(2)
    r = recs(cust)
    check("RB-2", "After restoring the flag, history and popularity are ok again",
          r.status == 200 and r.json()["signals"]["history"] == "ok" and r.json()["signals"]["popularity"] == "ok",
          f"{r.status} {r.json().get('signals') if r.status == 200 else r.body[:80]}")

failed = summary()
json.dump(RESULTS, open(os.path.join(OUT, f"qa_probe2-{RUN}.json"), "w"), indent=1, ensure_ascii=False)
sys.exit(1 if failed else 0)
