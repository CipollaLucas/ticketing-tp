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
    print(f"browser: chromium {browser.version}", flush=True)

    # BR-1 real API order, BR-5 degraded notice, BR-3 keyboard
    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
    log = []
    page = new_page(ctx, log)
    login(page, "demo-jazz")
    with page.expect_response(lambda r: r.url.split("?")[0].endswith(RECS) and r.status == 200) as resp:
        open_catalog(page)
    api = resp.value.json()
    expect(page.locator(".reco-card").first).to_be_visible(timeout=15000)
    shown = titles(page)
    names = [i["event"]["name"] for i in api["items"]]
    check("BR-1", "Carousel shows the API's items in the API's order (real response)", shown == names,
          f"cards={len(shown)} api_items={len(names)} equal_order={shown == names}")
    parts = page.locator(".reco-card").evaluate_all("els => els.map(e => [!!e.querySelector('strong')?.textContent, !!e.querySelector('span')?.textContent, !!e.querySelector('time')?.getAttribute('datetime'), !!e.querySelector('em')?.textContent])")
    check("BR-1b", "Every card shows name, venue, start date and its first reason", all(all(x) for x in parts), f"{len(parts)} cards")
    notice = page.locator(".reco-notice")
    check("BR-5", "Degraded response (no model): items shown with a brief notice that some signals are unavailable",
          api["degraded"] is True and notice.count() == 1 and "no están disponibles" in notice.inner_text() and len(shown) > 0,
          f"degraded={api['degraded']} notice={notice.inner_text() if notice.count() else None!r}")
    page.screenshot(path=os.path.join(SHOTS, "br1-carousel-degraded.png"))
    cards = page.locator(".reco-card")
    cards.nth(0).focus()
    page.keyboard.press("ArrowRight")
    page.keyboard.press("ArrowRight")
    idx = page.evaluate("() => [...document.querySelectorAll('.reco-card')].indexOf(document.activeElement)")
    page.keyboard.press("ArrowLeft")
    idx2 = page.evaluate("() => [...document.querySelectorAll('.reco-card')].indexOf(document.activeElement)")
    target = shown[idx2]
    log.clear()
    page.keyboard.press("Enter")
    expect(page.get_by_role("heading", level=1)).to_contain_text(target[:20], timeout=15000)
    detail_gets = [l for l in log if l[0] == "GET" and l[1].startswith("/api/v1/events/") and l[1].count("/") == 4]
    check("BR-3", "Keyboard: ArrowRight x2 -> card 3, ArrowLeft -> card 2, Enter opens that event's detail (1 detail GET)",
          idx == 2 and idx2 == 1 and len(detail_gets) == 1, f"after_right_right={idx} after_left={idx2} detail_gets={len(detail_gets)} opened={target!r}")
    page.screenshot(path=os.path.join(SHOTS, "br3-enter-opens-detail.png"))
    # mobile viewport (visual)
    m = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
    mlog = []
    mp = new_page(m, mlog)
    login(mp, "demo-jazz")
    open_catalog(mp)
    expect(mp.locator(".reco-card").first).to_be_visible(timeout=15000)
    overflow = mp.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 1")
    check("BR-16", "Mobile 390px: the carousel scrolls inside its list and the page has no horizontal overflow", not overflow,
          f"page_horizontal_overflow={overflow}")
    mp.locator(".recommendations-section").screenshot(path=os.path.join(SHOTS, "br16-mobile-carousel.png"))
    m.close()

    # BR-4 anonymous visitor
    a = browser.new_context()
    alog = []
    ap = new_page(a, alog)
    ap.goto(BASE + "/", wait_until="networkidle")
    try:
        open_catalog(ap)
    except Exception:
        pass
    ap.wait_for_timeout(2000)
    calls = [l for l in alog if l[1] in (RECS, PREFS)]
    check("BR-4", "Anonymous visitor: no carousel and the recommendations API is not called",
          ap.locator(".reco-carousel").count() == 0 and not calls, f"carousel={ap.locator('.reco-carousel').count()} calls={len(calls)}")
    a.close()

    # SYNTHETIC states on a fresh customer
    def synthetic(label, status, body, prefs_status=None):
        c = browser.new_context(viewport={"width": 1440, "height": 900})
        user = f"qa-br-{label}-{RUN}"
        register(c, user)
        clog = []
        pg = new_page(c, clog)
        c.route("**" + RECS + "*", lambda route: route.fulfill(status=status, content_type="application/json", body=json.dumps(body)))
        if prefs_status:
            c.route("**" + PREFS, lambda route: route.fulfill(status=prefs_status, content_type="application/json", body=json.dumps({"detail": "x"})))
        login(pg, user)
        open_catalog(pg)
        pg.wait_for_timeout(1500)
        return c, pg

    five = list(reversed(api["items"][:5]))
    c, pg = synthetic("five", 200, {"items": five, "strategy": "hybrid", "degraded": False, "signals": {"semantic": "ok", "lexical": "ok", "history": "ok", "popularity": "ok", "preferences": "ok"}, "generated_at": "2026-12-13T00:00:00Z"})
    t = titles(pg)
    check("BR-2", "SYNTHETIC: API returns five items (reversed real items) -> five cards in exactly that order, no degraded notice",
          t == [i["event"]["name"] for i in five] and pg.locator(".reco-notice").count() == 0, f"cards={len(t)} order_ok={t == [i['event']['name'] for i in five]}")
    c.close()
    for st in (404, 503):
        c, pg = synthetic(f"s{st}", st, {"detail": "Not found" if st == 404 else "Route not available in independent services"}, prefs_status=st)
        grid = pg.locator(".event-card").count()
        check(f"BR-6-{st}", f"SYNTHETIC: recommendations and preferences answer {st} -> section hidden, catalog keeps working",
              pg.locator(".reco-carousel").count() == 0 and pg.locator(".prefs-panel").count() == 0 and grid > 0,
              f"carousel={pg.locator('.reco-carousel').count()} prefs_panel={pg.locator('.prefs-panel').count()} catalog_cards={grid}")
        pg.screenshot(path=os.path.join(SHOTS, f"br6-hidden-{st}.png"))
        c.close()
    c, pg = synthetic("empty", 200, {"items": [], "strategy": "popularity", "degraded": False, "signals": {"semantic": "ok", "lexical": "ok", "history": "ok", "popularity": "ok", "preferences": "ok"}, "generated_at": "2026-12-13T00:00:00Z"})
    st = pg.locator(".reco-state")
    check("BR-9", "SYNTHETIC: empty list -> the empty state message (not an error, not hidden)",
          st.count() == 1 and "Todavía no tenemos recomendaciones" in st.inner_text(), f"{st.inner_text() if st.count() else None!r}")
    c.close()
    c, pg = synthetic("err500", 500, {"detail": "boom"}, prefs_status=500)
    cs = pg.locator(".reco-carousel .reco-state").inner_text() if pg.locator(".reco-carousel .reco-state").count() else None
    ps = pg.locator(".prefs-status").inner_text() if pg.locator(".prefs-status").count() else None
    check("BR-15", "SYNTHETIC: 500 on load -> carousel error state with retry; preferences panel load error is not reported as a failed save",
          cs is not None and "Reintentar" in (cs or "") and (ps is None or "No se guardaron" not in ps),
          f"carousel={cs!r} preferences_status={ps!r}")
    pg.screenshot(path=os.path.join(SHOTS, "br15-load-error-500.png"))
    c.close()

    # BR-8 REAL outage of Recommendations
    c = browser.new_context(viewport={"width": 1440, "height": 900})
    user = f"qa-br-out-{RUN}"
    register(c, user)
    clog = []
    pg = new_page(c, clog)
    login(pg, user)
    statuses = []
    pg.on("response", lambda r: statuses.append((r.url.split("?")[0].replace(BASE, ""), r.status)) if (RECS in r.url or PREFS in r.url) else None)
    docker("stop", "h5-gateway-uat-h5-recommendations-1")
    try:
        open_catalog(pg)
        pg.wait_for_timeout(6000)
        cs = pg.locator(".reco-carousel .reco-state").inner_text() if pg.locator(".reco-carousel .reco-state").count() else None
        ps = pg.locator(".prefs-status").inner_text() if pg.locator(".prefs-status").count() else None
        grid = pg.locator(".event-card").count()
        check("BR-8", "REAL: Recommendations container stopped -> catalog keeps working; carousel hidden (404/503) or an error with retry",
              grid > 0 and (pg.locator(".reco-carousel").count() == 0 or "Reintentar" in (cs or "")),
              f"gateway_statuses={sorted(set(statuses))} carousel={cs!r} preferences_status={ps!r} catalog_cards={grid}")
        pg.screenshot(path=os.path.join(SHOTS, "br8-real-recommendations-down.png"), full_page=False)
    finally:
        docker("start", "h5-gateway-uat-h5-recommendations-1")
        for _ in range(60):
            if docker("inspect", "-f", "{{.State.Health.Status}}", "h5-gateway-uat-h5-recommendations-1").stdout.strip() == "healthy":
                break
            time.sleep(1)
    c.close()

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
    if pg.get_by_role("button", name="Cerrar sesión").count() == 0:
        login(pg, user)
    open_catalog(pg)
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
