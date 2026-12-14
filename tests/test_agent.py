"""Tests af agenten: A/C slukkes ved åbent vindue (R1-R6), og svingninger håndteres med
"afhjælp først, genstart derefter" (R7). Alt er simuleret."""

import logging
from datetime import timedelta

import pytest

from app import config
from app.agent import ESCALATION_MESSAGE
from app.hotel import Hotel
from app.infrastructure.email_notifier import notifier

ROOMS = ["101", "102", "201"]


def new_hotel(delay_minutes=30):
    h = Hotel(ROOMS, season="vinter")
    h.agent.resume_delay_minutes = delay_minutes
    for _ in range(3):  # Lad værelserne falde til ro
        h.step()
    return h


def events(h, room):
    return [e for e in h.agent.events_for(room)]


# 1) Åbent vindue og A/C tændt → A/C slukkes automatisk
def test_open_window_with_ac_on_turns_ac_off():
    h = new_hotel()
    room = h.rooms["101"]
    assert room.ac_status == "on"
    h.set_window("101", True)
    h.step()  # Agenten reagerer selv i næste skridt – ingen knap
    assert room.ac_status == "paused"
    assert room.agent_state == "paused_window_open"
    assert room.action == "off"
    last = events(h, "101")[0]
    assert last["rule"] == "R1" and "verificeret" in last["result"]


def test_paused_room_uses_no_energy():
    h = new_hotel()
    # Gulvvarmen i badeværelset er et separat kredsløb, som agenten ikke sætter på pause
    h.rooms["101"].settings.floor_heating_enabled = False
    h.set_window("101", True)
    h.step()
    before = h.rooms["101"].energy_kwh
    for _ in range(5):
        h.step()
    assert h.rooms["101"].energy_kwh == before


# 2) Åbent vindue og A/C allerede slukket → ingen unødvendig handling
def test_open_window_with_ac_already_off_does_nothing():
    h = new_hotel()
    h.decision_model = "rules"
    room = h.rooms["102"]
    room.action = "off"  # A/C er allerede slukket
    h.set_window("102", True)
    h.agent.run_cycle(h)
    assert room.agent_state == "normal"
    assert h.agent.actions_taken == 0
    assert events(h, "102")[0]["rule"] == "R2"


# 3) Lukket vindue → styringen genoptages efter forsinkelsen
def test_closed_window_resumes_after_delay():
    h = new_hotel(delay_minutes=30)  # = 3 skridt
    h.set_window("101", True)
    h.step()
    h.set_window("101", False)
    h.step()
    room = h.rooms["101"]
    assert room.agent_state == "waiting_to_resume"
    assert room.ac_status == "paused"
    h.step()
    assert room.agent_state == "waiting_to_resume"  # Stadig inden for forsinkelsen
    h.step()
    assert room.agent_state == "normal"
    assert room.ac_status == "on"
    last = events(h, "101")[0]
    assert last["rule"] == "R3" and "Ny anbefaling" in last["decision"]


def test_hysteresis_window_flapping_does_not_toggle_ac():
    h = new_hotel(delay_minutes=30)
    h.set_window("101", True)
    h.step()
    pauses = h.agent.actions_taken
    for i in range(6):  # Vinduet åbnes og lukkes hvert skridt
        h.set_window("101", i % 2 == 1)
        h.step()
        assert h.rooms["101"].ac_status == "paused"
    assert h.agent.actions_taken == pauses  # Ingen nye tænd/sluk-kommandoer
    assert any(e["rule"] == "R5" for e in events(h, "101"))


# 4) Ugyldig/manglende sensorværdi → manuel kontrol, ingen automatisk handling
def test_invalid_window_sensor_gives_manual_review():
    h = new_hotel()
    h.set_window("201", True)
    h.set_window_sensor_fault("201", True)
    h.step()
    room = h.rooms["201"]
    assert room.locked
    assert room.agent_state == "normal"  # Agenten handlede ikke på den ugyldige måling
    assert any(a.room == "201" and a.type == "window_sensor_fault" for a in h.alerts)
    rules = [e["rule"] for e in events(h, "201")]
    assert rules[:2] == ["R8", "R4"]  # R4 handler, og sagen "Kræver tekniker" oprettes (R8)
    assert h.open_technician_case("201") is not None


