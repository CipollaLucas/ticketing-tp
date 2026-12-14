"""Real Chromium H5 browser UAT (Stage I workspace, Stage II recommendations and event chat), never pointed at Legacy.

Only executable against loopback Vite with H5 isolated Gateway proxy.
Run after the disposable H5 HTTP smoke has passed. Stage II needs the synthetic demo dataset to be
seeded first (`python -m demo.seed`, see docs/ETAPA-II-DEMO-GUIA.md) and DEMO_SEED_PASSWORD in the
environment: the demo customers are read-only here; anything that writes uses a disposable customer.
The event chat runs with the `disabled` provider of the preview overlay: every answer is the fallback.
"""
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from h5_browser_uat_helpers import (
    CHAT_PATH,
    PREFERENCES_PATH,
    RECOMMENDATIONS_PATH,
    RequestLog,
    loopback_base,
    outline_clipped,
    sent_conditional,
)

try:
    BASE = loopback_base(os.environ.get("H5_UAT_BASE", "http://127.0.0.1:5173"))
except ValueError as error:
    raise SystemExit(f"REFUSED: the browser UAT only drives a loopback Vite server ({error})") from None
EVIDENCE = Path(os.environ.get("RUNNER_TEMP", "/tmp")) / "h5-browser"
SESSION_EXPIRED = "Sesión inválida o vencida. Volvé a iniciar sesión."
EVENT_DETAIL_PATH = re.compile(r"^/api/v1/events/[0-9a-f-]{36}$")
# The event chat panel (stage-ii-event-chat task 4.2) and the texts of the `disabled` provider's answer.
CHAT_TOGGLE = "Asistente de eventos"
CHAT_FIELD = "Tu mensaje"
CHAT_MESSAGE = "Busco jazz en vivo"
CHAT_FALLBACK = "No pude preparar una respuesta automática en este momento."
CHAT_DEGRADED = "La respuesta automática no está disponible en este momento."


def login(page, username: str, password: str) -> None:
    page.get_by_label("Usuario", exact=True).fill(username)
    page.get_by_label("Contraseña", exact=True).fill(password)
    page.get_by_role("button", name="Iniciar sesión").click()
    expect(page.get_by_role("button", name="Cerrar sesión")).to_be_visible(timeout=15000)


def sign_out(page) -> None:
    page.get_by_role("button", name="Cerrar sesión").click()
    expect(page.get_by_label("Usuario", exact=True)).to_be_visible(timeout=15000)


def open_catalog(page) -> None:
    page.get_by_role("navigation", name="Navegación principal").get_by_role(
        "button", name="Explorar", exact=True
    ).click()
    expect(page.get_by_role("heading", name="Planes para vos")).to_be_visible(timeout=15000)


def open_workspace(page) -> None:
    page.get_by_role("navigation", name="Navegación principal").get_by_role(
        "button", name="Operar ticketera", exact=True
    ).click()


def login_for_token(page, username: str, password: str) -> str:
    """Log in through the real form and keep the access token the browser received (never printed)."""
    page.get_by_label("Usuario", exact=True).fill(username)
    page.get_by_label("Contraseña", exact=True).fill(password)
    with page.expect_response(
        lambda r: r.url.endswith("/api/v1/auth/login") and r.request.method == "POST"
    ) as response:
        page.get_by_role("button", name="Iniciar sesión").click()
    expect(page.get_by_role("button", name="Cerrar sesión")).to_be_visible(timeout=15000)
    return response.value.json()["access_token"]


def observed_page(context, log: RequestLog, failures: list):
    """A page that records every /api/v1 request it sends and every JavaScript error."""
    page = context.new_page()
    page.on("pageerror", lambda error: failures.append(str(error)))
    page.on("request", lambda request: log.record(request.method, request.url, request.headers))
    return page


def conditional_header(request) -> str:
    """The If-None-Match value the browser really put on the wire ("" if none)."""
    try:
        return request.all_headers().get("if-none-match", "")
    except Exception:  # noqa: BLE001 - a request torn down by an abort has no raw headers
        return ""


def active_card(page) -> int:
    return page.evaluate(
        "() => [...document.querySelectorAll('.reco-card')].indexOf(document.activeElement)"
    )


def card_titles(page) -> list:
    return page.locator(".reco-card strong").all_text_contents()


