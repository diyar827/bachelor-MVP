"""Tests af den fælles hændelseslog (app/events.py): at alle kategorier logges, at
styringen kun logges ved skift, "kræver tekniker"-sager, filtrene på /api/events,
CSV-eksporten og at loggen ikke drukner i støj. Alt er simuleret."""

import csv
import io
import logging
import time
from datetime import datetime

import pytest

from app import hotel as hotel_module
from app.events import CATEGORIES, TECHNICIAN, EventLog
from app.hotel import Hotel, hotel as shared_hotel
from app.notifier import EmailNotifier, EmailSettings
from app.room_settings import RoomSettingsUpdate

ROOMS = ["101", "102", "201"]


def new_hotel():
    h = Hotel(ROOMS, season="vinter")
    for _ in range(3):
        h.step()
    return h


def make_warm(room, above=3.0):
    """Gør værelset varmt uden et pludseligt spring (ellers giver det manual_review)."""
    room.true_temp = room.target + above
    room.history = [room.true_temp] * len(room.history)


def of(h, kategori=None, vaerelse=None, alvorlighed=None):
    return h.events.query(kategori=kategori, vaerelse=vaerelse, alvorlighed=alvorlighed)


def fake_notifier(fail=False):
    sent = []

    def sender(settings, message):
        if fail:
            raise ConnectionError("SMTP-serveren svarer ikke")
        sent.append(message)

    settings = EmailSettings(
        host="smtp.example.com", port=587, user="a@example.com", password="x",
        sender="a@example.com", recipients=["tekniker@example.com"], max_per_minute=10,
    )
    return EmailNotifier(settings, sender=sender), sent


