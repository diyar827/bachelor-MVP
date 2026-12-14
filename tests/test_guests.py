"""Tests af gæstetermostat, standardtemperatur, de tre tilstande, automatikkens grænse
(17–23 °C), regel R8 "Kræver tekniker" og tilfældige gæster."""

import random

import pytest

from app import config, service
from app.hotel import Hotel, Room, TECHNICIAN_ALERT, hotel as shared_hotel
from app.infrastructure.email_notifier import notifier
from app.schemas import TemperatureInput

ROOMS = ["101", "102", "201", "202"]


def new_hotel(**kwargs):
    h = Hotel(ROOMS, season="vinter", **kwargs)
    for _ in range(3):
        h.step()
    return h


def occupied_room(h, number="101"):
    h.check_in(number)
    return h.rooms[number]


# --- 1) Standardtemperatur ---------------------------------------------------------

def test_all_rooms_have_20_degrees_as_standard_and_start_varies_a_little():
    rooms = [Room.from_number(str(n)) for n in range(101, 141)]
    assert {r.target for r in rooms} == {20.0}
    assert {r.settings.desired_setpoint for r in rooms} == {20.0}
    starts = {r.true_temp for r in rooms}
    assert len(starts) > 5 and all(18.5 <= t <= 21.5 for t in starts)


def test_room_profile_randomness_is_unchanged():
    # Sol (verdenshjørne), isolering og belægning trækkes stadig på samme måde
    a, b = Room.from_number("214"), Room.from_number("214")
    assert (a.orientation, a.insulation, a.occupied) == (b.orientation, b.insulation, b.occupied)
    assert len({Room.from_number(str(n)).orientation for n in range(101, 141)}) == 4


# --- 2) Tre tilstande ------------------------------------------------------------------

def test_guest_can_adjust_full_plus_minus_3_degrees():
    h = new_hotel()
    room = occupied_room(h)
    assert room.occupancy_state == "occupied"
    for setpoint in (17.0, 23.0, 21.5):
        assert h.set_guest_setpoint("101", setpoint) == setpoint
        assert room.target == setpoint


def test_guest_setpoint_reaches_the_room():
    h = new_hotel()
    occupied_room(h)
    h.set_guest_setpoint("101", 23.0)
    for _ in range(36):
        h.step()
    room = h.rooms["101"]
    assert room.recommended >= 22.0  # Tidligere låst til 21,5 °C (20 + 1,5)
    assert abs(room.reading - room.recommended) < 1.2


@pytest.mark.parametrize("setpoint", [16.5, 23.5, 25.0, 20.2])
def test_guest_setpoint_outside_range_or_step_is_rejected(setpoint):
    h = new_hotel()
    occupied_room(h)
    with pytest.raises(ValueError):
        h.set_guest_setpoint("101", setpoint)


def test_thermostat_only_works_in_an_occupied_room():
    h = new_hotel()
    h.check_out("101")
    with pytest.raises(ValueError, match="optaget"):
        h.set_guest_setpoint("101", 22.0)


def test_check_out_resets_guest_and_ramps_at_most_half_a_degree_per_hour():
    h = new_hotel()
    room = occupied_room(h)
    h.set_guest_setpoint("101", 23.0)
    h.step()
    h.check_out("101")
    assert room.guest_offset == 0.0
    assert room.occupancy_state == "preparing"
    targets = [room.target]
    while room.occupancy_state == "preparing":
        h.step()
        targets.append(room.target)
        assert len(targets) < 100
    per_tick = config.PREP_RATE_PER_HOUR / 6
    assert all(abs(b - a) <= per_tick + 0.01 for a, b in zip(targets, targets[1:]))
    hours = (len(targets) - 1) / 6
    assert 5.5 <= hours <= 6.2  # Ca. 6 timer fra 23 °C
    assert room.occupancy_state == "standby" and room.target == 20.0


