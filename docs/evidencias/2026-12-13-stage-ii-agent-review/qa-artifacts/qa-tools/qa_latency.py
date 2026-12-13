import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qa_lib import login, recs
PW = os.environ["DEMO_SEED_PASSWORD"]
for user in ("demo-jazz", "demo-escena", "demo-recien-llegado"):
    t = login(user, PW)
    for i in range(2):
        s = time.time(); r = recs(t); el = time.time() - s
        b = r.json() if r.status == 200 else {}
        print(f"{user} #{i+1}: {r.status} {el:.2f}s degraded={b.get('degraded')} semantic={b.get('signals', {}).get('semantic')} cache={r.h('x-recommendations-cache')}", flush=True)
