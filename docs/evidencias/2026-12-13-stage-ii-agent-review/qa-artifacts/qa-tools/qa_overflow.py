import os, json
from playwright.sync_api import sync_playwright, expect
BASE="http://127.0.0.1:5183"; PW=os.environ["DEMO_SEED_PASSWORD"]; OUT=os.environ["QA_OUT"]
JS = """() => { const w = window.innerWidth; const out = [];
  for (const e of document.querySelectorAll('body *')) { const r = e.getBoundingClientRect();
    if (r.right > w + 1 && r.width > 0) { const cs = getComputedStyle(e.parentElement||e);
      out.push({tag: e.tagName, cls: String(e.className).slice(0,40), right: Math.round(r.right), parentOverflowX: cs.overflowX}); } }
  return {scrollWidth: document.documentElement.scrollWidth, innerWidth: w, offenders: out.slice(0, 12)}; }"""
with sync_playwright() as p:
    b = p.chromium.launch()
    for label in ("anonymous-catalog", "customer-catalog"):
        c = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True)
        pg = c.new_page()
        if label == "customer-catalog":
            pg.goto(BASE + "/#workspace"); pg.get_by_label("Usuario", exact=True).fill("demo-jazz"); pg.get_by_label("Contraseña", exact=True).fill(PW)
            pg.get_by_role("button", name="Iniciar sesión").click(); expect(pg.get_by_role("button", name="Cerrar sesión")).to_be_visible(timeout=15000)
        else:
            pg.goto(BASE + "/", wait_until="networkidle")
        pg.get_by_role("navigation", name="Navegación principal").get_by_role("button", name="Explorar", exact=True).click()
        pg.wait_for_timeout(2500)
        print(label, json.dumps(pg.evaluate(JS)))
        pg.screenshot(path=os.path.join(OUT, "qa-browser", f"br16-{label}-390.png"), full_page=False)
        c.close()
    # desktop check of the same page for comparison
    b.close()
