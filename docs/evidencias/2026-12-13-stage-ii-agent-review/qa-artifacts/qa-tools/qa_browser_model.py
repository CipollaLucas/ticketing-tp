import os
from playwright.sync_api import sync_playwright, expect
BASE="http://127.0.0.1:5183"; PW=os.environ["DEMO_SEED_PASSWORD"]; OUT=os.environ["QA_OUT"]
with sync_playwright() as p:
    b = p.chromium.launch(); c = b.new_context(viewport={"width": 1440, "height": 900}); pg = c.new_page()
    errs = []; pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(BASE + "/#workspace"); pg.get_by_label("Usuario", exact=True).fill("demo-jazz"); pg.get_by_label("Contraseña", exact=True).fill(PW)
    pg.get_by_role("button", name="Iniciar sesión").click(); expect(pg.get_by_role("button", name="Cerrar sesión")).to_be_visible(timeout=15000)
    with pg.expect_response(lambda r: r.url.split("?")[0].endswith("/api/v1/me/recommendations") and r.status == 200) as resp:
        pg.get_by_role("navigation", name="Navegación principal").get_by_role("button", name="Explorar", exact=True).click()
    api = resp.value.json()
    expect(pg.locator(".reco-card").first).to_be_visible(timeout=15000)
    names = pg.locator(".reco-card strong").all_text_contents()
    ok = api["degraded"] is False and pg.locator(".reco-notice").count() == 0 and names == [i["event"]["name"] for i in api["items"]] and not errs
    print(("PASS" if ok else "FAIL") + f" [BR-M1] Model on: non-degraded list, no degraded notice, cards in API order :: degraded={api['degraded']} semantic={api['signals']['semantic']} notice={pg.locator('.reco-notice').count()} cards={len(names)} js_errors={len(errs)}")
    pg.locator(".recommendations-section").screenshot(path=os.path.join(OUT, "qa-browser", "brm1-carousel-model-on.png"))
    b.close()
