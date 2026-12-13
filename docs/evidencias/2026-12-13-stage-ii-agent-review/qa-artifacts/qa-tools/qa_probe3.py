"""QA part 3: scenarios that need a healthy embedding model (Ollama overlay). Restores what it pauses."""
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qa_lib import (RESULTS, buy, check, container, create_published_event, http, info, log, login,  # noqa: E402
                    promote_owner, rec_ids, recs, redis, register, summary)

PW = os.environ["DEMO_SEED_PASSWORD"]
ADMIN_PW = os.environ["H3_TEST_PASSWORD"]
RUN = os.environ.get("QA_RUN", str(int(time.time())))
OUT = os.environ.get("QA_OUT", ".")


def docker(*a):
    return subprocess.run(["docker", *a], capture_output=True, text=True)


def ollama_embed_calls():
    out = docker("logs", container("h5-ollama")).stderr + docker("logs", container("h5-ollama")).stdout
    return sum(1 for line in out.splitlines() if "/v1/embeddings" in line and "POST" in line)


def body(r):
    return r.json() if r.status == 200 else {}


admin = login("h5admin", ADMIN_PW)
owner = register(f"qa-org3-{RUN}", PW, "QA organizer 3 (demo)")
promote_owner(admin, owner)
owner = login(f"qa-org3-{RUN}", PW)
T0 = datetime.now(UTC)

# Events for the semantic scenarios and the started-event check
same = T0 + timedelta(days=45)
jazz_bought = create_published_event(owner, f"QA noche de jazz con saxofón {RUN}", "Sala QA Centro",
                                     "Cuarteto de jazz con saxofón tenor y contrabajo.", T0 + timedelta(days=12))
blues = create_published_event(owner, f"QA festival de blues del delta {RUN}", "Sala QA Centro",
                               "Guitarras slide, armónica y canciones del delta del Misisipi.", same)
futbol = create_published_event(owner, f"QA partido de fútbol de primera {RUN}", "Sala QA Centro",
                                "Clásico de la liga con dos equipos de primera división.", same)
monologos = create_published_event(owner, f"QA noche de monólogos humorísticos {RUN}", "Sala QA Centro",
                                   "Humoristas cuentan historias para reírse toda la noche.", same)
traviata = create_published_event(owner, f"QA gala lírica La Traviata {RUN}", "Sala QA Centro",
                                  "Soprano, tenor y orquesta interpretan la ópera de Verdi.", same)
v_start = T0 + timedelta(seconds=170)
soon = create_published_event(owner, f"QA función de títeres kamishibai {RUN}", "Sala QA Centro",
                              "Teatro de papel japonés para chicos.", v_start, end=v_start + timedelta(hours=2))
info(f"created 6 QA events; the soon-starting one starts at {v_start.isoformat()}")
time.sleep(62)  # the Recommendations catalog copy (60 s) now includes them

# ---- semantic: history and preferences ----
log("== semantic ranking (model on)")
hist = register(f"qa-hist-{RUN}", PW)
o = buy(hist, jazz_bought)
r = recs(hist, 20)
b = body(r)
ids = rec_ids(r)
pb, pf = (ids.index(blues) if blues in ids else None), (ids.index(futbol) if futbol in ids else None)
check("ER-S1", "History drives semantic similarity: after buying a jazz concert, the blues festival (no shared word) ranks above the football match",
      b.get("signals", {}).get("semantic") == "ok" and pb is not None and (pf is None or pb < pf),
      f"purchase={o.status} semantic={b.get('signals', {}).get('semantic')} pos_blues={pb} pos_football={pf}")
pref = register(f"qa-pref3-{RUN}", PW)
http("PUT", "/api/v1/me/preferences", token=pref, body={"text": "stand-up comedy"})
r = recs(pref, 20)
b = body(r)
ids = rec_ids(r)
pm, pt = (ids.index(monologos) if monologos in ids else None), (ids.index(traviata) if traviata in ids else None)
check("ER-S2", "Preferences drive similarity without history (semantic, no shared word): 'stand-up comedy' ranks the monologue night above the opera",
      b.get("signals", {}).get("semantic") == "ok" and pm is not None and (pt is None or pm < pt),
      f"semantic={b.get('signals', {}).get('semantic')} pos_monologues={pm} pos_opera={pt} strategy={b.get('strategy')}")