def wait_until(condition, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False


# --- 1) Hver kategori bliver logget, når den sker --------------------------------------

def test_every_category_is_logged(monkeypatch):
    mail, _ = fake_notifier()
    monkeypatch.setattr(hotel_module, "notifier", mail)
    h = new_hotel()
    assert of(h, "system")                                  # nulstilling ved start
    make_warm(h.rooms["102"])
    h.step()                                                # styring: skifter til køling
    assert of(h, "styring", "102")

    h.set_window("101", True)                               # vindue
    h.step()                                                # agent (R1)
    h.start_room_scenario("102", "hvac_failure")            # scenarie
    h.stop_room_scenario("102")
    h.start_weather("cold_snap")                            # vejr
    h.update_settings("201", RoomSettingsUpdate(hysteresis=1.5))  # indstillinger
    h.set_window_sensor_fault("201", True)                  # sensor
    h.step()                                                # R4 → alarm + kræver tekniker
    alert = next(a for a in h.alerts if a.room == "201")
    h.acknowledge(alert.id, af="Test-tekniker")             # alarm kvitteret → tekniker
    h.set_decision_model("decision_tree")                   # system: modelskift
    h.agent.stop(h)                                         # system: agent stoppet
    h.agent.start(h)                                        # system: agent startet
    assert wait_until(lambda: of(h, "mail"))                # mail sendt (asynkront)

    seen = {e.kategori for e in h.events.query()}
    assert seen == set(CATEGORIES), set(CATEGORIES) - seen


def test_messages_are_full_sentences_with_reason_and_result():
    h = new_hotel()
    room = h.rooms["101"]
    room.true_temp = room.reading = 19.0
    room.history[-1] = 19.0
    room.action = "maintain"
    h._log_control_change(room, "heat", 21.5, 1.5, "Værelset er 2.5 °C under den anbefalede temperatur.")
    event = of(h, "styring", "101")[0]
    assert event.haendelse == "Værelse 101 varmes op: 19,0 °C er under anbefalet 21,5 °C (regelbaseret styring)."
    assert event.aarsag and event.resultat.startswith("Anlægget varmer")
    assert event.kilde == "regelbaseret styring" and event.etage == 1


def test_window_settings_and_scenarios_have_clear_text():
    h = new_hotel()
    h.set_window("101", True)
    h.set_window("101", True)  # Ingen ændring → ingen ny hændelse
    windows = of(h, "vindue", "101")
    assert len(windows) == 1
    assert windows[0].haendelse == "Vinduet i værelse 101 er åbnet (manuelt i dashboardet)."

    h.update_settings("102", RoomSettingsUpdate(hysteresis=1.5, cooling_enabled=False))
    change = of(h, "indstillinger", "102")[0]
    assert "Hysterese fra 1,0 °C til 1,5 °C" in change.haendelse
    assert "Køling slået fra" in change.haendelse
    assert change.kilde == "tekniker"

    h.start_room_scenario("102", "sensor_fault")
    h.stop_room_scenario("102")
    texts = [e.haendelse for e in of(h, "scenarie", "102")]
    assert texts == [
        'Scenariet "Sensorfejl" på værelse 102 er stoppet manuelt.',
        'Scenariet "Sensorfejl" er startet på værelse 102.',
    ]


def test_weather_start_and_end_are_logged():
    h = new_hotel()
    h.start_weather("heatwave")
    h.weather_ticks_left = 1
    h.step()
    texts = [e.haendelse for e in of(h, "vejr")]
    assert texts == ["Vejrscenariet Hedebølge er slut.", "Vejrscenariet Hedebølge er startet for hele hotellet."]
    assert all(e.vaerelse == "-" for e in of(h, "vejr"))


def test_mail_sent_and_failed_are_logged(monkeypatch):
    for fail, expected in ((False, "er sendt"), (True, "blev ikke sendt")):
        mail, _ = fake_notifier(fail=fail)
        monkeypatch.setattr(hotel_module, "notifier", mail)
        h = new_hotel()
        h.raise_alert(h.rooms["101"], "very_cold", "Værelset er meget koldt (15.0 °C).")
        assert wait_until(lambda: of(h, "mail"))
        event = of(h, "mail")[0]
        assert expected in event.haendelse
        if fail:
            assert event.alvorlighed == "advarsel" and "SMTP-serveren svarer ikke" in event.aarsag


def test_agent_log_writes_to_shared_log_and_keeps_old_api(client):
    h = new_hotel()
    h.set_window("101", True)
    h.step()
    agent_event = of(h, "agent", "101")[0]
    assert agent_event.regel == "R1" and agent_event.kilde == "agent (regel R1)"
    assert agent_event.alvorlighed == "handling"
    assert "verificeret" in agent_event.resultat
    # Det gamle agent-API og agent_last virker stadig
    assert h.agent.events_for("101")[0]["rule"] == "R1"
    assert h.rooms["101"].agent_last["rule"] == "R1"
    assert client.get("/api/agent/events").status_code == 200


def test_python_logger_writes_the_same_event(caplog):
    h = new_hotel()
    with caplog.at_level(logging.INFO, logger="hotel_temperature"):
        h.set_window("102", True)
    assert any("Vinduet i værelse 102 er åbnet" in r.getMessage() and "VINDUE/info" in r.getMessage()
               for r in caplog.records)


# --- 2) Styring: et skift logges én gang, ikke ved hvert tick ---------------------------

def test_heat_to_cool_switch_is_logged_once():
    h = new_hotel()
    room = h.rooms["101"]
    room.action = "heat"
    make_warm(room)  # Varmt værelse → styringen skifter til køling
    h.step()
    assert room.action == "cool"
    for _ in range(4):
        make_warm(room)  # Bliv ved med at være varm
        h.step()
        assert room.action == "cool"
    cool_events = [e for e in of(h, "styring", "101") if "køles ned" in e.haendelse]
    assert len(cool_events) == 1
    assert "Før: anlægget varmer" in cool_events[0].resultat


def test_control_events_match_actual_action_changes():
    h = Hotel(ROOMS, season="vinter")
    changes = 0
    for _ in range(36):
        before = {n: r.action for n, r in h.rooms.items()}
        h.step()
        changes += sum(1 for n, r in h.rooms.items() if r.action != before[n])
    assert len(of(h, "styring")) == changes


# --- 3) Kræver tekniker ---------------------------------------------------------------

def test_manual_review_creates_case_and_acknowledge_resolves_it():
    h = new_hotel()
    h.start_room_scenario("101", "sensor_fault")  # +9 °C spring → manual_review
    h.step()
    room = h.rooms["101"]
    assert room.locked
    cases = h.events.open_for_room("101")
    assert len(cases) == 1
    case = cases[0]
    assert case.alvorlighed == TECHNICIAN and case.status == "åben"
    assert "manuel kontrol" in case.haendelse
    assert case.aarsag and case.forsoegt and "temperatursensoren i værelse 101" in case.forslag
    for _ in range(2):
        h.step()  # Stadig låst: ingen nye sager for det samme problem
    assert len(h.events.open_for_room("101")) == 1

    for alert in [a for a in h.alerts if a.room == "101"]:
        h.acknowledge(alert.id, af="Test-tekniker")
    assert case.status == "løst" and case.loest_af == "Test-tekniker"
    assert not h.events.open_for_room("101")
    solved = of(h, "tekniker", "101")[0]
    assert f"Sagen #{case.id}" in solved.haendelse and solved.kilde == "tekniker"
    ack = of(h, "alarm", "101")[0]
    assert "kvitteret af Test-tekniker" in ack.haendelse


def test_r4_invalid_window_sensor_creates_case():
    h = new_hotel()
    h.set_window_sensor_fault("102", True)
    h.step()
    cases = h.events.open_for_room("102")
    assert len(cases) == 1
    case = cases[0]
    assert case.kategori == "agent" and case.regel == "R4"
    assert case.forslag.startswith("Kontrollér vinduessensoren i værelse 102")
    assert "manuel kontrol" in case.forsoegt
    alert = next(a for a in h.alerts if a.room == "102")
    h.acknowledge(alert.id)
    assert case.status == "løst" and h.events.open_count == 0


def test_unverified_agent_action_becomes_case(monkeypatch):
    h = new_hotel()
    room = h.rooms["101"]
    monkeypatch.setattr(h, "pause_hvac", lambda number, state="paused_window_open": None)  # Kommandoen "virker ikke"
    h.set_window("101", True)
    h.step()
    case = h.events.open_for_room("101")[0]
    assert case.resultat.startswith("FEJL") and case.alvorlighed == TECHNICIAN
    assert "Kontrollér anlægget i værelse 101" in case.forslag
    assert room.agent_last["result"].startswith("FEJL")


def test_mark_as_handled_resolves_and_logs(client):
    shared_hotel.events.reset()
    case = shared_hotel.events.add("agent", TECHNICIAN, "Test-sag.", vaerelse="101", forslag="Gør noget.")
    normal = shared_hotel.events.add("system", "info", "Ikke en sag.")
    assert client.get("/api/state").json()["technician"]["open_count"] == 1

    response = client.post(f"/api/events/{case.id}/resolve", json={"af": "Kim", "note": "Sensor skiftet"})
    assert response.status_code == 200
    assert response.json()["status"] == "løst" and response.json()["loest_af"] == "Kim"
    assert client.get("/api/state").json()["technician"]["open_count"] == 0
    logged = client.get("/api/events", params={"kategori": "tekniker"}).json()["haendelser"][0]
    assert "markeret som håndteret (Sensor skiftet) af Kim" in logged["haendelse"]

    assert client.post(f"/api/events/{case.id}/resolve", json={}).status_code == 409  # allerede løst
    assert client.post(f"/api/events/{normal.id}/resolve", json={}).status_code == 409
    assert client.post("/api/events/999999/resolve", json={}).status_code == 404


# --- 4) Filtre på /api/events -----------------------------------------------------------

@pytest.fixture
def seeded(client):
    """Fast, kendt indhold i den delte log, så filtrene kan testes præcist."""
    log = shared_hotel.events
    log.reset()
    t = lambda h: datetime(2026, 12, 8, h, 0)  # noqa: E731
    log.add("styring", "handling", "Værelse 101 varmes op.", vaerelse="101", etage=1, sim_time=t(6),
            kilde="regelbaseret styring")
    log.add("styring", "info", "Værelse 201 holder temperaturen.", vaerelse="201", etage=2, sim_time=t(7),
            kilde="beslutningstræ")
    log.add("agent", "handling", "Vindue åbnet i værelse 101.", vaerelse="101", etage=1, sim_time=t(8),
            kilde="agent (regel R1)", regel="R1")
    sag = log.add("agent", TECHNICIAN, "Vinduessensor ugyldig i værelse 214.", vaerelse="214", etage=2,
                  sim_time=t(9), kilde="agent (regel R4)", regel="R4",
                  forslag="Kontrollér vinduessensoren i værelse 214.")
    log.add("alarm", "advarsel", "Alarm #1 er oprettet for værelse 214.", vaerelse="214", etage=2,
            sim_time=t(10))
    log.add("vejr", "handling", "Vejrscenariet Hedebølge er startet.", sim_time=t(11), kilde="tekniker")
    gammel = log.add("styring", TECHNICIAN, "Værelse 102 er sat i manuel kontrol.", vaerelse="102",
                     etage=1, sim_time=t(12))
    log.resolve(gammel.id, "Kim", t(13))
    return {"sag": sag, "gammel": gammel}


def ids(client, **params):
    response = client.get("/api/events", params=params)
    assert response.status_code == 200, response.text
    return [e["id"] for e in response.json()["haendelser"]]


def test_events_newest_first_and_limit(client, seeded):
    all_ids = ids(client)
    assert all_ids == sorted(all_ids, reverse=True) and len(all_ids) == 7
    body = client.get("/api/events", params={"limit": 2}).json()
    assert body["antal"] == 7 and body["vist"] == 2 and len(body["haendelser"]) == 2


@pytest.mark.parametrize("params, expected", [
    ({"kategori": "styring"}, 3),
    ({"kategori": "styring,agent"}, 5),
    ({"alvorlighed": "kræver_tekniker"}, 2),
    ({"alvorlighed": "kraever_tekniker"}, 2),           # stavemåde uden æ
    ({"alvorlighed": "advarsel,kræver_tekniker"}, 3),   # "Kun fejl og advarsler"
    ({"vaerelse": "101"}, 2),
    ({"vaerelse": "-"}, 1),                             # hele hotellet
    ({"etage": 2}, 3),
    ({"kun_aabne": "true"}, 1),
    ({"fra": "2026-12-08T09:00"}, 4),
    ({"til": "08-12-2026 07:00"}, 2),                   # dashboardets tidsformat
    ({"fra": "2026-12-08T07:00", "til": "2026-12-08T10:00"}, 4),
    ({"soeg": "vinduessensor"}, 1),                     # søger også i forslag
    ({"soeg": "R1"}, 1),                                # og i regel
    ({"soeg": "beslutningstræ"}, 1),                    # og i kilde
])
def test_each_filter(client, seeded, params, expected):
    assert len(ids(client, **params)) == expected


@pytest.mark.parametrize("params, expected", [
    ({"kategori": "styring", "etage": 1}, 2),
    ({"kategori": "agent", "alvorlighed": "kræver_tekniker", "kun_aabne": "true"}, 1),
    ({"vaerelse": "214", "fra": "2026-12-08T10:00"}, 1),
    ({"etage": 1, "soeg": "manuel kontrol", "alvorlighed": "kræver_tekniker"}, 1),
    ({"kategori": "vejr", "vaerelse": "101"}, 0),
])
def test_filter_combinations(client, seeded, params, expected):
    assert len(ids(client, **params)) == expected


def test_open_cases_filter_returns_only_open(client, seeded):
    body = client.get("/api/events", params={"kun_aabne": "true"}).json()
    assert [e["id"] for e in body["haendelser"]] == [seeded["sag"].id]
    assert body["haendelser"][0]["status"] == "åben" and body["aabne_sager"] == 1


def test_counts_per_category_ignore_the_category_filter(client, seeded):
    body = client.get("/api/events", params={"kategori": "agent", "etage": 1}).json()
    assert body["antal"] == 1
    assert body["pr_kategori"]["styring"] == 2 and body["pr_kategori"]["agent"] == 1
    assert set(body["pr_kategori"]) == set(CATEGORIES)


@pytest.mark.parametrize("params", [
    {"kategori": "ukendt"}, {"alvorlighed": "panik"}, {"fra": "i går"}, {"etage": "x"}, {"limit": 0},
])
def test_invalid_filters_give_422(client, seeded, params):
    assert client.get("/api/events", params=params).status_code == 422


# --- 5) CSV-eksport ---------------------------------------------------------------------

def test_csv_export_uses_the_same_filters(client, seeded):
    response = client.get("/api/events.csv", params={"alvorlighed": "kræver_tekniker"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "haendelseslog.csv" in response.headers["content-disposition"]
    text = response.content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text), delimiter=";"))
    assert len(rows) == 2
    assert {r["status"] for r in rows} == {"åben", "løst"}
    assert rows[1]["forslag"] == "Kontrollér vinduessensoren i værelse 214."
    assert rows[0]["haendelse"].startswith("Værelse 102") and rows[0]["loest_af"] == "Kim"