def seeded_customer(browser, demo_password: str, failures: list) -> None:
    """A seeded customer sees the carousel, drives it by keyboard and revalidates its ETag."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    log = RequestLog()
    page = observed_page(context, log, failures)
    aborted: list = []
    page.on("requestfailed", lambda r: aborted.append(r.url) if RECOMMENDATIONS_PATH in r.url else None)
    answered: list = []
    page.on("response", lambda r: answered.append(r) if RECOMMENDATIONS_PATH in r.url else None)
    recs_requests: list = []
    page.on("request", lambda r: recs_requests.append(r) if r.url.split("?")[0].endswith(RECOMMENDATIONS_PATH) else None)
    page.goto(BASE + "/#workspace", wait_until="domcontentloaded")
    login(page, "demo-jazz", demo_password)
    assert log.count(RECOMMENDATIONS_PATH) == 0, "no recommendations request before the catalog opens"

    open_catalog(page)
    cards = page.locator(".reco-card")
    expect(page.get_by_role("heading", name="Recomendado para vos")).to_be_visible(timeout=15000)
    expect(cards.first).to_be_visible(timeout=15000)
    count = cards.count()
    assert count >= 3, f"expected a carousel of cards, found {count}"
    # Every card shows name, venue, date and a reason.
    parts = cards.evaluate_all(
        """els => els.map(e => ({
          name: e.querySelector('strong')?.textContent.trim() ?? '',
          venue: e.querySelector('span')?.textContent.trim() ?? '',
          date: e.querySelector('time')?.textContent.trim() ?? '',
          iso: e.querySelector('time')?.getAttribute('datetime') ?? '',
          reason: e.querySelector('em')?.textContent.trim() ?? '' }))"""
    )
    for card in parts:
        assert all(card.values()), f"a card lacks name, venue, date or reason: {card}"
        assert re.search(r"Mismo|Parecido|Popular|Empieza|Coincide", card["reason"]), card["reason"]
    first_list = card_titles(page)
    print(f"PASS: demo-jazz sees a carousel of {count} cards, each with name, venue, date and a reason")

    # Mount effects fire once: no refetch loop, whatever the idle time.
    page.wait_for_timeout(3000)
    recs, prefs = log.count(RECOMMENDATIONS_PATH, "GET"), log.count(PREFERENCES_PATH, "GET")
    superseded = len(aborted)
    assert recs - superseded == 1, f"recommendations requests {recs}, aborted {superseded}"
    assert prefs <= 2, f"preferences requests {prefs}"
    page.wait_for_timeout(3000)
    assert log.count(RECOMMENDATIONS_PATH, "GET") == recs, "recommendations refetched while idle"
    assert log.count(PREFERENCES_PATH, "GET") == prefs, "preferences refetched while idle"
    print(
        f"PASS: mount effects: {recs} GET {RECOMMENDATIONS_PATH} sent ({superseded} aborted by the "
        f"StrictMode remount, {recs - superseded} answered) and {prefs} GET {PREFERENCES_PATH}; "
        "both counts stay constant over 6 s idle"
    )

    # Keyboard: arrows, Home/End, no wrap, roving tabindex.
    cards.first.focus()
    assert active_card(page) == 0
    page.keyboard.press("ArrowRight")
    assert active_card(page) == 1, "ArrowRight moves to the next card"
    page.keyboard.press("ArrowDown")
    assert active_card(page) == 2, "ArrowDown moves to the next card"
    page.keyboard.press("ArrowLeft")
    assert active_card(page) == 1, "ArrowLeft moves to the previous card"
    page.keyboard.press("End")
    assert active_card(page) == count - 1, "End jumps to the last card"
    page.keyboard.press("ArrowRight")
    assert active_card(page) == count - 1, "no wrap past the last card"
    page.keyboard.press("Home")
    assert active_card(page) == 0, "Home jumps to the first card"
    page.keyboard.press("ArrowLeft")
    assert active_card(page) == 0, "no wrap before the first card"
    page.keyboard.press("ArrowRight")
    assert active_card(page) == 1
    tabindexes = cards.evaluate_all("els => els.map(e => e.tabIndex)")
    assert tabindexes == [0 if i == 1 else -1 for i in range(count)], tabindexes
    page.keyboard.press("Tab")
    assert active_card(page) == -1, "Tab leaves the carousel in one step"
    page.keyboard.press("Shift+Tab")
    assert active_card(page) == 1, "Shift+Tab comes back to the card that was focused"
    print("PASS: keyboard: arrows move one card, Home/End jump, no wrap, Tab leaves and Shift+Tab returns")

    # Focus ring: is the outline cut off by the scrolling list?
    page.keyboard.press("Home")
    ring = page.evaluate(
        """() => {
          const card = document.querySelector('.reco-card:focus');
          const list = document.querySelector('.reco-list');
          const box = el => { const r = el.getBoundingClientRect();
            return { left: r.left, top: r.top, right: r.right, bottom: r.bottom }; };
          const style = getComputedStyle(card);
          return { card: box(card), list: box(list), overflowX: getComputedStyle(list).overflowX,
            overflowY: getComputedStyle(list).overflowY, outlineStyle: style.outlineStyle,
            width: parseFloat(style.outlineWidth), offset: parseFloat(style.outlineOffset) };
        }"""
    )
    clipped = outline_clipped(ring["card"], ring["list"], ring["width"] + ring["offset"])
    assert ring["outlineStyle"] == "solid" and ring["width"] + ring["offset"] > 0, "no visible focus ring"
    assert all(value == 0 for value in clipped.values()), f"the focus ring is cut off by the list: {clipped}"
    print(
        f"PASS: focus ring {ring['outlineStyle']} {ring['width']}px + offset {ring['offset']}px is not clipped "
        f"by the scrolling list (overflow {ring['overflowX']}/{ring['overflowY']}); px cut per side: {clipped}"
    )
    page.locator(".recommendations-section").screenshot(path=str(EVIDENCE / "carousel.png"))
    zoom = cards.first.bounding_box()
    page.screenshot(
        path=str(EVIDENCE / "carousel-focus-ring.png"),
        clip={"x": max(zoom["x"] - 16, 0), "y": max(zoom["y"] - 16, 0), "width": 280, "height": zoom["height"] + 32},
    )
    (EVIDENCE / "focus-ring.txt").write_text(f"clipped px per side: {clipped}\n", encoding="utf-8")

    # Enter opens the focused event once.
    page.keyboard.press("ArrowRight")
    name = card_titles(page)[1]
    log.clear()
    page.keyboard.press("Enter")
    expect(page.get_by_role("heading", level=1)).to_contain_text(name, timeout=15000)
    page.wait_for_timeout(1500)
    details = [e for e in log.entries if EVENT_DETAIL_PATH.match(e.path)]
    assert len(details) == 1, f"Enter opened the detail {len(details)} times"
    assert page.evaluate("window.location.hash") == "#detail"
    print(f"PASS: Enter opens the focused event's detail once (1 GET of its id; heading '{name}')")

    # Back to the catalog: the carousel mounts again and the browser revalidates its ETag.
    log.clear()
    before = len(recs_requests)
    page.get_by_role("button", name="← Volver al catálogo").click()
    expect(cards.first).to_be_visible(timeout=15000)
    page.wait_for_timeout(1000)
    second_load = recs_requests[before:]
    assert second_load, "the carousel did not request its recommendations again"
    finished = [r for r in answered if r.request in second_load]
    assert finished, "the 2nd load was never answered"
    revalidating = [request for request in second_load if conditional_header(request)]
    reply = finished[-1]
    if aborted:
        # React.StrictMode (the dev server) mounts twice and aborts the first request of every mount;
        # Chromium drops the cache entry when it is aborted while revalidating, so the request that
        # completes is plain. The conditional load is asserted after a preference save instead.
        print(
            f"INFO: ETag revalidation not observable on a remount under the dev server's StrictMode "
            f"({len(second_load)} request(s), {len(revalidating)} with If-None-Match); status {reply.status}"
        )
    else:
        assert revalidating, "the browser did not send If-None-Match on the 2nd load"
        assert conditional_header(revalidating[0]) == reply.headers.get("etag"), "validator differs from the ETag"
        print(
            f"PASS: ETag revalidation: the 2nd load sent If-None-Match equal to the ETag; the page got "
            f"status {reply.status}, cache-control '{reply.headers.get('cache-control')}', vary "
            f"'{reply.headers.get('vary')}'"
        )
    assert card_titles(page) == first_list, "revalidated list differs from the first one"

    # Space (the native click) opens the focused card once too.
    cards.first.focus()
    log.clear()
    page.keyboard.press("Space")
    expect(page.get_by_role("heading", level=1)).to_contain_text(first_list[0], timeout=15000)
    page.wait_for_timeout(1500)
    assert len([e for e in log.entries if EVENT_DETAIL_PATH.match(e.path)]) == 1, "Space opened the detail more than once"
    print("PASS: Space opens the focused event's detail once")

    # A second customer in the same browser must not get the first one's cached list.
    page.get_by_role("button", name="← Volver al catálogo").click()
    open_workspace(page)
    sign_out(page)
    login(page, "demo-escena", demo_password)
    open_catalog(page)
    expect(cards.first).to_be_visible(timeout=15000)
    other = card_titles(page)
    assert other != first_list, "two demo customers got the same recommendations"
    last = log.matching(RECOMMENDATIONS_PATH, "GET")[-1]
    print(
        f"PASS: Vary: Authorization: demo-escena got a different list (first card '{other[0]}' vs "
        f"'{first_list[0]}'); its request sent If-None-Match: {sent_conditional(last)}"
    )
    context.close()


def chat_card_names(page) -> list:
    return page.locator(".chat-log .chat-card strong").all_text_contents()


def chat_panel(browser, demo_password: str, failures: list) -> None:
    """A seeded customer's first catalog view probes the chat route once (an empty JSON body, 422) and
    shows the button; the customer opens the panel by keyboard, sends a message (`disabled` provider),
    sees the degraded notice and the cards, asks for more, closes with Escape, opens a card and logs
    out; the next session probes again."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    log = RequestLog()
    page = observed_page(context, log, failures)
    page.goto(BASE + "/#workspace", wait_until="domcontentloaded")
    login(page, "demo-jazz", demo_password)
    # The panel mounts with the catalog, so the session's probe is sent by its first view.
    with page.expect_response(lambda r: r.url.endswith(CHAT_PATH)) as probed:
        open_catalog(page)
    expect(page.locator(".reco-card").first).to_be_visible(timeout=15000)
    toggle = page.get_by_role("button", name=CHAT_TOGGLE, exact=True)
    panel = page.locator("#chat-panel")
    expect(toggle).to_be_visible()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    expect(panel).to_be_hidden()
    probe = probed.value
    assert probe.request.method == "POST" and probe.request.post_data_json == {}, "the probe must POST {}"
    assert probe.request.headers.get("accept") == "application/json", "the probe must not ask for a stream"
    assert probe.request.headers.get("content-type", "").startswith("application/json"), "probe content type"
    assert probe.request.headers.get("authorization", "").startswith("Bearer "), "the probe has no bearer"
    assert probe.status == 422, f"the probe answered {probe.status}, not 422"
    assert log.count(CHAT_PATH) == 1, f"chat requests before any message: {log.count(CHAT_PATH)}"
    print(
        f"PASS: chat: the first catalog view sent one probe (POST {CHAT_PATH} with {{}}, Accept "
        "application/json, the bearer), got 422 (the route exists), and the button is shown, closed"
    )

    # Keyboard only: Enter on the toggle opens the panel with the focus in the labelled field.
    toggle.focus()
    page.keyboard.press("Enter")
    expect(toggle).to_have_attribute("aria-expanded", "true")
    expect(panel).to_be_visible()
    field = page.get_by_label(CHAT_FIELD, exact=True)
    expect(field).to_be_focused()
    page.keyboard.type(CHAT_MESSAGE)
    with page.expect_request(lambda r: r.url.endswith(CHAT_PATH) and r.method == "POST") as sent, \
            page.expect_response(lambda r: r.url.endswith(CHAT_PATH)) as answered:
        page.keyboard.press("Enter")
    request = sent.value
    assert request.post_data_json == {"message": CHAT_MESSAGE, "history": [], "shown_event_ids": []}, (
        "first chat request body"
    )
    assert request.headers.get("accept") == "text/event-stream", "the panel must ask for a stream"
    assert request.headers.get("authorization", "").startswith("Bearer "), "the chat request has no bearer"
    response = answered.value
    content_type = response.headers.get("content-type", "")
    assert response.status == 200 and content_type.startswith("text/event-stream"), (
        f"chat answered {response.status} {content_type}"
    )
    assert "no-store" in response.headers.get("cache-control", ""), "the chat stream must be no-store"
    assert response.headers.get("x-cache-status", "") != "HIT", "the chat stream came from the Gateway cache"
    expect(field).to_be_focused()

    log_region = page.locator("ol.chat-log")
    expect(log_region).to_have_attribute("role", "log")
    expect(log_region).to_have_attribute("aria-live", "polite")
    expect(log_region.locator(".chat-degraded")).to_have_text(CHAT_DEGRADED, timeout=15000)
    expect(log_region.locator(".chat-text")).to_contain_text(CHAT_FALLBACK)
    cards = log_region.locator(".chat-card")
    expect(cards).to_have_count(3)
    expect(page.locator(".chat-pending")).to_have_count(0)
    parts = cards.evaluate_all(
        """els => els.map(e => ({
          name: e.querySelector('strong')?.textContent.trim() ?? '',
          venue: e.querySelector('span')?.textContent.trim() ?? '',
          date: e.querySelector('time')?.textContent.trim() ?? '' }))"""
    )
    assert all(all(card.values()) for card in parts), f"a chat card lacks name, venue or date: {parts}"
    expect(field).to_have_value("")
    expect(field).to_be_focused()
    first_names = chat_card_names(page)
    print(
        f"PASS: chat: demo-jazz opened the panel with Enter on the toggle (aria-expanded true, focus in "
        f"'{CHAT_FIELD}'), sent '{CHAT_MESSAGE}' with Enter as one POST {CHAT_PATH} (Accept text/event-stream, "
        f"empty history and shown_event_ids), got 200 {content_type} no-store, and sees the fallback answer, "
        f"the degraded notice and {len(parts)} cards in the live log; the focus stayed in the field"
    )
    page.screenshot(path=str(EVIDENCE / "chat-panel.png"))

    # "Ver más" sends the same message with the events of the cards it showed.
    more = page.get_by_role("button", name="Ver más", exact=True)
    expect(more).to_be_visible()
    with page.expect_request(lambda r: r.url.endswith(CHAT_PATH) and r.method == "POST") as again:
        more.click()
    body = again.value.post_data_json
    assert body["message"] == CHAT_MESSAGE and body["history"] == [], "Ver más must re-send the same message"
    shown = body["shown_event_ids"]
    shown_names = [page.request.get(f"{BASE}/api/v1/events/{event_id}").json()["name"] for event_id in shown]
    assert shown_names == first_names, f"shown_event_ids {shown_names} differ from the cards {first_names}"
    expect(cards).to_have_count(6, timeout=15000)
    second_names = chat_card_names(page)[3:]
    assert not set(second_names) & set(first_names), f"Ver más repeated an event: {second_names}"
    expect(field).to_be_focused()
    print(
        f"PASS: chat: Ver más re-sent '{CHAT_MESSAGE}' with the 3 shown cards' events in shown_event_ids "
        f"({', '.join(first_names)}) and got 3 other events ({', '.join(second_names)})"
    )

    # Escape closes the panel and gives the focus back to the toggle.
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    expect(toggle).to_be_focused()
    expect(toggle).to_have_attribute("aria-expanded", "false")
    print("PASS: chat: Escape closed the panel and returned the focus to the toggle (aria-expanded false)")

    # A card opens the existing event detail; the conversation belongs to the session, not the page.
    toggle.click()
    expect(panel).to_be_visible()
    cards.first.click()
    expect(page.get_by_role("heading", level=1)).to_contain_text(first_names[0], timeout=15000)
    page.get_by_role("button", name="← Volver al catálogo").click()
    expect(panel).to_be_visible(timeout=15000)
    expect(cards).to_have_count(6)
    assert log.count(CHAT_PATH) == 3, f"chat requests: {log.count(CHAT_PATH)}"
    print(
        f"PASS: chat: a card opened the detail of '{first_names[0]}'; back in the catalog the panel still "
        "holds the conversation (6 cards); 3 chat requests in all (the session's one probe, not repeated "
        "by the second catalog view, and 2 messages)"
    )

    # Logging out drops the conversation.
    open_workspace(page)
    sign_out(page)
    login(page, "demo-jazz", demo_password)
    open_catalog(page)
    toggle.click()
    expect(panel).to_be_visible()
    expect(page.locator(".chat-log li")).to_have_count(0)
    again_probed = log.matching(CHAT_PATH, "POST")
    assert len(again_probed) == 4 and again_probed[-1].headers.get("accept") == "application/json", (
        "the new session must probe once"
    )
    print(
        "PASS: chat: after logging out and in again the new session probed once more and the panel "
        "starts with an empty conversation"
    )
    context.close()


