"""QA part 1: spec scenarios through the Gateway, no faults. Never prints tokens/passwords."""
import json
import os
import sys
import time
from datetime import UTC, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qa_lib import (RESULTS, buy, check, container, create_published_event, http, in_recs_container,  # noqa: E402
                    info, log, login, me, now_docker_ts, promote_owner, rec_ids, recs, redis, register,
                    service_logs, summary)

PW = os.environ["DEMO_SEED_PASSWORD"]
ADMIN_PW = os.environ["H3_TEST_PASSWORD"]
RUN = os.environ.get("QA_RUN", str(int(time.time())))
OUT = os.environ.get("QA_OUT", ".")
SEMANTIC = os.environ.get("QA_SEMANTIC", "disabled")

admin = login("h5admin", ADMIN_PW)
owner = register(f"qa-org-{RUN}", PW, "QA organizer (demo)")
promote_owner(admin, owner)
owner = login(f"qa-org-{RUN}", PW)  # fresh token with the promoted role
jazz = login("demo-jazz", PW)
now = datetime.now(UTC)

# ---------------- customer-preferences ----------------
log("== customer-preferences")
c1 = register(f"qa-c1-{RUN}", PW)
r = http("GET", "/api/v1/me/preferences", token=c1)
b = r.json()
check("CP-1", "No preferences yet: 200, empty text, no update time",
      r.status == 200 and b == {"text": "", "updated_at": None},
      f"{r.status} {b} cache-control={r.h('cache-control')}")
check("CP-PRIV-1a", "GET preferences carries Cache-Control: no-store", r.h("cache-control") == "no-store",
      r.h("cache-control"))
txt = "jazz, blues and independent theatre"
r = http("PUT", "/api/v1/me/preferences", token=c1, body={"text": txt})
saved = r.json()
r2 = http("GET", "/api/v1/me/preferences", token=c1)
check("CP-2", "Save and read back: same text and the save time",
      r.status == 200 and r2.status == 200 and r2.json()["text"] == txt and r2.json()["updated_at"]
      and r2.json()["updated_at"] == saved["updated_at"],
      f"PUT {r.status} GET {r2.status} text_equal={r2.json().get('text') == txt} updated_at={r2.json().get('updated_at')}")
check("CP-PRIV-1b", "PUT preferences carries Cache-Control: no-store", r.h("cache-control") == "no-store",
      r.h("cache-control"))
marker = f"qamarker{RUN}ñandú"
long_txt = (marker + " ") + "x" * (501 - len(marker) - 1)
assert len(long_txt) == 501
r = http("PUT", "/api/v1/me/preferences", token=c1, body={"text": long_txt})
r2 = http("GET", "/api/v1/me/preferences", token=c1)
check("CP-3", "Text too long (501 chars): 422 and previous preferences unchanged",
      r.status == 422 and r2.json()["text"] == txt and r2.json()["updated_at"] == saved["updated_at"],
      f"PUT {r.status} cache-control={r.h('cache-control')} body_echoes_text={marker.encode() in r.body}; GET text unchanged={r2.json()['text'] == txt}")
check("CP-3b", "422 body does not echo the submitted text", marker.encode() not in r.body, f"len(body)={len(r.body)}")
acc = "Teatro, ópera y música andina: ¡pingüino ñandú café! "
exact = (acc * 20)[:500]
r = http("PUT", "/api/v1/me/preferences", token=c1, body={"text": exact})
r2 = http("GET", "/api/v1/me/preferences", token=c1)
check("CP-X1", "Boundary: exactly 500 characters with accents (multi-byte) is accepted and read back byte-identical",
      r.status == 200 and r2.json()["text"] == exact, f"PUT {r.status} len={len(exact)} utf8_bytes={len(exact.encode())} equal={r2.json()['text'] == exact}")
emoji = "🎷" * 500
r = http("PUT", "/api/v1/me/preferences", token=c1, body={"text": emoji})
check("CP-X2", "Boundary: 500 astral code points (emoji) accepted (server counts code points)",
      r.status == 200, f"PUT {r.status}")
