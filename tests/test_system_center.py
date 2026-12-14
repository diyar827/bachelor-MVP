"""Tests af systemcenteret: indstillinger, validering, visning og agentens reaktion."""

import pytest
from pydantic import ValidationError

from app.hotel import Hotel
from app.room_settings import RoomSettings, RoomSettingsUpdate, apply_settings

ROOMS = ["101", "102", "201"]


def new_hotel(season="vinter"):
    h = Hotel(ROOMS, season=season)
    for _ in range(3):
        h.step()
    return h


# --- Validering af indstillinger ---------------------------------------------------

def test_default_settings_are_valid_for_all_targets():
    for target in [17.0, 20.0, 21.5, 23.0, 16.0, 25.0]:
        RoomSettings.defaults_for(target)  # Rejser fejl, hvis ugyldig


def test_default_settings_use_20_degrees_and_17_to_23_comfort():
    s = RoomSettings.defaults_for()
    assert s.desired_setpoint == 20.0
    assert (s.comfort_min, s.comfort_max) == (17.0, 23.0)
    assert (s.heating_setpoint, s.cooling_setpoint) == (17.0, 23.0)
    assert s.setpoint_offset == 0.0 and s.setpoint_offset_range == 3.0
    assert not s.technician_override


@pytest.mark.parametrize("change, text", [
    ({"hysteresis": 5.0}, "less_than_equal"),
    ({"heating_setpoint": 10.0}, "greater_than_equal"),
    ({"hysteresis": 0.55}, "trin på 0.1"),
    ({"desired_setpoint": 22.3}, "trin på 0.5"),
    ({"comfort_min": 23.0, "comfort_max": 22.0}, "Komfort min skal være lavere"),
    ({"cooling_setpoint": 21.0}, "Kølesetpunktet må ikke være lavere end komfort max"),
    ({"heating_setpoint": 22.5}, "Varmesetpunktet må ikke være højere end komfort min"),
    ({"desired_setpoint": 25.0}, "inden for komfortområdet"),
    ({"standby_heating_setpoint": 17.0}, "Standby varme skal være lavere"),
    ({"fan_speed": "turbo"}, "literal_error"),
])
def test_invalid_settings_are_rejected(change, text):
    current = RoomSettings.defaults_for()
    with pytest.raises(ValidationError) as exc:
        RoomSettingsUpdate(**change).merged(current)
    assert text in str(exc.value) or any(text == e["type"] for e in exc.value.errors())


def test_partial_update_keeps_other_values():
    current = RoomSettings.defaults_for(22.0)
    new = RoomSettingsUpdate(fan_speed="high", hysteresis=1.5).merged(current)
    assert new.fan_speed == "high" and new.hysteresis == 1.5
    assert new.cooling_setpoint == current.cooling_setpoint


def test_invalid_settings_are_not_saved_in_hotel():
    h = new_hotel()
    before = h.rooms["101"].settings
    with pytest.raises(ValidationError):
        h.update_settings("101", RoomSettingsUpdate(cooling_setpoint=17.0))
    assert h.rooms["101"].settings == before


# --- Indstillingerne påvirker (kun) simuleringen -------------------------------------

def test_heating_disabled_never_heats():
    s = RoomSettings.defaults_for(22.0).model_copy(update={"heating_enabled": False})
    decision = apply_settings(s, reading=15.0, occupied=True, action="heat", recommended=22.0)
    assert decision.action == "off" and "Varmen er slået fra" in decision.note


def test_cooling_disabled_never_cools():
    s = RoomSettings.defaults_for(22.0).model_copy(update={"cooling_enabled": False})
    assert apply_settings(s, 27.0, True, "cool", 22.0).action == "off"


def test_standby_in_vacant_room_aims_for_20_degrees():
    # Standby sigter efter standardtemperaturen (modellernes mål), ikke et bånd på 18-26,5 °C
    s = RoomSettings.defaults_for()
    d = apply_settings(s, 18.5, occupied=False, action="heat", recommended=20.0)
    assert d.action == "heat" and d.recommended == 20.0 and "Standby" in d.note
    d = apply_settings(s, 21.5, occupied=False, action="cool", recommended=20.0)
    assert d.action == "cool" and d.recommended == 20.0
    assert apply_settings(s, 20.0, occupied=False, action="maintain", recommended=20.0).mode == "standby"
    # Uden for nødgrænserne (16/24 °C) varmes/køles der altid, også hvis modellen siger "off"
    assert apply_settings(s, 15.5, occupied=False, action="off", recommended=20.0).action == "heat"
    assert apply_settings(s, 24.5, occupied=False, action="off", recommended=20.0).action == "cool"


def test_hard_limits_with_hysteresis():
    s = RoomSettings.defaults_for()  # varme 17, køl 23, hysterese 1
    assert apply_settings(s, 15.9, True, "maintain", 20.0).action == "heat"
    assert apply_settings(s, 16.1, True, "maintain", 20.0).action == "maintain"
    assert apply_settings(s, 24.1, True, "maintain", 20.0).action == "cool"