def save_preferences_flow(browser, password: str, failures: list) -> None:
    """A fresh customer saves a preference: confirmation, PUT body, carousel reload, 500 limit."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    probe = "h5uireco" + datetime.now(UTC).strftime("%H%M%S%f")
    registered = context.request.post(
        BASE + "/api/v1/auth/register",
        data={"username": probe, "password": password, "display_name": "H5 UI recommendations probe"},
    )
    assert registered.status == 201, registered.text()
    log = RequestLog()
    page = observed_page(context, log, failures)
    page.goto(BASE + "/#workspace", wait_until="domcontentloaded")
    login(page, probe, password)
    open_catalog(page)
    cards = page.locator(".reco-card")
    expect(cards.first).to_be_visible(timeout=15000)
    assert "Coincide con tus preferencias" not in " ".join(page.locator(".reco-card em").all_text_contents())
    text = "jazz en vivo con saxo y piano"
    area = page.get_by_label("¿Qué tipo de eventos te gustan?")
    expect(area).to_be_enabled(timeout=15000)
    assert area.input_value() == "", "a new customer has no stored preference"

    over = "x" * 501
    area.fill(over)
    expect(page.get_by_role("button", name="Guardar preferencias")).to_be_disabled()
    expect(page.locator("#prefs-counter")).to_contain_text("501 / 500 · Máximo 500 caracteres")
    area.fill(text)
    expect(page.locator("#prefs-counter")).to_contain_text(f"{len(text)} / 500")
    page.wait_for_timeout(1000)
    before = log.count(RECOMMENDATIONS_PATH, "GET")
    log.clear()
    with page.expect_request(
        lambda r: r.url.endswith(PREFERENCES_PATH) and r.method == "PUT", timeout=15000
    ) as put:
        page.get_by_role("button", name="Guardar preferencias").click()
    assert put.value.post_data_json == {"text": text}, "PUT body"
    expect(page.get_by_text("Preferencias guardadas.")).to_be_visible(timeout=15000)
    expect(page.locator(".reco-card em", has_text="Coincide con tus preferencias").first).to_be_visible(
        timeout=15000
    )
    page.wait_for_timeout(1500)
    assert log.count(PREFERENCES_PATH, "PUT") == 1
    assert log.count(RECOMMENDATIONS_PATH, "GET") == 1, "the save must reload the carousel exactly once"
    assert area.input_value() == text, "the typed text stays in the field"
    page.screenshot(path=str(EVIDENCE / "preferences-saved.png"), full_page=True)
    # Saving the same text again reloads the carousel with the validator of the previous list.
    page.wait_for_timeout(500)
    with page.expect_response(
        lambda r: r.url.split("?")[0].endswith(RECOMMENDATIONS_PATH) and r.request.method == "GET",
        timeout=15000,
    ) as reload:
        page.get_by_role("button", name="Guardar preferencias").click()
    expect(page.get_by_text("Preferencias guardadas.")).to_be_visible(timeout=15000)
    validator = conditional_header(reload.value.request)
    assert validator, "the browser did not send If-None-Match when the carousel reloaded"
    assert validator == reload.value.headers.get("etag"), "validator differs from the ETag"
    print(
        f"PASS: ETag revalidation: the reload after saving the same text sent If-None-Match equal to the "
        f"ETag ({reload.value.headers.get('x-recommendations-cache')} on the server side), the page got "
        f"status {reload.value.status} with the same {len(card_titles(page))} cards"
    )
    print(
        f"PASS: preferences: 501 characters disable saving; saving sends one PUT with the text, shows "
        f"'Preferencias guardadas.', reloads the carousel once (before the save: {before} GET) and a card "
        "now says 'Coincide con tus preferencias'"
    )
    context.close()


def not_a_customer(browser, username: str, password: str, own_heading: str, failures: list) -> None:
    """An owner or an administrator sees no carousel and the browser never asks for one."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    log = RequestLog()
    page = observed_page(context, log, failures)
    page.goto(BASE + "/#workspace", wait_until="domcontentloaded")
    login(page, username, password)
    expect(page.get_by_role("heading", name=own_heading)).to_be_visible()
    open_catalog(page)
    expect(page.get_by_role("heading", name="Planes para vos")).to_be_visible()
    page.wait_for_timeout(2500)
    assert page.locator(".reco-carousel").count() == 0, f"{username} sees the carousel"
    assert page.get_by_role("heading", name="Tus preferencias").count() == 0
    assert page.get_by_role("button", name=CHAT_TOGGLE).count() == 0, f"{username} sees the chat button"
    # Coming back to the workspace keeps the session and lands on the role's own tab.
    open_workspace(page)
    expect(page.get_by_role("heading", name=own_heading)).to_be_visible(timeout=15000)
    page.wait_for_timeout(1000)
    assert log.entries, f"{username}: the request listener recorded nothing"
    assert log.count(RECOMMENDATIONS_PATH) == 0, f"{username}: /me/recommendations was requested"
    assert log.count(PREFERENCES_PATH) == 0, f"{username}: /me/preferences was requested"
    assert log.count(CHAT_PATH) == 0, f"{username}: /me/chat was requested"
    print(
        f"PASS: {username}: no carousel, no preferences panel, no chat button, 0 requests to "
        f"{RECOMMENDATIONS_PATH}, {PREFERENCES_PATH} or {CHAT_PATH} ({len(log.entries)} /api/v1 requests "
        f"in all); back in the workspace it lands on '{own_heading}'"
    )
    context.close()