r = http("PUT", "/api/v1/me/preferences", token=c1, body={"text": "🎷" * 501})
check("CP-X3", "Boundary: 501 emoji rejected with 422", r.status == 422, f"PUT {r.status}")
r = http("PUT", "/api/v1/me/preferences", token=c1, body={"text": "bad\u0000nul"})
check("CP-X4", "NUL character rejected with 422 (not 500)", r.status == 422, f"PUT {r.status} {r.body[:120]!r}")
r = http("PUT", "/api/v1/me/preferences", token=c1, raw_body=b'{"text": 123}')
check("CP-X5", "Non-string text rejected with 422 and no-store", r.status == 422 and r.h("cache-control") == "no-store",
      f"PUT {r.status} {r.h('cache-control')}")
r = http("PUT", "/api/v1/me/preferences", token=c1, raw_body=b'not json')
check("CP-X6", "Malformed JSON rejected with 422 (not 500)", r.status == 422, f"PUT {r.status}")
r = http("PUT", "/api/v1/me/preferences", token=c1, body={"text": ""})
r2 = http("GET", "/api/v1/me/preferences", token=c1)
check("CP-X7", "Empty text can be saved (clears preferences)", r.status == 200 and r2.json()["text"] == "",
      f"PUT {r.status} GET text={r2.json()['text']!r}")
http("PUT", "/api/v1/me/preferences", token=c1, body={"text": txt})

for who, tok in (("event_owner", owner), ("administrator", admin)):
    rg = http("GET", "/api/v1/me/preferences", token=tok)
    rp = http("PUT", "/api/v1/me/preferences", token=tok, body={"text": f"owner text {RUN}"})
    check(f"CP-4-{who}", f"Account without the customer role ({who}): read and save are 403",
          rg.status == 403 and rp.status == 403, f"GET {rg.status} PUT {rp.status} no-store={rp.h('cache-control')}")
for label, tok in (("missing", None), ("rejected", "qa-forged-bearer-value-123")):
    rg = http("GET", "/api/v1/me/preferences", token=tok)
    rp = http("PUT", "/api/v1/me/preferences", token=tok, body={"text": "x"})
    check(f"CP-5-{label}", f"Bearer {label}: 401 with WWW-Authenticate: Bearer on GET and PUT",
          rg.status == 401 and rp.status == 401 and (rg.h("www-authenticate") or "").startswith("Bearer")
          and (rp.h("www-authenticate") or "").startswith("Bearer"),
          f"GET {rg.status} {rg.h('www-authenticate')} PUT {rp.status} {rp.h('www-authenticate')}")

# Logs omit text: a unique marker saved through the Gateway
t0 = now_docker_ts()
pmark = f"qaprivacy{RUN}zxq"
r = http("PUT", "/api/v1/me/preferences", token=c1, body={"text": f"me gusta {pmark} y el jazz"})
rid = r.h("x-request-id")
time.sleep(1)
gw = service_logs("h5-gateway", t0)
rl = service_logs("h5-recommendations", t0)
gw_line = [l for l in gw.splitlines() if "path=/api/v1/me/preferences" in l and "method=PUT" in l]
rec_line = [l for l in rl.splitlines() if rid and rid in l]
check("CP-PRIV-2", "Logs omit the text: Gateway and Recommendations lines carry method/path/status/duration/id but not the text",
      bool(gw_line) and bool(rec_line) and pmark not in gw and pmark not in rl
      and all(k in rec_line[0] for k in ("method=PUT", "path=/api/v1/me/preferences", "status=200", "duration_ms=", f"request_id={rid}"))
      and all(k in gw_line[-1] for k in ("method=PUT", "status=200", "request_time=", "request_id=")),
      f"gateway_line={gw_line[-1] if gw_line else None!r} recommendations_line={rec_line[0] if rec_line else None!r} marker_in_logs={pmark in gw or pmark in rl}")