# 5) Agenten overskriver ikke en aktiv alarm eller manuel kontrol
def test_agent_does_not_override_manual_review():
    h = new_hotel()
    h.start_room_scenario("101", "sensor_fault")
    h.step()
    room = h.rooms["101"]
    assert room.locked and room.action == "manual_review"
    h.set_window("101", True)
    h.step()
    assert room.locked and room.action == "manual_review"
    assert room.agent_state == "normal"
    assert events(h, "101")[0]["rule"] == "R6"


def test_agent_does_not_act_on_room_with_active_alert():
    h = new_hotel()
    h.rooms["102"].true_temp = 12.0  # Meget koldt → aktiv alarm
    h.step()
    assert h.has_open_alert("102")
    h.set_window("102", True)
    h.agent.run_cycle(h)
    assert h.rooms["102"].agent_state == "normal"
    assert events(h, "102")[0]["rule"] == "R6"


# 6) Hændelser og handlinger logges korrekt
def test_events_are_logged_with_all_fields():
    h = new_hotel()
    h.set_window("101", True)
    h.step()
    event = events(h, "101")[0]
    for key in ("time", "room", "event", "decision", "result", "rule"):
        assert event[key]
    assert event["room"] == "101"
    assert event["event"] == "Vindue åbnet"
    assert event["time"] == h.rooms["101"].agent_last["time"]


# 7) Agenten kan startes og stoppes
def test_agent_can_be_started_and_stopped():
    h = new_hotel()
    h.agent.stop(h)
    h.set_window("101", True)
    h.step()
    assert h.rooms["101"].ac_status == "on"  # Stoppet agent gør intet
    h.agent.start()
    h.step()
    assert h.rooms["101"].ac_status == "paused"
    h.agent.stop(h)  # Stop ophæver agentens egne pauser
    assert h.rooms["101"].agent_state == "normal"


def test_agent_api_start_stop_and_window(client):
    client.post("/api/simulation/reset", json={})
    assert client.post("/api/agent/stop").json()["enabled"] is False
    assert client.get("/api/state").json()["agent"]["enabled"] is False
    assert client.post("/api/agent/start").json()["enabled"] is True
    number = client.get("/api/state").json()["rooms"][0]["number"]
    client.post("/api/simulation/step")
    assert client.post(f"/api/rooms/{number}/window", json={"open": True}).status_code == 200
    client.post("/api/simulation/step")
    room = client.get(f"/api/rooms/{number}").json()
    assert room["window"] == "open"
    assert room["ac"] == "paused"
    assert room["agent_events"][0]["rule"] == "R1"
    log = client.get("/api/agent/events", params={"room": number}).json()
    assert log and log[0]["room"] == number
    assert client.post("/api/agent/settings", json={"resume_delay_minutes": 60}).status_code == 200
    assert client.post("/api/agent/settings", json={"resume_delay_minutes": 0}).status_code == 422
    assert client.post(f"/api/rooms/{number}/window-sensor", json={"fault": True}).status_code == 200
    assert client.post("/api/rooms/9999/window", json={"open": True}).status_code == 404


# =====================================================================================
# R7: svingninger → afhjælp først, genstart derefter (alt er simuleret)
# =====================================================================================

ROOM = "101"


def r7_events(h, room=ROOM):
    """R7-hændelser for værelset, ældste først."""
    return [e for e in reversed(h.agent.events_for(room, limit=1000)) if e["rule"] == "R7"]


def restarts(h, room=ROOM):
    return [e for e in r7_events(h, room) if e["decision"].startswith("R7 genstart")]


def step_until(h, predicate, max_steps=40):
    for _ in range(max_steps):
        h.step()
        if predicate():
            return
    pytest.fail("Tilstanden blev aldrig nået")


def start_oscillation(h, scenario="temperature_oscillation"):
    h.start_room_scenario(ROOM, scenario)
    step_until(h, lambda: h.rooms[ROOM].agent_state == "restart_mitigating")


