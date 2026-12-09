"""Tests af agenten, der automatisk slukker A/C ved åbent vindue (alt er simuleret)."""

from app.hotel import Hotel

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
    assert events(h, "201")[0]["rule"] == "R4"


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