allsvc = "".join(service_logs(s, t0) for s in ("h3-identity", "h3-events", "h4-ticketing"))
check("CP-PRIV-2b", "No other service log contains the preference text", pmark not in allsvc, f"marker_in_other_logs={pmark in allsvc}")
keys = redis("--scan", "--pattern", "*").split()
leak = [k for k in keys if pmark in k]
vals = []
for k in keys:
    if redis("TYPE", k) == "string":
        if pmark in redis("GET", k):
            vals.append(k.split(":")[2] if k.count(":") >= 2 else k)
check("CP-PRIV-3", "Redis holds no key or value containing the preference text", not leak and not vals,
      f"keys_scanned={len(keys)} key_hits={len(leak)} value_hits={vals}")

# ---------------- event-recommendations: access ----------------
log("== event-recommendations: access and limits")
r = recs(jazz)
items = r.json()["items"]
cat = http("GET", "/api/v1/events?limit=100", token=jazz).json()  # bypass the Gateway cache
pub = {e["id"]: e for e in cat["items"]}
nowc = datetime.now(UTC)
bad = [i["event"]["id"] for i in items if i["event"]["id"] not in pub
       or datetime.fromisoformat(i["event"]["start_at"].replace("Z", "+00:00")) <= nowc]
check("ER-1", "Customer receives recommendations: 200, at most 10 items, all published and in the future",
      r.status == 200 and 0 < len(items) <= 10 and not bad,
      f"{r.status} items={len(items)} not_published_or_started={bad} catalog_total={cat['total']}")
r = recs(jazz, 20)
check("ER-1b", "limit=20 (maximum) accepted, at most 20 items", r.status == 200 and len(r.json()["items"]) <= 20,
      f"{r.status} items={len(r.json()['items'])}")
for lim in ("50", "21", "0", "-1", "abc", "1.5"):
    t1 = now_docker_ts()
    r = recs(jazz, lim)
    time.sleep(0.3)
    idl = service_logs("h3-identity", t1)
    tkl = service_logs("h4-ticketing", t1)
    check(f"ER-2-{lim}", f"limit={lim}: 422 (no-store) and nothing computed (no Identity/Ticketing call)",
          r.status == 422 and r.h("cache-control") == "no-store" and "introspect" not in idl and "recommendation-signals" not in tkl,
          f"{r.status} cache-control={r.h('cache-control')} identity_called={'introspect' in idl} ticketing_called={'recommendation-signals' in tkl}")
r = recs(jazz, 1)
check("ER-2-1", "limit=1 accepted, exactly one item", r.status == 200 and len(r.json()["items"]) == 1, f"{r.status} {len(r.json()['items'])}")
for who, tok in (("event_owner", owner), ("administrator", admin)):
    t1 = now_docker_ts()
    r = recs(tok)
    time.sleep(0.3)
    tkl = service_logs("h4-ticketing", t1)
    check(f"ER-3-{who}", f"Account without the customer role ({who}): 403, nothing computed",
          r.status == 403 and "recommendation-signals" not in tkl and r.h("cache-control") == "no-store",
          f"{r.status} no-store={r.h('cache-control')} ticketing_called={'recommendation-signals' in tkl}")
for label, tok in (("missing", None), ("rejected", "qa-forged-bearer-value-123"), ("malformed", "a b c")):
    r = recs(tok)
    check(f"ER-4-{label}", f"Bearer {label}: 401 with WWW-Authenticate: Bearer",
          r.status == 401 and (r.h("www-authenticate") or "").startswith("Bearer") and r.h("cache-control") == "no-store",
          f"{r.status} www-authenticate={r.h('www-authenticate')} cache-control={r.h('cache-control')}")
r = http("GET", "/api/v1/me/recommendations", headers={"Authorization": "Basic Zm9vOmJhcg=="})
check("ER-4-basic", "Non-Bearer Authorization scheme: 401", r.status == 401, f"{r.status} {r.h('www-authenticate')}")