def test_recommended_setpoint_is_kept_in_comfort_range():
    s = RoomSettings.defaults_for()  # komfort 17-23 = automatikkens grænse
    assert apply_settings(s, 20.0, True, "maintain", 15.0).recommended == 17.0
    assert apply_settings(s, 20.0, True, "maintain", 25.0).recommended == 23.0
    assert apply_settings(s, 20.0, True, "maintain", 21.5).recommended == 21.5


def test_only_technician_may_go_outside_17_to_23():
    # Teknikeren sætter 25 °C i systemcenteret (og udvider komfortområdet): det bruges direkte
    s = RoomSettingsUpdate(comfort_max=25.0, cooling_setpoint=25.0, standby_cooling_setpoint=26.0,
                           desired_setpoint=25.0).merged(RoomSettings.defaults_for())
    assert s.technician_override
    d = apply_settings(s, 22.0, True, "maintain", 23.0)
    assert d.recommended == 25.0 and d.action == "heat" and "Teknikerens setpunkt" in d.note


def test_saving_desired_setpoint_changes_room_target():
    h = new_hotel()
    room = h.rooms["101"]
    s = room.settings
    new_desired = s.comfort_min
    h.update_settings("101", RoomSettingsUpdate(desired_setpoint=new_desired))
    assert room.target == new_desired


def test_hysteresis_is_used_by_control():
    h = new_hotel()
    room = h.rooms["101"]
    h.update_settings("101", RoomSettingsUpdate(hysteresis=2.0))
    assert h.temperature_input(room).tolerance == 2.0


# --- Visning af værelsets tilstand --------------------------------------------------

def test_room_detail_contains_system_center_data(client):
    client.post("/api/simulation/reset", json={})
    client.post("/api/simulation/step")
    number = client.get("/api/state").json()["rooms"][0]["number"]
    room = client.get(f"/api/rooms/{number}").json()
    for key in ("number", "floor", "occupied", "temperature", "recommended", "climate_mode",
                "window", "devices", "settings", "active_alerts", "agent_last", "comfort"):
        assert key in room
    assert room["climate_mode"] in ("heating", "cooling", "standby", "off")
    assert set(room["devices"]) == {"heating", "cooling", "ventilation", "fan"}
    assert room["window"] in ("open", "closed", "fault")


def test_settings_api_validates_and_confirms(client):
    client.post("/api/simulation/reset", json={})
    number = client.get("/api/state").json()["rooms"][0]["number"]
    info = client.get(f"/api/rooms/{number}/settings").json()
    assert info["limits"]["setpoint"]["step"] == 0.5
    bad = client.post(f"/api/rooms/{number}/settings", json={"hysteresis": 9})
    assert bad.status_code == 422
    assert bad.json()["detail"]["errors"] == ["Hysterese må højst være 3 °C."]
    ok = client.post(f"/api/rooms/{number}/settings", json={"fan_speed": "medium", "ventilation": "off"})
    assert ok.status_code == 200
    assert "gemt" in ok.json()["message"]
    room = client.get(f"/api/rooms/{number}").json()
    assert room["settings"]["fan_speed"] == "medium"
    assert room["devices"]["ventilation"] == "Slukket"
    assert client.get("/api/rooms/9999/settings").status_code == 404


# --- Vindue-agentens reaktion -----------------------------------------------------------

def test_window_opened_while_cooling_pauses_ac_with_explanation():
    h = new_hotel(season="sommer")
    room = h.rooms["101"]
    # Varmt værelse → A/C køler. Historikken sættes også, så der ikke ses et pludseligt spring.
    room.true_temp = room.reading = 27.5
    room.history = [27.5] * 7
    h.step()
    assert room.action == "cool"
    h.set_window("101", True)
    h.step()
    assert room.ac_status == "paused"
    assert room.climate_mode == "off"
    assert "A/C sat på pause, fordi vinduet er åbent" in room.agent_last["decision"]
    assert "kølede" in room.agent_last["decision"]
    assert h.device_status(room)["cooling"] == "Pause (agent)"


def test_window_closed_resumes_after_configured_delay():
    h = new_hotel()
    h.agent.resume_delay_minutes = 20  # 2 skridt
    h.set_window("101", True)
    h.step()
    h.set_window("101", False)
    h.step()
    assert h.rooms["101"].agent_state == "waiting_to_resume"
    h.step()
    assert h.rooms["101"].agent_state == "normal"


def test_invalid_window_sensor_gives_warning_and_no_automatic_action():
    h = new_hotel()
    h.set_window_sensor_fault("101", True)
    h.step()
    room = h.rooms["101"]
    assert room.agent_state == "normal"
    assert room.locked
    assert any(a.type == "window_sensor_fault" for a in h.alerts)


def test_settings_change_does_not_override_manual_review():
    h = new_hotel()
    h.start_room_scenario("101", "sensor_fault")
    h.step()
    room = h.rooms["101"]
    assert room.locked
    h.update_settings("101", RoomSettingsUpdate(fan_speed="high", heating_enabled=True))
    h.step()
    assert room.locked and room.action == "manual_review"
    assert h.device_status(room)["heating"] == "Spærret (manuel kontrol)"


