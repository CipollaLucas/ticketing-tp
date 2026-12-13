"""QA part 4 (model on): provider timeout when an embedding is really needed; started event in a cached list."""
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qa_lib import (RESULTS, buy, check, container, create_published_event, http, info, log, login,  # noqa: E402
                    promote_owner, rec_ids, recs, register, summary)

PW = os.environ["DEMO_SEED_PASSWORD"]
ADMIN_PW = os.environ["H3_TEST_PASSWORD"]
RUN = os.environ.get("QA_RUN", str(int(time.time())))
OUT = os.environ.get("QA_OUT", ".")


def docker(*a):
    return subprocess.run(["docker", *a], capture_output=True, text=True)


def body(r):
    return r.json() if r.status == 200 else {}


admin = login("h5admin", ADMIN_PW)
owner = register(f"qa-org4-{RUN}", PW, "QA organizer 4 (demo)")
promote_owner(admin, owner)
owner = login(f"qa-org4-{RUN}", PW)
T0 = datetime.now(UTC)
v_start = T0 + timedelta(seconds=150)
soon = create_published_event(owner, f"QA taller de caligrafía shodo {RUN}", "Sala QA Este",
                              "Taller de caligrafía japonesa shodo con pincel y tinta.", v_start, end=v_start + timedelta(hours=2))
bought = create_published_event(owner, f"QA concierto de koto {RUN}", "Sala QA Este",
                                "Concierto de koto y shakuhachi.", T0 + timedelta(days=9))
time.sleep(62)

log("== started event while the list is cached (dedicated customer, never buys it)")
c = register(f"qa-start-{RUN}", PW)
http("PUT", "/api/v1/me/preferences", token=c, body={"text": "caligrafía japonesa shodo"})
r1 = recs(c)
r2 = recs(c)
t_cached = time.time()
check("ER-T2", "Precondition: the soon-starting event is in a cached (HIT) list",
      soon in rec_ids(r2) and r1.h("x-recommendations-cache") == "MISS" and r2.h("x-recommendations-cache") == "HIT",
      f"{r1.h('x-recommendations-cache')} -> {r2.h('x-recommendations-cache')} pos={rec_ids(r2).index(soon) if soon in rec_ids(r2) else None} semantic={body(r2).get('signals', {}).get('semantic')}")
wait = max(0.0, v_start.timestamp() + 3 - time.time())
time.sleep(wait)
age = time.time() - t_cached
r3 = recs(c)
check("ER-B2c", "Event already started: not recommended even though the previous list is still cached (list age < 120 s)",
      soon not in rec_ids(r3) and age < 120 and r3.h("x-recommendations-cache") == "MISS",
      f"cache={r3.h('x-recommendations-cache')} soon_in_list={soon in rec_ids(r3)} list_age={age:.0f}s")

log("== provider timeout when an embedding is needed")
d = register(f"qa-prov4-{RUN}", PW)
buy(d, bought)
docker("pause", container("h5-ollama"))
try:
    http("PUT", "/api/v1/me/preferences", token=d, body={"text": f"música tradicional japonesa en vivo {RUN}"})
    s = time.time()
    r = recs(d)
    el = time.time() - s
    b = body(r)
    check("ER-D1c", "Embedding provider times out (new preference text needs a query vector): 200, degraded, semantic unavailable, lexical/popularity items",
          r.status == 200 and b.get("degraded") is True and b["signals"]["semantic"] == "unavailable" and len(b["items"]) > 0,
          f"{r.status} after {el:.1f}s signals={b.get('signals')} items={len(b.get('items', []))}")
    r2 = recs(d)
    check("CA-14b", "Degraded list is not cached: the repeat is MISS, never HIT", r2.h("x-recommendations-cache") == "MISS",
          f"{r2.h('x-recommendations-cache')} degraded={body(r2).get('degraded')}")
    e = register(f"qa-prov4b-{RUN}", PW)
    buy(e, bought)
    s = time.time()
    r = recs(e)
    el = time.time() - s
    b = body(r)
    info(f"provider paused, customer with purchases only (all vectors stored): {r.status} after {el:.1f}s semantic={b.get('signals', {}).get('semantic')} (no provider call needed)")
finally:
    docker("unpause", container("h5-ollama"))
r = recs(d)
check("ER-D1d", "After the provider returns, the same customer gets semantic ok and is cached again",
      body(r).get("signals", {}).get("semantic") == "ok", f"{body(r).get('signals')} cache={r.h('x-recommendations-cache')}")

failed = summary()
json.dump(RESULTS, open(os.path.join(OUT, f"qa_probe4-{RUN}.json"), "w"), indent=1, ensure_ascii=False)
sys.exit(1 if failed else 0)