# ---------------- reasons ----------------
log("== reasons")
_pcode = r"""
import json, os, urllib.request
base = os.environ['TICKETING_SERVICE_URL']; tok = os.environ['RECOMMENDATIONS_INTERNAL_TOKEN']
req = urllib.request.Request(base + '/api/v1/internal/recommendation-signals/customers/CID/purchases', headers={'X-Internal-Service-Token': tok})
with urllib.request.urlopen(req, timeout=5) as r: print(json.dumps([p['event_id'] for p in json.load(r)]))
"""
rc, out, err = in_recs_container(_pcode.replace("CID", me(jazz)["id"]))
bought_ids = set(json.loads(out)) if rc == 0 else set()
r = recs(jazz, 20)
named = [(i["event"]["name"], rr) for i in r.json()["items"] for rr in i["reasons"] if rr["kind"] == "similar_to_purchase"]
ok_named = named and all(rr.get("event_id") in bought_ids and rr.get("event_name") for _, rr in named)
check("ER-R1", "Reason names the purchased event: every similar_to_purchase reason names an event the customer bought",
      ok_named, f"similar_to_purchase_reasons={len(named)} bought_events={len(bought_ids)} sample={named[0][1] if named else None}")
overlap = set(rec_ids(r)) & bought_ids
check("ER-B0", "No bought event is recommended (demo-jazz, limit=20)", not overlap, f"overlap={len(overlap)}")
allowed = {"similar_to_purchase", "matches_preferences", "same_organizer", "same_venue", "popular", "starting_soon"}
kinds = {rr["kind"] for i in r.json()["items"] for rr in i["reasons"]}
check("ER-R0", "Every item carries at least one reason from the allowed set",
      all(i["reasons"] for i in r.json()["items"]) and kinds <= allowed, f"kinds={sorted(kinds)}")

# ---------------- cold start ordering ----------------
log("== cold start")
code = r"""
import json, os, urllib.request
base = os.environ['TICKETING_SERVICE_URL']; tok = os.environ['RECOMMENDATIONS_INTERNAL_TOKEN']
req = urllib.request.Request(base + '/api/v1/internal/recommendation-signals/popularity', headers={'X-Internal-Service-Token': tok})
with urllib.request.urlopen(req, timeout=5) as r: print(json.dumps(json.load(r)))
"""
rc, out, err = in_recs_container(code)
sales = {p["event_id"]: p["tickets"] for p in json.loads(out)} if rc == 0 else {}
cold = register(f"qa-cold-{RUN}", PW)
r = recs(cold, 20)
b = r.json()
seq = [(sales.get(i["event"]["id"], 0), i["event"]["start_at"], i["event"]["name"]) for i in b["items"]]
ordered = all((a[0] > c[0]) or (a[0] == c[0] and a[1] <= c[1]) for a, c in zip(seq, seq[1:]))
check("ER-C1", "New customer: strategy popularity, ordered by tickets sold (desc) then earliest start",
      r.status == 200 and b["strategy"] == "popularity" and ordered,
      f"strategy={b['strategy']} sequence(sold,start)={[(s, st[:16]) for s, st, _ in seq]}")
reasons_ok = all((("popular" in [x["kind"] for x in i["reasons"]]) if sales.get(i["event"]["id"], 0) > 0
                  else ([x["kind"] for x in i["reasons"]] == ["starting_soon"])) for i in b["items"])
check("ER-R2", "Cold start reasons: sold events say popular; unsold events say only starting_soon (never popular)",
      reasons_ok, f"{[(sales.get(i['event']['id'], 0), [x['kind'] for x in i['reasons']]) for i in b['items']]}")
info(f"popularity figures seen by the internal route: {len(sales)} events")

# ---------------- lexical: exact names (Teatro Colón) ----------------
log("== lexical exact names")
start = now + timedelta(days=20)
x = create_published_event(owner, f"QA recital de arpa barroca {RUN}", "Teatro Colón",
                           "Recital íntimo de arpa barroca.", start)
