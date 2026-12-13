"""Tests af højrekliksmenuen og systemcenteret i browseren.

Den statiske test kører altid. Browsertesten kræver Playwright og en Chromium-browser;
mangler de, springes den over (den er ikke nødvendig for at køre prototypen).
"""

import os
import socket
import threading
import time
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parent.parent / "static"


def test_context_menu_is_wired_up_statically():
    js = (STATIC / "system-center.js").read_text(encoding="utf-8")
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert 'addEventListener("contextmenu"' in js
    assert "e.preventDefault(); // Ingen browser-standardmenu" in js
    assert "Åbn systemcenter" in js
    assert 'id="scMenu"' in html and 'role="menu"' in html
    assert 'id="scModal"' in html and 'role="dialog"' in html
    # systemcenteret skal indlæses efter dashboardet og holdes i sin egen fil
    assert html.index("/static/app.js") < html.index("/static/system-center.js")
    # Værelsesskemaet på Status-fanen
    for name in ["function schematic", "function modeChart", "Booking status", "Værelse status"]:
        assert name in js


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server_url():
    uvicorn = pytest.importorskip("uvicorn")
    from app.main import app

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="module")
def page(server_url):
    sync_api = pytest.importorskip("playwright.sync_api")
    try:
        pw = sync_api.sync_playwright().start()
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"Playwright kunne ikke starte: {exc}")
    browser = None
    # Playwrights egen browser først, ellers en installeret Chrome/Chromium.
    candidates = [None, os.environ.get("CHROME_PATH"), "/usr/bin/google-chrome",
                  "/usr/bin/chromium", "/opt/pw-browsers/chromium",
                  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]
    for path in candidates:
        if path is not None and not Path(path).exists():
            continue
        try:
            browser = pw.chromium.launch(executable_path=path) if path else pw.chromium.launch()
            break
        except Exception:
            continue
    if browser is None:  # pragma: no cover - ingen browser installeret
        pw.stop()
        pytest.skip("Ingen Chromium-browser fundet")
    pg = browser.new_page()
    pg.goto(server_url)
    pg.wait_for_selector("#floors [data-room='101']")
    yield pg
    browser.close()
    pw.stop()


def test_right_click_shows_custom_menu_and_opens_system_center(page):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    page.click("#floors [data-room='101']", button="right")
    menu = page.locator("#scMenu")
    menu.wait_for(state="visible")
    assert "Værelse 101" in menu.inner_text()
    assert "Åbn systemcenter" in menu.inner_text()

    page.click("#scMenu [data-sc-action='open']")
    page.wait_for_selector("#scModal:not(.hidden) #scTitle")
    assert "Værelse 101" in page.inner_text("#scTitle")
    assert page.locator("#scMenu").is_hidden()

    page.keyboard.press("Escape")
    page.wait_for_selector("#scModal.hidden", state="attached")
    assert errors == []


def test_keyboard_opens_system_center(page):
    page.focus("#floors [data-room='102']")
    page.keyboard.press("s")
    page.wait_for_selector("#scModal:not(.hidden) #scTitle")
    assert "Værelse 102" in page.inner_text("#scTitle")
    page.keyboard.press("Escape")


def test_status_tab_shows_room_schematic(page):
    page.click("#floors [data-room='101']", button="right")
    page.click("#scMenu [data-sc-action='open']")
    page.wait_for_selector("#scModal:not(.hidden) .sc-schematic")
    text = page.inner_text("#scModal .sc-panel")
    for label in ["Rum nr.", "Booking status", "Værelse status", "Temperaturregulering værelse",
                  "Temperaturregulering badeværelse"]:
        assert label in text
    svg = page.inner_html("#scModal .sc-schematic")
    for label in ["Indblæsning", "Ventilator trin", "Setpunktsstiller", "Badeværelse", "Gulvvarme", "Vindue"]:
        assert label in svg
    page.keyboard.press("Escape")


def test_rooms_are_shown_even_if_event_log_fails(page, server_url):
    """Regression: fejler /api/events (fx en server, der ikke er genstartet, eller et ugyldigt
    gemt filter), skal værelserne stadig vises, og fejlen skal stå i logpanelet."""
    for status, saved_filter in ((404, None), (422, '{"etage": "abc"}')):
        pg = page.context.browser.new_page()
        if saved_filter:
            pg.add_init_script(f"localStorage.setItem('eventFilters', '{saved_filter}')")
        else:
            pg.route("**/api/events?*", lambda route: route.fulfill(status=404, body="{}"))
        pg.goto(server_url)
        pg.wait_for_selector("#floors [data-room='101']")
        assert pg.locator("#floors .room").count() > 100
        if status == 404:
            pg.wait_for_selector("#eventLog .fail")
            assert "start den igen" in pg.inner_text("#eventLog")
        else:  # Det ugyldige filter nulstilles, og loggen virker igen
            pg.wait_for_function("localStorage.getItem('eventFilters') === '{}'")
            pg.wait_for_selector("#eventLog .ev, #eventLog .muted")
        pg.close()


def test_dashboard_scripts_are_versioned_against_stale_cache():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert '/static/app.js?v=' in html and '/static/system-center.js?v=' in html