# ---- list cache: HIT, purchase, preference save, 304 ----
log("== customer list cache (non-degraded)")
c = register(f"qa-cache-{RUN}", PW)
http("PUT", "/api/v1/me/preferences", token=c, body={"text": "títeres y teatro de papel kamishibai"})
r1 = recs(c)
r2 = recs(c)
check("CA-11", "Repeated request with nothing changed: first MISS then HIT, not degraded",
      r1.h("x-recommendations-cache") == "MISS" and r2.h("x-recommendations-cache") == "HIT" and body(r2).get("degraded") is False,
      f"{r1.h('x-recommendations-cache')} -> {r2.h('x-recommendations-cache')} degraded={body(r2).get('degraded')} same_etag={r1.h('etag') == r2.h('etag')}")
r3 = recs(c, headers={"If-None-Match": r2.h("etag")})
check("CA-9b", "HIT revalidated with If-None-Match: 304 without a body", r3.status == 304 and r3.body == b"",
      f"{r3.status} cache={r3.h('x-recommendations-cache')}")
soon_in = soon in rec_ids(r2)
check("ER-T1", "Precondition: the soon-starting event is in the cached list", soon_in, f"in_list={soon_in}")
# list TTL and Redis contents
keys = redis("--scan", "--pattern", "rec:v1:*").split()
ttl = {}
for k in keys:
    ttl.setdefault(k.split(":")[2], []).append(int(redis("TTL", k)))
limits = {"catalog": 60, "popularity": 300, "event": 600, "qemb": 86400, "list": 120}
check("CA-10b", "Redis TTLs per data type with the model on (list<=120 s, qemb<=24 h, catalog<=60 s, popularity<=300 s, event<=600 s)",
      all(k in limits and all(0 < t <= limits[k] for t in v) for k, v in ttl.items()) and "list" in ttl and "qemb" in ttl,
      f"{ {k: (len(v), min(v), max(v)) for k, v in ttl.items()} }")
marker = f"qamarker{RUN}"
pm_c = register(f"qa-mark-{RUN}", PW)
http("PUT", "/api/v1/me/preferences", token=pm_c, body={"text": f"origami {marker} y kamishibai"})
recs(pm_c)
recs(pm_c)
hits = []
for k in redis("--scan", "--pattern", "*").split():
    if marker in k or (redis("TYPE", k) == "string" and marker in redis("GET", k)):
        hits.append(k.split(":")[2] if k.count(":") >= 2 else "?")
check("CP-PRIV-3b", "Redis holds no key or value containing the preference text (model on, list and query vector cached)",
      not hits, f"keys_scanned={len(redis('--scan', '--pattern', '*').split())} hits={hits}")
# same preference text -> embedded once
same_text = f"música de cámara barroca con clave {RUN}"
a1 = register(f"qa-same-a-{RUN}", PW)
a2 = register(f"qa-same-b-{RUN}", PW)
http("PUT", "/api/v1/me/preferences", token=a1, body={"text": same_text})
http("PUT", "/api/v1/me/preferences", token=a2, body={"text": same_text})
n0 = ollama_embed_calls()
ra = recs(a1)
n1 = ollama_embed_calls()
rb = recs(a2)
n2 = ollama_embed_calls()
check("CA-12", "Same preference text for two customers: the provider is asked to embed it once",
      n1 - n0 >= 1 and n2 - n1 == 0 and body(ra).get("signals", {}).get("semantic") == "ok" and body(rb).get("signals", {}).get("semantic") == "ok",
      f"embed calls: first customer +{n1 - n0}, second customer +{n2 - n1}")
# purchase invalidates
before = recs(c)
o = buy(c, rec_ids(before)[0])
after = recs(c)
check("CA-13", "Request after a purchase: MISS and the bought event is excluded (non-degraded path)",
      before.h("x-recommendations-cache") == "HIT" and after.h("x-recommendations-cache") == "MISS" and rec_ids(before)[0] not in rec_ids(after),
      f"before={before.h('x-recommendations-cache')} purchase={o.status} after={after.h('x-recommendations-cache')} excluded={rec_ids(before)[0] not in rec_ids(after)}")
again = recs(c)
info(f"after the purchase, next request: {again.h('x-recommendations-cache')}")
# preference save invalidates and applies
p1 = recs(c)
http("PUT", "/api/v1/me/preferences", token=c, body={"text": "stand-up comedy"})
p2 = recs(c)
p3 = recs(c)
mono_pos = rec_ids(p2).index(monologos) if monologos in rec_ids(p2) else None
check("CP-6", "Preferences change after a cached response: next response is MISS, computed from the new preferences, then HIT",
      p1.h("x-recommendations-cache") == "HIT" and p2.h("x-recommendations-cache") == "MISS" and p3.h("x-recommendations-cache") == "HIT"
      and mono_pos is not None and (traviata not in rec_ids(p2) or mono_pos < rec_ids(p2).index(traviata)),
      f"before={p1.h('x-recommendations-cache')} after_save={p2.h('x-recommendations-cache')} next={p3.h('x-recommendations-cache')} monologues_pos={mono_pos}")