same_start = now + timedelta(days=30)
desc = "Concierto de laúd renacentista con repertorio antiguo."
y = create_published_event(owner, f"QA concierto de laúd {RUN}", "Teatro Colón", desc, same_start)
z = create_published_event(owner, f"QA concierto de laúd {RUN}", "Sala Norte QA", desc, same_start)
lex = register(f"qa-lex-{RUN}", PW)
o = buy(lex, x)
info(f"lexical customer bought X at Teatro Colón: HTTP {o.status}")
time.sleep(61)  # let the 60 s Recommendations catalog copy expire so the new events are seen
r = recs(lex, 20)
b = r.json()
ids = rec_ids(r)
pos_y = ids.index(y) if y in ids else None
pos_z = ids.index(z) if z in ids else None
check("ER-L1", f"Exact names drive lexical similarity (semantic {b['signals']['semantic']}): same-venue event ranks above the other-venue twin",
      pos_y is not None and (pos_z is None or pos_y < pos_z) and b["signals"]["semantic"] != "ok",
      f"pos_same_venue={pos_y} pos_other_venue={pos_z} strategy={b['strategy']} x_excluded={x not in ids}")
check("ER-B1", "Event bought moments earlier is not recommended", x not in ids, f"x_in_list={x in ids}")

# ---------------- preferences drive similarity without history ----------------
log("== preferences without history")
st = now + timedelta(days=40)
cm = create_published_event(owner, f"QA stand-up comedy night {RUN}", "Sala QA Sur", "An evening of stand-up comedy.", st)
op = create_published_event(owner, f"QA opera gala {RUN}", "Sala QA Sur", "An evening of opera arias.", st)
pc = register(f"qa-pref-{RUN}", PW)
http("PUT", "/api/v1/me/preferences", token=pc, body={"text": "stand-up comedy"})
time.sleep(61)
r = recs(pc, 20)
b = r.json()
ids = rec_ids(r)
pc_pos, po_pos = (ids.index(cm) if cm in ids else None), (ids.index(op) if op in ids else None)
check("ER-P1", "Preferences drive similarity without history: comedy show ranks above the opera (lexical path)",
      pc_pos is not None and (po_pos is None or pc_pos < po_pos),
      f"pos_comedy={pc_pos} pos_opera={po_pos} strategy={b['strategy']} semantic={b['signals']['semantic']} reasons={[x['kind'] for x in b['items'][pc_pos]['reasons']] if pc_pos is not None else None}")
mp = [x for x in b["items"][pc_pos]["reasons"] if x["kind"] == "matches_preferences"] if pc_pos is not None else []
check("ER-R3", "matches_preferences reason appears for the preference match", bool(mp), f"{mp}")

# ---------------- caching-policy (Events + Gateway) ----------------
log("== caching policy")
r = http("GET", "/api/v1/events/00000000-0000-0000-0000-00000000dead")
check("CA-4a", "Missing event detail: 404 with Cache-Control: no-store", r.status == 404 and r.h("cache-control") == "no-store",
      f"{r.status} {r.h('cache-control')} x-cache-status={r.h('x-cache-status')}")
d = create_published_event(owner, f"QA borrador {RUN}", "Sala QA", "draft", now + timedelta(days=50), publish=False)
r = http("GET", f"/api/v1/events/{d}")
check("CA-4b", "Draft event detail: 404 with Cache-Control: no-store", r.status == 404 and r.h("cache-control") == "no-store",
      f"{r.status} {r.h('cache-control')}")
r = http("GET", f"/api/v1/events/{d}", token=owner)
check("CA-4c", "Draft detail with the owner's Authorization: still 404 no-store (no private copy)", r.status == 404 and r.h("cache-control") == "no-store",
      f"{r.status} {r.h('cache-control')} x-cache-status={r.h('x-cache-status')}")
# revalidation after a change (bypassing the Gateway cache with Authorization, i.e. Events' own validators)
a = http("GET", "/api/v1/events?limit=100", token=jazz)
et = a.h("etag")
create_published_event(owner, f"QA nuevo publicado {RUN}", "Sala QA", "new", now + timedelta(days=3))
r = http("GET", "/api/v1/events?limit=100", token=jazz, headers={"If-None-Match": et})
check("CA-3", "Revalidation after a change: 200 with the new catalog and a different ETag",
      r.status == 200 and r.h("etag") and r.h("etag") != et and r.json()["total"] == a.json()["total"] + 1,
      f"{r.status} old={et} new={r.h('etag')} total {a.json()['total']}->{r.json()['total']}")