# (1) Svingningerne stopper under afhjælpningen → løst uden genstart
def test_resolved_by_hysteresis_without_restart():
    h = new_hotel()
    room = h.rooms[ROOM]
    original = room.settings.hysteresis
    start_oscillation(h, "temperature_oscillation_persistent")
    assert room.settings.hysteresis == original + config.RESTART_HYSTERESIS_STEP
    assert "R7 afhjælpning" in r7_events(h)[0]["decision"]
    h.stop_room_scenario(ROOM)  # Svingningerne holder op (fx fordi hysteresen hjalp)
    step_until(h, lambda: room.agent_state == "normal")
    assert "Løst uden genstart" in r7_events(h)[-1]["result"]
    assert room.settings.hysteresis == original  # Hysteresen er sat tilbage
    assert not restarts(h)
    assert not room.locked


# (2) Afhjælpningen hjælper ikke, men genstarten gør
def test_resolved_after_restart():
    h = new_hotel()
    room = h.rooms[ROOM]
    original = room.settings.hysteresis
    start_oscillation(h, "temperature_oscillation")
    step_until(h, lambda: room.agent_state == "restarting")
    assert room.ac_status == "paused"  # Anlægget er slukket under genstarten
    assert room.scenario is None       # Demo: genstarten reparerer scenariet
    step_until(h, lambda: room.agent_state == "restart_verifying")
    assert room.ac_status == "on"
    assert "ny anbefaling" in r7_events(h)[-1]["decision"]
    step_until(h, lambda: room.agent_state == "normal")
    assert "Genstart virkede" in r7_events(h)[-1]["result"]
    assert len(restarts(h)) == 1
    assert room.settings.hysteresis == original
    assert not room.locked and not h.has_open_alert(ROOM)
    # Alle R7-handlinger er verificeret
    assert all("FEJL" not in e["result"] for e in r7_events(h))


# (3) Genstarten hjælper ikke → manuel kontrol og kritisk alarm (mail via notifieren)
def test_restart_does_not_help_escalates_to_manual_control(monkeypatch):
    sent = []
    monkeypatch.setattr(notifier, "notify_alert", lambda alert, room=None: sent.append(alert))
    h = new_hotel()
    room = h.rooms[ROOM]
    start_oscillation(h, "temperature_oscillation_persistent")
    step_until(h, lambda: room.locked)
    assert len(restarts(h)) == 1
    alert = next(a for a in h.alerts if a.room == ROOM and a.type == "oscillation_persistent")
    assert alert.severity == "critical"
    assert ESCALATION_MESSAGE in alert.message
    # Én mail pr. hændelse: sagen "Kræver tekniker" (R8) med årsag, forsøg og forslag
    case = h.open_technician_case(ROOM)
    assert case in sent and alert not in sent
    assert ESCALATION_MESSAGE in case.cause and "genstartet" in case.attempted and case.suggestion
    assert room.agent_state == "normal"
    h.step()
    assert room.action == "manual_review"  # Anlægget er slukket, indtil en medarbejder kvitterer


# (4) Cooldown: højst én genstart pr. RESTART_COOLDOWN_HOURS
def test_cooldown_prevents_second_restart():
    h = new_hotel()
    room = h.rooms[ROOM]
    start_oscillation(h, "temperature_oscillation")
    step_until(h, lambda: room.agent_state == "normal")
    assert len(restarts(h)) == 1
    # Svingningerne vender tilbage inden for cooldown-perioden
    h.start_room_scenario(ROOM, "temperature_oscillation")
    step_until(h, lambda: room.locked)
    assert len(restarts(h)) == 1  # Ingen genstart nummer to
    assert "højst genstartes én gang" in r7_events(h)[-1]["decision"]
    assert any(a.type == "oscillation_persistent" for a in h.alerts)


def test_restart_allowed_again_after_cooldown():
    h = new_hotel()
    room = h.rooms[ROOM]
    start_oscillation(h, "temperature_oscillation")
    step_until(h, lambda: room.agent_state == "normal")
    h.sim_time += timedelta(hours=config.RESTART_COOLDOWN_HOURS)
    start_oscillation(h, "temperature_oscillation")
    step_until(h, lambda: room.agent_state == "restarting")
    assert len(restarts(h)) == 2


# (5) Forudsætningerne: åbent vindue, ugyldig sensor eller manuel kontrol → ingen genstart
def force_oscillation(monkeypatch):
    """Lad detektionen melde svingninger i værelset, uanset målingerne."""
    monkeypatch.setattr(Hotel, "oscillation_detected", lambda self, number: number == ROOM)