http("PUT", "/api/v1/me/preferences", token=c, body={"text": "títeres y teatro de papel kamishibai"})
q1 = recs(c)
q2 = recs(c)
info(f"re-cached for the start test: {q1.h('x-recommendations-cache')} -> {q2.h('x-recommendations-cache')}, soon in list={soon in rec_ids(q2)}")
t_cached = time.time()

# ---- provider down (paused) -> degraded, never HIT ----
log("== embedding provider timeout")
d = register(f"qa-prov-{RUN}", PW)
buy(d, jazz_bought)
docker("pause", container("h5-ollama"))
try:
    s = time.time()
    r = recs(d)
    el = time.time() - s
    b = body(r)
    check("ER-D1", "Embedding provider times out: 200, degraded, semantic unavailable, items from lexical and popularity",
          r.status == 200 and b.get("degraded") is True and b["signals"]["semantic"] == "unavailable" and b["signals"]["lexical"] == "ok" and len(b["items"]) > 0,
          f"{r.status} after {el:.1f}s signals={b.get('signals')}")
    r2 = recs(d)
    check("CA-14", "Degraded list is not cached: the repeat is MISS (never HIT)", r2.h("x-recommendations-cache") == "MISS", r2.h("x-recommendations-cache"))
finally:
    docker("unpause", container("h5-ollama"))
r = recs(d)
check("ER-D1b", "After the provider returns, the semantic signal is ok again", body(r).get("signals", {}).get("semantic") == "ok", f"{body(r).get('signals')}")

# ---- started event while the list is cached ----
log("== started event with a cached list")
wait = max(0.0, v_start.timestamp() + 3 - time.time())
info(f"waiting {wait:.0f}s for the event to start (list cached {time.time() - t_cached:.0f}s ago, TTL 120 s)")
time.sleep(wait)
age = time.time() - t_cached
r = recs(c)
check("ER-B2b", "Event already started: not recommended even though the previous list is still cached (miss on a started item)",
      soon not in rec_ids(r) and age < 120, f"cache={r.h('x-recommendations-cache')} soon_in_list={soon in rec_ids(r)} list_age={age:.0f}s")

# ---- list expiry ----
log("== list expiry (120 s)")
e = register(f"qa-exp-{RUN}", PW)
http("PUT", "/api/v1/me/preferences", token=e, body={"text": "ópera y música lírica"})
x1 = recs(e)
x2 = recs(e)
t_x = time.time()
time.sleep(122)
x3 = recs(e)
check("CA-15", "Request after the cached list expires (>120 s): MISS",
      x1.h("x-recommendations-cache") == "MISS" and x2.h("x-recommendations-cache") == "HIT" and x3.h("x-recommendations-cache") == "MISS",
      f"{x1.h('x-recommendations-cache')} -> {x2.h('x-recommendations-cache')} -> after {time.time() - t_x:.0f}s {x3.h('x-recommendations-cache')}")

# ---- Redis down: same items as with an empty cache ----
log("== Redis down vs empty cache (model on)")
g = login("demo-escena", PW)
docker("stop", container("h5-redis"))
try:
    rb = recs(g, 20)
finally:
    docker("start", container("h5-redis"))
    for _ in range(30):
        if docker("inspect", "-f", "{{.State.Health.Status}}", container("h5-redis")).stdout.strip() == "healthy":
            break
        time.sleep(1)
re_ = recs(g, 20)
check("CA-16", "Cache server down: 200 BYPASS with the same items as computed with an empty cache",
      rb.status == 200 and rb.h("x-recommendations-cache") == "BYPASS" and re_.h("x-recommendations-cache") == "MISS"
      and rec_ids(rb) == rec_ids(re_) and body(rb).get("degraded") is False,
      f"down={rb.status}/{rb.h('x-recommendations-cache')} empty={re_.h('x-recommendations-cache')} same_items={rec_ids(rb) == rec_ids(re_)} same_etag={rb.h('etag') == re_.h('etag')}")

failed = summary()
json.dump(RESULTS, open(os.path.join(OUT, f"qa_probe3-{RUN}.json"), "w"), indent=1, ensure_ascii=False)
sys.exit(1 if failed else 0)