r = http("GET", "/api/v1/events?limit=100", token=jazz, headers={"If-None-Match": r.h("etag")})
check("CA-2b", "Catalog revalidation without changes: 304, empty body", r.status == 304 and r.body == b"", f"{r.status} len={len(r.body)}")
r = http("GET", "/api/v1/events?limit=100", token=jazz, headers={"If-None-Match": f'"zzz", W/{et and et}, {a.h("etag")}'})
info(f"If-None-Match list containing a stale and the old ETag: {r.status}")
# HIT does not contact Events
q = f"/api/v1/events?limit=7&offset={int(RUN) % 50 + 1}"
t1 = now_docker_ts()
r1 = http("GET", q)
r2 = http("GET", q)
time.sleep(0.5)
evl = [l for l in service_logs("h3-events", t1).splitlines() if "path=/api/v1/events " in l + " " and "method=GET" in l]
check("CA-5", "Repeated anonymous read: second is X-Cache-Status HIT and Events saw one request only",
      r1.h("x-cache-status") == "MISS" and r2.h("x-cache-status") == "HIT" and len(evl) == 1,
      f"first={r1.h('x-cache-status')} second={r2.h('x-cache-status')} events_log_lines={len(evl)}")
rh = http("HEAD", q)
check("CA-5b", "Anonymous HEAD on a cached catalog key is served from the cache", rh.h("x-cache-status") == "HIT", f"{rh.status} {rh.h('x-cache-status')}")
rh = http("HEAD", q, token=jazz)
check("CA-6b", "HEAD with Authorization bypasses the cache", rh.h("x-cache-status") == "BYPASS", f"{rh.status} {rh.h('x-cache-status')}")
q2 = f"/api/v1/events?limit=6&offset={int(RUN) % 50 + 1}"
ra = http("GET", q2, token=jazz)
rb = http("GET", q2)
check("CA-6", "Authenticated read is forwarded and not stored: next anonymous read is a MISS",
      ra.h("x-cache-status") == "BYPASS" and rb.h("x-cache-status") == "MISS", f"auth={ra.h('x-cache-status')} then_anon={rb.h('x-cache-status')}")
# routes outside the public reads never HIT, and carry no-store
ev = ids[0] if ids else x
checks = [
    ("inventory", "GET", f"/api/v1/events/{ev}/inventory", None, "no-store"),
    ("me/tickets", "GET", "/api/v1/me/tickets", jazz, "no-store"),
    ("auth/me", "GET", "/api/v1/auth/me", jazz, "no-store"),
    ("me/recommendations", "GET", "/api/v1/me/recommendations", jazz, "private, no-cache"),
    ("me/preferences", "GET", "/api/v1/me/preferences", c1, "no-store"),
]
for name, m, p, tok, cc in checks:
    s1 = http(m, p, token=tok)
    s2 = http(m, p, token=tok)
    check(f"CA-7-{name}", f"{name}: never answered from the Gateway cache; Cache-Control {cc}",
          s1.h("x-cache-status") in (None,) and s2.h("x-cache-status") in (None,) and s2.h("cache-control") == cc,
          f"x-cache-status={s1.h('x-cache-status')},{s2.h('x-cache-status')} cache-control={s2.h('cache-control')}")
lg = http("POST", "/api/v1/auth/login", body={"username": "demo-jazz", "password": PW})
check("CA-7-login", "auth/login: no-store and not cached", lg.h("cache-control") == "no-store" and lg.h("x-cache-status") is None,
      f"{lg.status} {lg.h('cache-control')} {lg.h('x-cache-status')}")
o = buy(c1, ids[0] if ids else x)
check("CA-7-orders", "POST /orders: no-store and not cached", o.h("cache-control") == "no-store" and o.h("x-cache-status") is None,
      f"{o.status} {o.h('cache-control')} {o.h('x-cache-status')}")
r = recs(jazz)
check("CA-8", "Recommendations are private: private, no-cache + ETag + Vary: Authorization",
      r.h("cache-control") == "private, no-cache" and r.h("etag") and r.h("vary") == "Authorization",
      f"{r.h('cache-control')} etag={bool(r.h('etag'))} vary={r.h('vary')}")