# --- Værelsesskema: setpunktsstiller, badeværelse, ventiler og spjæld ----------------

def test_setpoint_offset_must_stay_within_allowed_range():
    current = RoomSettings.defaults_for(22.0)
    RoomSettingsUpdate(setpoint_offset=3.0).merged(current)  # Inden for ±3 K
    with pytest.raises(ValidationError, match="Setpunktsstilleren"):
        RoomSettingsUpdate(setpoint_offset=2.0, setpoint_offset_range=1.0).merged(current)


def test_guest_offset_works_fully_and_is_not_added_twice():
    # Tidligere blev gæstens valg låst til ±1,5 °C af varme-/kølesetpunktet. Nu ligger valget
    # i målet, som modellerne får, og apply_settings lægger det ikke oven i igen.
    s = RoomSettings.defaults_for().model_copy(update={"setpoint_offset": 3.0})
    assert apply_settings(s, 22.0, True, "maintain", 23.0).recommended == 23.0
    assert apply_settings(s, 22.0, True, "maintain", 22.5).recommended == 22.5
    h = new_hotel()
    h.rooms["101"].occupied = True
    assert h.set_guest_setpoint("101", 23.0) == 23.0
    assert h.set_guest_setpoint("101", 17.0) == 17.0


def test_action_follows_clamped_setpoint():
    # Modellen vil køle mod 15,5 °C, men komfort min er 17 °C: så skal der ikke køles
    s = RoomSettings.defaults_for()
    d = apply_settings(s, 16.5, True, "cool", 15.5)
    assert d.action == "maintain" and d.recommended == s.comfort_min


def test_bathroom_validation_and_floor_heating_hysteresis():
    from app.room_settings import floor_heating_should_run

    with pytest.raises(ValidationError, match="Badeværelsets standby"):
        RoomSettingsUpdate(bathroom_standby_setpoint=22.0).merged(RoomSettings.defaults_for(22.0))
    s = RoomSettings.defaults_for(22.0)  # Badeværelse 22 °C, hysterese 2 °C
    assert floor_heating_should_run(s, 20.9, True, False) is True    # Under 22 − 1
    assert floor_heating_should_run(s, 22.5, True, True) is True     # Inden for båndet: bliv ved
    assert floor_heating_should_run(s, 22.5, True, False) is False
    assert floor_heating_should_run(s, 23.1, True, True) is False    # Over 22 + 1
    assert floor_heating_should_run(s, 18.5, False, False) is False  # Ledigt: standby 18 °C
    off = s.model_copy(update={"floor_heating_enabled": False})
    assert floor_heating_should_run(off, 15.0, True, False) is False


def test_schematic_shows_valves_dampers_and_bathroom():
    h = new_hotel()
    room = h.rooms["101"]
    room.occupied = True
    room.settings = room.settings.model_copy(update={"ventilation": "on"})
    room.true_temp = room.reading = room.settings.heating_setpoint - 2.0
    room.history = [room.reading] * 7
    h.step()
    sc = h.room_detail("101")["schematic"]
    assert room.action == "heat"
    assert sc["heating_valve"] > 0 and sc["cooling_valve"] == 0
    assert sc["supply_damper"] == sc["exhaust_damper"] == "Åben"
    assert 1 <= sc["fan_step"] <= 3 and sc["fan_percent"] > 0
    assert set(sc["bathroom"]) >= {"temperature", "setpoint", "hysteresis", "floor_heating"}

    h.update_settings("101", RoomSettingsUpdate(ventilation="off"))
    h.step()
    assert h.room_detail("101")["schematic"]["supply_damper"] == "Lukket"


def test_room_status_for_bottom_bar():
    h = new_hotel()
    room = h.rooms["101"]
    room.occupied = True
    assert h.room_status(room) == "Komfort"
    room.occupied = False
    assert h.room_status(room) == "Standby"
    h.set_window("101", True)
    h.step()
    assert h.room_status(room) == "Pause (vindue åbent)"


def test_no_response_only_counts_readings_while_hvac_runs():
    # Temperaturen steg, før kølingen startede. Det må ikke ligne, at kølingen ikke virker.
    h = new_hotel(season="sommer")
    room = h.rooms["101"]
    room.history = [25.8, 25.9, 26.2, 26.4, 26.7, 26.3, 26.1, 25.8]
    room.reading = 25.8
    room.action, room.hvac_active_ticks = "cool", 3
    data = h.temperature_input(room)
    assert data.recent_room_temperatures == [26.7, 26.3, 26.1]


@pytest.mark.parametrize("season", ["vinter", "sommer"])
def test_a_quiet_day_gives_no_false_alarms(season):
    numbers = [f"{f}{n:02d}" for f in range(1, 4) for n in range(1, 21)]
    h = Hotel(numbers, season=season)
    h.random_windows = False
    for _ in range(144):  # Ét døgn
        h.step()
    assert [a.type for a in h.alerts] == []