def session_expiry(browser, password: str, failures: list) -> None:
    """Revoke the session behind the browser's back: both ways of finding out show the banner."""
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    probe = "h5uiexp" + datetime.now(UTC).strftime("%H%M%S%f")
    registered = context.request.post(
        BASE + "/api/v1/auth/register",
        data={"username": probe, "password": password, "display_name": "H5 UI expiry probe"},
    )
    assert registered.status == 201, registered.text()
    log = RequestLog()
    page = observed_page(context, log, failures)
    page.goto(BASE + "/#workspace", wait_until="domcontentloaded")

    def revoke(token: str) -> None:
        headers = {"Authorization": f"Bearer {token}"}
        assert context.request.post(BASE + "/api/v1/auth/logout", headers=headers).ok
        assert context.request.get(BASE + "/api/v1/auth/me", headers=headers).status == 401

    # 1. The catalog is opened with a revoked session: the carousel's first load gets a 401.
    token = login_for_token(page, probe, password)
    revoke(token)
    open_catalog(page)
    expect(page.locator(".notice")).to_contain_text(SESSION_EXPIRED, timeout=15000)
    expect(page.locator(".recommendations-section")).to_have_count(0)
    print("PASS: session expired on the carousel load: the banner shows the expired-session message")
    page.screenshot(path=str(EVIDENCE / "session-expired.png"), full_page=True)

    # 2. The session is revoked while the carousel is on screen and the customer saves a preference.
    open_workspace(page)
    token = login_for_token(page, probe, password)
    open_catalog(page)
    expect(page.locator(".reco-card").first).to_be_visible(timeout=15000)
    revoke(token)
    page.get_by_label("¿Qué tipo de eventos te gustan?").fill("teatro")
    page.get_by_role("button", name="Guardar preferencias").click()
    expect(page.locator(".notice")).to_contain_text(SESSION_EXPIRED, timeout=15000)
    expect(page.locator(".recommendations-section")).to_have_count(0)
    print("PASS: session expired on saving preferences: the banner shows it and the section disappears")

    # 3. The session is revoked while the chat panel is open and the customer sends a message.
    open_workspace(page)
    token = login_for_token(page, probe, password)
    open_catalog(page)
    page.get_by_role("button", name=CHAT_TOGGLE, exact=True).click()
    field = page.get_by_label(CHAT_FIELD, exact=True)
    expect(field).to_be_focused()
    revoke(token)
    field.fill("Busco teatro")
    with page.expect_response(lambda r: r.url.endswith(CHAT_PATH)) as answered:
        page.keyboard.press("Enter")
    assert answered.value.status == 401, f"chat with a revoked session answered {answered.value.status}"
    expect(page.locator(".notice")).to_contain_text(SESSION_EXPIRED, timeout=15000)
    expect(page.locator(".recommendations-section")).to_have_count(0)
    print("PASS: session expired on a chat message (401): the banner shows it and the section disappears")
    context.close()