r2 = recs(jazz, headers={"If-None-Match": r.h("etag")})
check("CA-9", "Recommendations revalidated without changes: 304 without a body", r2.status == 304 and r2.body == b"",
      f"{r2.status} len={len(r2.body)} x-recommendations-cache={r2.h('x-recommendations-cache')}")
r3 = recs(jazz, headers={"If-None-Match": "*"})
info(f"If-None-Match: * on recommendations -> {r3.status}")
# Redis TTLs
keys = redis("--scan", "--pattern", "rec:v1:*").split()
ttl = {}
for k in keys:
    kind = k.split(":")[2]
    ttl.setdefault(kind, []).append(int(redis("TTL", k)))
limits = {"catalog": 60, "popularity": 300, "event": 600, "qemb": 86400, "list": 120}
ok = all(kind in limits and all(0 < t <= limits[kind] for t in v) for kind, v in ttl.items())
check("CA-10", "Redis keys have the TTL of their data type (catalog<=60, popularity<=300, event<=600, qemb<=86400, list<=120)",
      ok and "catalog" in ttl, f"{ {k: (len(v), min(v), max(v)) for k, v in ttl.items()} }")

# ---------------- gateway-stage-i routing and audit ----------------
log("== gateway routing and audit")
t1 = now_docker_ts()
r = http("PUT", "/api/v1/me/preferences", token=c1, body={"text": txt})
rid = r.h("x-request-id")
r2 = recs(c1)
rid2 = r2.h("x-request-id")
time.sleep(1)
logs = {s: service_logs(s, t1) for s in ("h5-gateway", "h5-recommendations", "h3-identity", "h3-events", "h4-ticketing")}
who_pref = [s for s, l in logs.items() if "path=/api/v1/me/preferences" in l]
who_rec = [s for s, l in logs.items() if "path=/api/v1/me/recommendations" in l]
check("GW-1", "Recommendation and preference routes are handled by Recommendations only",
      sorted(who_pref) == ["h5-gateway", "h5-recommendations"] and sorted(who_rec) == ["h5-gateway", "h5-recommendations"],
      f"preferences_path_seen_in={who_pref} recommendations_path_seen_in={who_rec}")
hops = {s: [l for l in logs[s].splitlines() if rid2 and rid2 in l] for s in logs}
check("GW-AUD-1", "A recommendation request (rid from the response) is logged with duration by Gateway, Recommendations and Identity",
      all(hops[s] for s in ("h5-gateway", "h5-recommendations", "h3-identity")) and all(("duration_ms=" in hops[s][0] or "request_time=" in hops[s][0]) for s in ("h5-recommendations", "h3-identity")),
      f"hops_with_id={[s for s in hops if hops[s]]}")
forged = f"qaforged{RUN}tokenvalue"
t1 = now_docker_ts()
r = recs(forged)
rid3 = r.h("x-request-id")
time.sleep(1)
logs = {s: service_logs(s, t1) for s in ("h5-gateway", "h5-recommendations", "h3-identity", "h3-events", "h4-ticketing")}
hops = [s for s in logs if rid3 and rid3 in logs[s]]
leak = [s for s in logs if forged in logs[s]]
check("GW-AUD-2", "Invalid-token call: correlated 401 records at Gateway, Recommendations and Identity; no token in any log",
      r.status == 401 and {"h5-gateway", "h5-recommendations", "h3-identity"} <= set(hops) and not leak,
      f"status={r.status} hops={hops} token_in_logs={leak}")
for p in ("/api/v1/internal/recommendation-signals/popularity",
          "/api/v1/events/../internal/recommendation-signals/popularity",
          "/api/v1/events/%2e%2e/internal/recommendation-signals/popularity",
          "/api/v1//internal/recommendation-signals/popularity",
          "/api/v1/events/x/..%2F..%2Finternal%2Frecommendation-signals%2Fpopularity",
          "/api/v1/INTERNAL/recommendation-signals/popularity"):
    r = http("GET", p, headers={"X-Internal-Service-Token": "guess"})
    check(f"GW-2:{p}", "Private purchase-signal route variants are not forwarded to Ticketing (404/400/503, never 200/401)",
          r.status in (400, 404, 503), f"{r.status} {r.body[:60]!r}")