def test_open_window_blocks_r7(monkeypatch):
    h = new_hotel()
    force_oscillation(monkeypatch)
    h.set_window(ROOM, True)
    for _ in range(8):
        h.step()
    assert h.rooms[ROOM].agent_state == "paused_window_open"  # R1 har forrang
    assert not restarts(h)
    assert not any("R7 afhjælpning" in e["decision"] for e in r7_events(h))


def test_invalid_window_sensor_blocks_r7(monkeypatch):
    h = new_hotel()
    force_oscillation(monkeypatch)
    h.set_window_sensor_fault(ROOM, True)
    for _ in range(8):
        h.step()
    room = h.rooms[ROOM]
    assert room.locked and room.agent_state == "normal"
    assert not restarts(h)
    assert any("Ingen handling" in e["decision"] for e in r7_events(h))


def test_manual_control_blocks_r7(monkeypatch):
    h = new_hotel()
    force_oscillation(monkeypatch)
    h.rooms[ROOM].locked = True
    h.agent.run_cycle(h)
    h.agent.run_cycle(h)
    events = r7_events(h)
    assert len(events) == 1  # Logget én gang, ikke i hvert gennemløb
    assert events[0]["decision"] == "Ingen handling: værelset er i manuel kontrol"
    assert h.rooms[ROOM].agent_state == "normal"


def test_other_critical_alert_blocks_r7(monkeypatch):
    h = new_hotel()
    force_oscillation(monkeypatch)
    h.raise_alert(h.rooms[ROOM], "no_response", "Test: anden kritisk alarm")
    h.agent.run_cycle(h)
    assert "anden åben kritisk alarm" in r7_events(h)[0]["decision"]
    assert h.rooms[ROOM].agent_state == "normal"


def test_window_opened_during_mitigation_aborts_r7():
    h = new_hotel()
    room = h.rooms[ROOM]
    original = room.settings.hysteresis
    start_oscillation(h, "temperature_oscillation_persistent")
    h.set_window(ROOM, True)
    h.step()
    assert r7_events(h)[-1]["event"] == "R7 afbrudt"
    assert room.settings.hysteresis == original
    assert room.agent_state == "paused_window_open"  # R1 overtager
    assert not restarts(h)


def test_stopping_agent_ends_r7_safely():
    h = new_hotel()
    room = h.rooms[ROOM]
    original = room.settings.hysteresis
    start_oscillation(h, "temperature_oscillation_persistent")
    step_until(h, lambda: room.agent_state == "restarting")
    h.agent.stop(h)
    assert room.agent_state == "normal" and room.ac_status == "on"
    assert room.settings.hysteresis == original


# Ingen falske alarmer: hele hotellet i 24 simulerede timer uden scenarier
@pytest.mark.parametrize("season", ["vinter", "sommer"])
def test_no_false_oscillation_alarms_in_24_hours(season):
    logging.disable(logging.INFO)  # 404 værelser × 144 skridt giver meget log
    try:
        h = Hotel(season=season, random_windows=True)
        seen = set()
        for _ in range(24 * 6):
            h.step()
            seen.update(n for n, r in h.rooms.items() if "oscillation" in r.anomaly_types)
    finally:
        logging.disable(logging.NOTSET)
    assert len(h.rooms) > 100
    assert not seen
    assert not [a for a in h.alerts if a.type.startswith("oscillation")]
    assert not [e for e in h.agent.events_for(limit=10_000) if e["rule"] == "R7"]


def test_oscillation_scenarios_available_in_api(client):
    client.post("/api/simulation/reset", json={})
    room_scenarios = client.get("/api/scenarios").json()["room"]
    assert room_scenarios["temperature_oscillation"] == "Temperaturen svinger"
    assert "temperature_oscillation_persistent" in room_scenarios
    number = client.get("/api/state").json()["rooms"][0]["number"]
    response = client.post(f"/api/rooms/{number}/scenario", json={"scenario": "temperature_oscillation"})
    assert response.status_code == 200
    detail = client.get(f"/api/rooms/{number}").json()
    assert detail["scenario"] == "Temperaturen svinger"
    assert detail["agent_state"] == "normal"
    assert client.get("/api/state").json()["agent"]["restart"]["cooldown_hours"] == config.RESTART_COOLDOWN_HOURS