def main() -> None:
    if os.environ.get("H5_DISPOSABLE_BROWSER_UAT") != "yes":
        raise SystemExit("REFUSED: browser UAT must be explicitly disposable")
    password = os.environ["H3_TEST_PASSWORD"]
    if len(password) < 16:
        raise SystemExit("REFUSED: disposable password too short")
    demo_password = os.environ.get("DEMO_SEED_PASSWORD", "")
    if len(demo_password) < 12:
        raise SystemExit("REFUSED: DEMO_SEED_PASSWORD (12+ characters) is required for the Stage II UAT")
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    name = "H5 React Browser " + datetime.now(UTC).strftime("%Y%m%d%H%M%S")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 900})
        page = context.new_page()
        failures: list[str] = []
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.goto(BASE + "/#workspace", wait_until="domcontentloaded")
        expect(page.get_by_role("heading", name="La ticketera")).to_be_visible()

        # Owner: create a draft, configure a zone and publish.
        login(page, "h3owner", password)
        expect(page.locator(".core-identity")).to_contain_text("event_owner")
        expect(page.get_by_role("heading", name="Crear borrador")).to_be_visible()
        page.get_by_label("Nombre", exact=True).fill(name)
        page.get_by_label("Descripción", exact=True).fill("H5 real Chromium acceptance")
        page.get_by_label("Lugar", exact=True).fill("Disposable Browser Fixture")
        # Starts before every seeded demo event, so it stays on the first page (20) of the workspace list.
        future = datetime.now(UTC) + timedelta(days=1)
        page.get_by_label("Inicio", exact=True).fill(future.strftime("%Y-%m-%dT%H:%M"))
        page.get_by_label("Fin", exact=True).fill(
            (future + timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")
        )
        page.get_by_role("button", name="Crear evento").click()
        expect(page.get_by_text("Borrador creado. Ahora podés configurar su inventario.")).to_be_visible(timeout=15000)
        page.get_by_label("Zona", exact=True).fill("H5 General")
        page.get_by_label("Cupo", exact=True).fill("2")
        page.get_by_label("Precio en ARS", exact=True).fill("15")
        page.get_by_role("button", name="Agregar zona").click()
        expect(page.get_by_text("Zona creada. Ya podés publicar el evento.")).to_be_visible(timeout=15000)
        page.get_by_role("button", name="Publicar evento").click()
        expect(page.get_by_text("Evento publicado y disponible en el catálogo.")).to_be_visible(timeout=20000)
        page.screenshot(path=str(EVIDENCE / "owner-published.png"), full_page=True)
        sign_out(page)

        # Customer: browse published event, buy exactly one and read ticket.
        login(page, "h3customer", password)
        expect(page.locator(".core-identity")).to_contain_text("customer")
        page.get_by_role("button", name="Eventos y compra").click()
        # Distinguish a backend catalog problem from a stale React render. Public Events reads are
        # cached by the Gateway (s-maxage 30 s) and by the browser (max-age 10 s), so a publication
        # becomes visible within about 30 s: poll the Gateway, then let the browser copy expire.
        # (limit=100 is the check below; limit=20 is the page React itself reads.)
        deadline = datetime.now(UTC) + timedelta(seconds=45)
        while True:
            returned = {}
            for query in ("limit=100&offset=0", "limit=20&offset=0"):
                public_catalog = page.request.get(BASE + "/api/v1/events?" + query)
                assert public_catalog.status == 200, (
                    f"Gateway public catalog returned {public_catalog.status}"
                )
                returned[query] = public_catalog.json()["items"]
            catalog_items = returned["limit=100&offset=0"]
            if all(any(item["name"] == name for item in items) for items in returned.values()):
                break
            if datetime.now(UTC) > deadline:
                break
            page.wait_for_timeout(2000)
        assert any(item["name"] == name for item in catalog_items), (
            "Published browser event missing from Gateway public catalog after 45 s; "
            f"status=200, returned={len(catalog_items)} events"
        )
        page.wait_for_timeout(11000)  # let the browser's own 10 s copy of the list expire
        refresh_button = page.get_by_role("button", name="Actualizar catálogo")
        with page.expect_response(
            lambda response: "/api/v1/events?" in response.url
            and response.request.method == "GET",
            timeout=15000,
        ) as refreshed:
            refresh_button.click()
        assert refreshed.value.status == 200, (
            f"React catalog refresh returned {refreshed.value.status}"
        )
        event_select = page.get_by_role("combobox", name="Evento de compra")
        expect(event_select).to_be_visible(timeout=15000)
        target_option = event_select.locator("option", has_text=name)
        try:
            expect(target_option).to_have_count(1, timeout=15000)
        except AssertionError:
            page.screenshot(
                path=str(EVIDENCE / "customer-catalog-failure.png"),
                full_page=True,
            )
            visible_options = event_select.locator("option").all_text_contents()
            raise AssertionError(
                "Gateway returned published event but React did not render it. "
                f"Visible options: {visible_options}; "
                f"UI message: {page.locator('.core-workspace .notice').all_text_contents()}"
            ) from None
        event_select.select_option(label=target_option.inner_text())
        zone_select = page.get_by_role("combobox", name="Zona de compra")
        expect(zone_select).to_be_visible(timeout=15000)
        zone_option = zone_select.locator("option", has_text="H5 General")
        expect(zone_option).to_have_count(1, timeout=15000)
        zone_select.select_option(label=zone_option.inner_text())
        page.get_by_role("button", name="Confirmar compra simulada").click()
        expect(page.get_by_text("Compra simulada confirmada y registrada en PostgreSQL.")).to_be_visible(timeout=20000)
        expect(page.get_by_text("ORDEN CONFIRMADA")).to_be_visible()
        page.get_by_role("button", name="Mis tickets").click()
        expect(page.get_by_role("heading", name="Mis tickets emitidos")).to_be_visible()
        expect(page.locator(".core-ticket").first).to_be_visible(timeout=15000)
        page.screenshot(path=str(EVIDENCE / "customer-ticket.png"), full_page=True)
        sign_out(page)

        # Administrator: change a disposable account's role in the real UI.
        probe_name = "h5uirole" + datetime.now(UTC).strftime("%H%M%S%f")
        registered = context.request.post(
            BASE + "/api/v1/auth/register",
            data={
                "username": probe_name,
                "password": password,
                "display_name": "H5 UI role probe",
            },
        )
        assert registered.status == 201, registered.text()
        probe = registered.json()
        assert probe["role"] == "customer"
        login(page, "h5admin", password)
        expect(page.locator(".core-identity")).to_contain_text("administrator")
        expect(page.get_by_role("heading", name="Asignación de rol")).to_be_visible()
        page.get_by_label("UUID de otro usuario").fill(probe["id"])
        page.get_by_label("Nuevo rol").select_option("event_owner")
        page.get_by_role("button", name="Cambiar rol").click()
        expect(
            page.get_by_text(f"Rol de {probe_name} actualizado a event_owner.")
        ).to_be_visible(timeout=15000)
        page.screenshot(path=str(EVIDENCE / "administrator.png"), full_page=True)
        sign_out(page)
        # The probe itself must now see the new role through Identity.
        probe_login = context.request.post(
            BASE + "/api/v1/auth/login",
            data={"username": probe_name, "password": password},
        )
        assert probe_login.status == 200, probe_login.text()
        probe_me = context.request.get(
            BASE + "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {probe_login.json()['access_token']}"},
        )
        assert probe_me.status == 200, probe_me.text()
        assert probe_me.json()["role"] == "event_owner", probe_me.text()

        context.close()

        # Stage II: the seeded demo customers see the recommendations, owners and administrators do not.
        seeded_customer(browser, demo_password, failures)
        chat_panel(browser, demo_password, failures)
        save_preferences_flow(browser, password, failures)
        not_a_customer(browser, "h3owner", password, "Crear borrador", failures)
        not_a_customer(browser, "h5admin", password, "Asignación de rol", failures)
        session_expiry(browser, password, failures)

        assert not failures, "Browser JavaScript errors: " + "; ".join(failures)
        browser.close()
    print("PASS: Chromium React UI owner, customer and administrator via isolated H5 Gateway")
    print("PASS: draft, zone, publication, simulated purchase and ticket listing without Legacy")
    print("PASS: administrator changed a role in the UI and Identity reports the new role")
    print("PASS: Stage II recommendations carousel and preferences panel in real Chromium, see PASS lines above")
    print("PASS: Stage II event chat panel in real Chromium (disabled provider), see the chat PASS lines above")


if __name__ == "__main__":
    main()