def test_check_in_during_preparation_starts_from_standard():
    h = new_hotel()
    occupied_room(h)
    h.set_guest_setpoint("101", 17.0)
    h.check_out("101")
    h.step()
    h.check_in("101")
    room = h.rooms["101"]
    assert room.occupancy_state == "occupied" and room.target == 20.0 and room.guest_offset == 0.0


def test_standby_room_aims_for_20_degrees():
    h = new_hotel()
    h.check_out("102")
    room = h.rooms["102"]
    for _ in range(48):
        h.step()
    assert room.occupancy_state == "standby"
    assert room.target == 20.0
    assert 19.0 <= room.reading <= 21.0  # Ikke længere et bånd på 18-26,5 °C


# --- 3) Automatikkens grænse 17–23 °C -------------------------------------------------

def test_ml_and_rules_never_recommend_outside_17_to_23():
    rng = random.Random(5)
    for _ in range(400):
        data = TemperatureInput(
            room_temperature=round(rng.uniform(10, 32), 1),
            outdoor_temperature=round(rng.uniform(-20, 40), 1),
            forecast_temperatures=[round(rng.uniform(-20, 40), 1) for _ in range(3)],
            hour=rng.randint(0, 23),
            occupied=rng.random() < 0.5,
            target_temperature=rng.choice([16.0, 17.0, 20.0, 23.0, 26.0]),
            decision_model=rng.choice(["rules", "decision_tree"]),
        )
        result = service.recommend(data, log=False)
        assert 17.0 <= result.recommended_temperature <= 23.0


def test_guest_choice_plus_ml_correction_stays_within_limits():
    # Hele hotellet et døgn med gæster, der vælger yderpunkterne 17 og 23 °C
    h = Hotel(ROOMS, season="sommer", random_guests=True)
    for number in ROOMS:
        h.check_in(number)
    h.set_guest_setpoint("101", 23.0)
    h.set_guest_setpoint("102", 17.0)
    for _ in range(144):
        h.step()
        for room in h.rooms.values():
            if not room.locked:
                assert 17.0 <= room.recommended <= 23.0, (room.number, room.recommended)


# --- 4) R8: Kræver tekniker -------------------------------------------------------------

def weak_heating(h, number, gain=0.1):
    """Simulér et anlæg, der kun kan hæve temperaturen 0,1 °C pr. 10 min."""
    original = h._update_physics

    def physics(room, outdoor):
        if room.number != number:
            return original(room, outdoor)
        if room.action == "heat" and not room.locked:
            room.true_temp = round(room.true_temp + gain, 2)
    h._update_physics = physics


def test_r8_room_cannot_be_held_within_limits_requires_technician(monkeypatch):
    sent = []
    monkeypatch.setattr(notifier, "notify_alert", lambda alert, room=None: sent.append(alert))
    h = new_hotel()
    room = h.rooms["102"]
    room.true_temp, room.history = 13.0, [13.0]
    weak_heating(h, "102")
    for _ in range(12):
        h.step()
    assert room.locked
    case = h.open_technician_case("102")
    assert case and case.severity == "critical" and case.type == TECHNICIAN_ALERT
    assert "17–23" in case.cause and "varmet" in case.attempted and case.suggestion
    assert case in sent
    assert [a.type for a in sent].count(TECHNICIAN_ALERT) == 1
    last = h.agent.events_for("102")[0]
    assert last["rule"] == "R8" and last["event"] == "Kræver tekniker"


def test_r8_not_triggered_while_room_recovers_quickly():
    # Fx efter et åbent vindue: temperaturen er lav, men stiger hurtigt nok
    h = new_hotel()
    room = h.rooms["102"]
    room.true_temp, room.history = 13.0, [13.0]
    weak_heating(h, "102", gain=0.4)
    for _ in range(9):
        h.step()
    assert h.open_technician_case("102") is None