def test_csv_export_without_filters_has_all_rows(client, seeded):
    text = client.get("/api/events.csv").content.decode("utf-8-sig")
    assert len(text.strip().splitlines()) == 1 + 7


# --- 6) Ydeevne og støj -----------------------------------------------------------------

def test_snapshot_sends_only_latest_events(client):
    shared_hotel.events.reset()
    for i in range(100):
        shared_hotel.events.add("system", "info", f"Hændelse {i}.")
    shared_hotel.events.add("sensor", TECHNICIAN, "Sag.", vaerelse="101")
    state = client.get("/api/state").json()
    assert len(state["events"]["latest"]) == 20
    assert state["events"]["latest"][0]["haendelse"] == "Sag."
    assert state["events"]["total"] == 101
    assert state["technician"]["open_count"] == 1
    assert "haendelser" not in state


def test_log_is_bounded_and_keeps_open_cases():
    log = EventLog(max_events=50)
    case = log.add("agent", TECHNICIAN, "Gammel sag.", vaerelse="101")
    for i in range(200):
        log.add("system", "info", f"Hændelse {i}.")
    assert len(log) == 50
    assert log.open_count == 1
    assert [e.id for e in log.query(kun_aabne=True)] == [case.id]


def test_24_hours_normal_operation_gives_reasonable_number_of_events():
    """404 værelser × 144 ticks = 58.176 beslutninger. Kun skift må logges."""
    logging.disable(logging.CRITICAL)
    try:
        h = Hotel(season="vinter", random_windows=True)
        for _ in range(24 * 6):
            h.step()
    finally:
        logging.disable(logging.NOTSET)
    rooms = len(h.rooms)
    events = h.events.query()
    control = [e for e in events if e.kategori == "styring"]
    per_room = {}
    for e in control:
        per_room[e.vaerelse] = per_room.get(e.vaerelse, 0) + 1
    assert rooms > 100
    assert len(events) < rooms * 10          # Under 10 hændelser pr. værelse pr. døgn i snit
    assert len(events) < h.events.max_events  # Et døgn kan være i loggen
    assert max(per_room.values()) <= 36       # Ingen værelser skifter hver time hele døgnet
    # Ingen gentagelser: to styringshændelser i træk for et værelse er aldrig samme handling
    last = {}
    for e in reversed(events):
        if e.kategori != "styring":
            continue
        verb = e.haendelse.split(":")[0]
        assert last.get(e.vaerelse) != verb, e.haendelse
        last[e.vaerelse] = verb