# ---------------- ticketing signals (inside the network) ----------------
log("== ticketing signals")
esc = login("demo-escena", PW)
cid = me(esc)["id"]
code = r"""
import json, os, sys, urllib.request, urllib.error
base = os.environ['TICKETING_SERVICE_URL']; tok = os.environ['RECOMMENDATIONS_INTERNAL_TOKEN']
cid = sys.argv[1]
def get(path, token):
    h = {} if token is None else {'X-Internal-Service-Token': token}
    req = urllib.request.Request(base + path, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=5) as r: return r.status, r.headers.get('Cache-Control'), json.load(r)
    except urllib.error.HTTPError as e: return e.code, e.headers.get('Cache-Control'), None
out = {}
for name, path in (('purchases', f'/api/v1/internal/recommendation-signals/customers/{cid}/purchases'), ('popularity', '/api/v1/internal/recommendation-signals/popularity')):
    out[name] = get(path, tok)
    out[name + '_missing'] = get(path, None)[:2]
    out[name + '_wrong'] = get(path, tok[:-1] + ('0' if tok[-1] != '0' else '1'))[:2]
    out[name + '_short'] = get(path, 'short')[:2]
print(json.dumps(out))
""".replace("sys.argv[1]", repr(cid))
rc, out, err = in_recs_container(code)
res = json.loads(out) if rc == 0 else {}
pu = res.get("purchases", [0, None, None])
check("TS-1", "Customer's purchased events: 200, newest first, ticket count and last purchase time, no ticket/seat/order ids",
      pu[0] == 200 and pu[2] and all(set(e) == {"event_id", "tickets", "last_purchased_at"} for e in pu[2])
      and [e["last_purchased_at"] for e in pu[2]] == sorted([e["last_purchased_at"] for e in pu[2]], reverse=True),
      f"status={pu[0]} rows={len(pu[2] or [])} keys={sorted(set().union(*[set(e) for e in pu[2]])) if pu[2] else None} tickets={[e['tickets'] for e in pu[2] or []]}")
po = res.get("popularity", [0, None, None])
check("TS-2", "Tickets sold per event: 200, most sold first, only event_id and tickets",
      po[0] == 200 and po[2] and [e["tickets"] for e in po[2]] == sorted([e["tickets"] for e in po[2]], reverse=True)
      and all(set(e) == {"event_id", "tickets"} for e in po[2]), f"status={po[0]} rows={len(po[2] or [])}")
check("TS-4", "Wrong, missing or short credential: 401",
      all(res.get(k, [0])[0] == 401 for k in ("purchases_missing", "purchases_wrong", "purchases_short", "popularity_missing", "popularity_wrong", "popularity_short")),
      f"{ {k: v for k, v in res.items() if k.endswith(('_missing', '_wrong', '_short'))} }")
check("TS-5", "Signal responses carry Cache-Control: no-store (200 and 401)",
      pu[1] == "no-store" and po[1] == "no-store" and all(res.get(k, [0, None])[1] == "no-store" for k in ("purchases_missing", "popularity_wrong")),
      f"purchases={pu[1]} popularity={po[1]} 401={res.get('purchases_missing')}")
# hexagonal: Recommendations holds no credentials for other databases
rc, out, err = in_recs_container(r"""
import os
names = sorted(k for k in os.environ if any(w in k.upper() for w in ('DATABASE', 'POSTGRES', 'DB_', 'PG')))
from urllib.parse import urlsplit
print(names, urlsplit(os.environ.get('DATABASE_URL','')).hostname)
""")
check("HX-2", "Recommendations has only its own database URL (no credentials for other services' databases)",
      rc == 0 and "h5-recommendations-db" in out and "h3-" not in out and "h4-" not in out, out.strip())

failed = summary()
json.dump(RESULTS, open(os.path.join(OUT, f"qa_probe1-{RUN}.json"), "w"), indent=1, ensure_ascii=False)
sys.exit(1 if failed else 0)
