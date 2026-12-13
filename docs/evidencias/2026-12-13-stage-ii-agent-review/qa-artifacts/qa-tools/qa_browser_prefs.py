"""QA exploratory browser checks (Playwright Chromium) of the carousel and preferences panel.

Real H5 stack behind Vite on 127.0.0.1:5183. Synthetic responses (route.fulfill) are used only where
a state cannot be produced for real, and every such check is labelled SYNTHETIC. Never prints tokens.
"""
import json
import os
import subprocess
import sys
import time

from playwright.sync_api import expect, sync_playwright

BASE = os.environ.get("QA_BASE", "http://127.0.0.1:5183")
PW = os.environ["DEMO_SEED_PASSWORD"]
OUT = os.environ["QA_OUT"]
SHOTS = os.path.join(OUT, "qa-browser")
os.makedirs(SHOTS, exist_ok=True)
RUN = str(int(time.time()))
RECS = "/api/v1/me/recommendations"
PREFS = "/api/v1/me/preferences"
results = []
js_errors = []


def check(cid, scenario, ok, observed):
    results.append({"id": cid, "scenario": scenario, "ok": bool(ok), "observed": observed})
    print(f"{'PASS' if ok else 'FAIL'} [{cid}] {scenario} :: observed={observed}", flush=True)


def new_page(ctx, log):
    page = ctx.new_page()
    page.on("pageerror", lambda e: js_errors.append(str(e)))
    page.on("request", lambda r: log.append((r.method, r.url.split("?")[0].replace(BASE, ""), r.headers.get("if-none-match"))))
    return page


def login(page, user):
    page.goto(BASE + "/#workspace", wait_until="domcontentloaded")
    page.get_by_label("Usuario", exact=True).fill(user)
    page.get_by_label("Contraseña", exact=True).fill(PW)
    page.get_by_role("button", name="Iniciar sesión").click()
    expect(page.get_by_role("button", name="Cerrar sesión")).to_be_visible(timeout=15000)


def open_catalog(page):
    page.get_by_role("navigation", name="Navegación principal").get_by_role("button", name="Explorar", exact=True).click()
    expect(page.get_by_role("heading", name="Planes para vos")).to_be_visible(timeout=15000)


def titles(page):
    return page.locator(".reco-card strong").all_text_contents()


def register(ctx, user):
    r = ctx.request.post(BASE + "/api/v1/auth/register", data={"username": user, "password": PW, "display_name": "QA browser"})
    assert r.status in (201, 409), r.status


def docker(*a):
    return subprocess.run(["docker", *a], capture_output=True, text=True)


