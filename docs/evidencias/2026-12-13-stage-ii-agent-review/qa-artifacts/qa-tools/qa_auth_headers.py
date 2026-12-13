import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qa_lib import http, login, register, me
PW = os.environ["DEMO_SEED_PASSWORD"]; ADMIN_PW = os.environ["H3_TEST_PASSWORD"]
import time
u = f"qa-hdr-{int(time.time())}"
r = http("POST", "/api/v1/auth/register", body={"username": u, "password": PW, "display_name": "QA"})
print("POST /auth/register", r.status, "cache-control=", r.h("cache-control"))
r = http("POST", "/api/v1/auth/login", body={"username": u, "password": PW})
print("POST /auth/login", r.status, "cache-control=", r.h("cache-control"))
t = r.json()["access_token"]
r = http("POST", "/api/v1/auth/login", body={"username": u, "password": "wrong-password-xyz"})
print("POST /auth/login (bad pw)", r.status, "cache-control=", r.h("cache-control"))
r = http("GET", "/api/v1/auth/me", token=t)
print("GET /auth/me", r.status, "cache-control=", r.h("cache-control"), "vary=", r.h("vary"), "keys=", sorted(r.json()))
r = http("GET", "/api/v1/auth/me")
print("GET /auth/me (no token)", r.status, "cache-control=", r.h("cache-control"))
a = login("h5admin", ADMIN_PW)
uid = me(t)["id"]
r = http("PATCH", f"/api/v1/admin/users/{uid}/role", token=a, body={"role": "customer"})
print("PATCH /admin/users/{id}/role", r.status, "cache-control=", r.h("cache-control"))
r = http("GET", "/api/v1/owner/events", token=a)
print("GET /owner/events", r.status, "cache-control=", r.h("cache-control"))
r = http("POST", "/api/v1/auth/logout", token=t)
print("POST /auth/logout", r.status, "cache-control=", r.h("cache-control"))
r = http("GET", "/api/v1/auth/me", token=t)
print("GET /auth/me (revoked)", r.status, "cache-control=", r.h("cache-control"))