def test_manual_review_situations_also_create_one_case(monkeypatch):
    sent = []
    monkeypatch.setattr(notifier, "notify_alert", lambda alert, room=None: sent.append(alert))
    h = new_hotel()
    h.start_room_scenario("101", "sensor_fault")
    h.step()
    case = h.open_technician_case("101")
    assert h.rooms["101"].locked and case
    assert "følere" in case.suggestion or "føleren" in case.suggestion
    assert [a.type for a in sent] == [TECHNICIAN_ALERT]  # Én mail, ikke én pr. alarm
    assert any(a.type == "sudden_change" for a in h.alerts)  # Den udløsende alarm vises stadig


def test_only_one_open_case_per_room():
    h = new_hotel()
    h.start_room_scenario("101", "sensor_fault")
    for _ in range(3):
        h.step()
    h.set_window_sensor_fault("101", True)
    h.step()
    assert sum(1 for a in h.alerts if a.type == TECHNICIAN_ALERT and a.room == "101") == 1


def test_resolving_case_unlocks_room():
    h = new_hotel()
    h.start_room_scenario("101", "sensor_fault")
    for _ in range(4):
        h.step()
    assert h.resolve_technician("101") >= 2
    assert not h.rooms["101"].locked and h.open_technician_case("101") is None
    assert h.agent.events_for("101")[0]["event"] == "Sag afsluttet af tekniker"


# --- 5) Tilfældige gæster --------------------------------------------------------------

def test_random_guests_off_changes_nothing():
    h = Hotel(ROOMS, random_guests=False)
    before = {n: (r.occupied, r.guest_offset) for n, r in h.rooms.items()}
    for _ in range(144):
        h.step()
    assert {n: (r.occupied, r.guest_offset) for n, r in h.rooms.items()} == before


def test_random_guests_check_in_out_and_adjust():
    numbers = [str(n) for n in range(101, 161)]
    h = Hotel(numbers, random_guests=True)
    states, offsets = set(), set()
    for _ in range(144):
        h.step()
        for r in h.rooms.values():
            states.add(r.occupancy_state)
            offsets.add(r.guest_offset)
            assert abs(r.guest_offset) <= 3.0
            if not r.occupied:
                assert r.guest_offset == 0.0
    assert states == {"occupied", "preparing", "standby"}
    assert len(offsets) > 2


# --- API ----------------------------------------------------------------------------

def test_guest_api_endpoints(client):
    number = next(iter(shared_hotel.rooms))
    assert client.post(f"/api/rooms/{number}/check-in").status_code == 200
    r = client.post(f"/api/rooms/{number}/thermostat", json={"setpoint": 22.5})
    assert r.status_code == 200 and r.json()["guest_setpoint"] == 22.5
    assert client.post(f"/api/rooms/{number}/thermostat", json={"setpoint": 24.0}).status_code == 422
    assert client.post(f"/api/rooms/{number}/thermostat", json={}).status_code == 422
    body = client.post(f"/api/rooms/{number}/check-out").json()
    assert body["occupancy_state"] == "preparing" and body["guest_offset"] == 0.0
    assert client.post(f"/api/rooms/{number}/thermostat", json={"setpoint": 21.0}).status_code == 422
    assert client.post("/api/rooms/nope/check-in").status_code == 404
    detail = client.get(f"/api/rooms/{number}").json()
    assert detail["occupancy_label"] == "Klargøring" and detail["automation_limits"] == [17.0, 23.0]


def test_technician_and_settings_api(client):
    number = next(iter(shared_hotel.rooms))
    assert client.get("/api/technician/cases").status_code == 200
    r = client.post(f"/api/rooms/{number}/technician/resolve")
    assert r.status_code == 200 and r.json()["locked"] is False
    r = client.post("/api/agent/settings", json={"random_guests": False})
    assert r.status_code == 200 and r.json()["random_guests"] is False
    assert client.get("/api/state").json()["random_guests"] is False
    client.post("/api/agent/settings", json={"random_guests": True})
