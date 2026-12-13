import os, json
from playwright.sync_api import sync_playwright, expect
BASE="http://127.0.0.1:5183"; PW=os.environ["DEMO_SEED_PASSWORD"]; OUT=os.environ["QA_OUT"]
with sync_playwright() as p:
    b = p.chromium.launch()
    for w, mobile in ((390, True), (800, False), (1000, False)):
        c = b.new_context(viewport={"width": w, "height": 844}, is_mobile=mobile)
        pg = c.new_page()
        pg.goto(BASE + "/#workspace"); pg.get_by_label("Usuario", exact=True).fill("demo-jazz"); pg.get_by_label("Contraseña", exact=True).fill(PW)
        pg.get_by_role("button", name="Iniciar sesión").click(); expect(pg.get_by_role("button", name="Cerrar sesión")).to_be_visible(timeout=15000)
        pg.get_by_role("navigation", name="Navegación principal").get_by_role("button", name="Explorar", exact=True).click()
        expect(pg.locator(".reco-card").first).to_be_visible(timeout=15000)
        m = pg.evaluate("() => ({innerWidth: innerWidth, scrollWidth: document.documentElement.scrollWidth, section: Math.round(document.querySelector('.recommendations-section').getBoundingClientRect().width), list: Math.round(document.querySelector('.reco-list').getBoundingClientRect().width), prefsRight: Math.round(document.querySelector('.prefs-panel').getBoundingClientRect().right), eventGridRight: Math.round(document.querySelector('.event-grid')?.getBoundingClientRect().right || 0)})")
        print(w, "mobile" if mobile else "desktop", json.dumps(m))
        pg.locator(".recommendations-section").scroll_into_view_if_needed()
        pg.screenshot(path=os.path.join(OUT, "qa-browser", f"br16-section-{w}{'-mobile' if mobile else ''}.png"))
        c.close()
    b.close()