with sync_playwright() as p:
    browser = p.chromium.launch()
    # Preferences: long accented text, 501, real 422 (NUL), synthetic 422, XSS-looking text
    c = browser.new_context(viewport={"width": 1440, "height": 900})
    user = f"qa-br-prefs-{RUN}"
    register(c, user)
    clog = []
    pg = new_page(c, clog)
    login(pg, user)
    open_catalog(pg)
    field = pg.get_by_label("¿Qué tipo de eventos te gustan?")
    expect(field).to_be_enabled(timeout=15000)
    text500 = ("Teatro, ópera y música andina: ¡pingüino ñandú café! " * 20)[:500]
    field.fill(text500)
    counter = pg.locator("#prefs-counter").inner_text()
    clog.clear()
    pg.get_by_role("button", name="Guardar preferencias").click()
    expect(pg.locator(".prefs-ok")).to_have_text("Preferencias guardadas.", timeout=15000)
    pg.wait_for_timeout(1000)
    reloads = [l for l in clog if l[1] == RECS]
    pg.reload(wait_until="networkidle")
    pg.wait_for_timeout(3000)
    relogged = pg.get_by_role("button", name="Cerrar sesión").count() == 0
    pg.screenshot(path=os.path.join(SHOTS, "br11-after-reload.png"))
    print("INFO after reload url=", pg.url, "buttons=", pg.get_by_role("button").all_text_contents()[:12], flush=True)
    if relogged:
        pg.get_by_role("navigation", name="Navegación principal").get_by_role("button", name="Operar ticketera", exact=True).click()
        pg.get_by_label("Usuario", exact=True).fill(user)
        pg.get_by_label("Contraseña", exact=True).fill(PW)
        pg.get_by_role("button", name="Iniciar sesión").click()
        expect(pg.get_by_role("button", name="Cerrar sesión")).to_be_visible(timeout=15000)
    open_catalog(pg)
    print(f"INFO session after a page reload: {'lost, logged in again' if relogged else 'kept'}", flush=True)
    expect(field).to_be_enabled(timeout=15000)
    expect(field).to_have_value(text500, timeout=15000)
    check("BR-11", "500 accented characters: counter 500 / 500, save confirmed, carousel reloaded, text read back identical after a page reload",
          counter.startswith("500 / 500") and len(reloads) >= 1, f"counter={counter!r} recs_reloads_after_save={len(reloads)}")
    field.fill(text500 + "é")
    btn = pg.get_by_role("button", name="Guardar preferencias")
    check("BR-11b", "501 characters: counter flags the maximum and saving is disabled",
          btn.is_disabled() and "Máximo 500" in pg.locator("#prefs-counter").inner_text(), f"disabled={btn.is_disabled()} counter={pg.locator('#prefs-counter').inner_text()!r}")
    field.fill("🎷" * 300)
    check("BR-11c", "Astral characters counted as code points (300 emoji -> 300 / 500, saving enabled)",
          pg.locator("#prefs-counter").inner_text().startswith("300 / 500") and not btn.is_disabled(), pg.locator("#prefs-counter").inner_text())
    bad = "jazz\u0000blues"
    field.fill(bad)
    pg.get_by_role("button", name="Guardar preferencias").click()
    err = pg.locator(".prefs-error[role=alert]")
    expect(err).to_be_visible(timeout=15000)
    check("BR-12", "REAL server 422 (NUL character): error shown, typed text kept, no success claimed",
          "No se guardaron" in err.inner_text() and field.input_value() == bad and pg.locator(".prefs-ok").count() == 0,
          f"error={err.inner_text()!r} text_kept={field.input_value() == bad} success_shown={pg.locator('.prefs-ok').count()}")
    pg.screenshot(path=os.path.join(SHOTS, "br12-real-422.png"))
    c.route("**" + PREFS, lambda route: route.fulfill(status=422, content_type="application/json", body=json.dumps({"detail": "Preferences must be at most 500 characters"})) if route.request.method == "PUT" else route.continue_())
    field.fill("stand-up comedy and theatre")
    pg.get_by_role("button", name="Guardar preferencias").click()
    expect(err).to_be_visible(timeout=15000)
    check("BR-13", "SYNTHETIC 422 on save: shows the error, keeps the text, does not claim success",
          field.input_value() == "stand-up comedy and theatre" and pg.locator(".prefs-ok").count() == 0 and "500" in err.inner_text(),
          f"error={err.inner_text()!r}")
    c.unroute("**" + PREFS)
    xss = "<img src=x onerror=window.__qa_xss=1><script>window.__qa_xss=2</script>"
    field.fill(xss)
    pg.get_by_role("button", name="Guardar preferencias").click()
    expect(pg.locator(".prefs-ok")).to_be_visible(timeout=15000)
    pg.wait_for_timeout(1500)
    flag = pg.evaluate("() => window.__qa_xss === undefined")
    check("BR-14", "HTML-looking preference text is saved and shown as text; nothing executes", flag and field.input_value() == xss,
          f"no_execution={flag}")
    field.fill("stand-up comedy and theatre")
    clog.clear()
    pg.get_by_role("button", name="Guardar preferencias").click()
    expect(pg.locator(".prefs-ok")).to_be_visible(timeout=15000)
    pg.wait_for_timeout(1500)
    rel = [l for l in clog if l[1] == RECS]
    check("BR-17", "Spec example: 'stand-up comedy and theatre' saved -> confirmation and the carousel reloads",
          len(rel) >= 1, f"recs_requests_after_save={len(rel)}")
    pg.screenshot(path=os.path.join(SHOTS, "br17-saved-and-reloaded.png"))
    c.close()
    browser.close()

check("BR-JS", "No uncaught JavaScript errors during the exploratory session", not js_errors, f"{js_errors[:3]}")
failed = [r for r in results if not r["ok"]]
print(f"SUMMARY: {len(results) - len(failed)}/{len(results)} PASS, {len(failed)} FAIL", flush=True)
json.dump(results, open(os.path.join(OUT, f"qa_browser-{RUN}.json"), "w"), indent=1, ensure_ascii=False)
sys.exit(1 if failed else 0)
