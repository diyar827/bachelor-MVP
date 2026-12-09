"""Tests af hotel-simuleringen (flere værelser, scenarier og alarmer)."""

from app import config
from app.hotel import Hotel, Room

ROOMS = ["101", "102", "201", "202"]


def new_hotel():
    h = Hotel(ROOMS, season="vinter")
    for _ in range(6):  # Lad værelserne falde til ro
        h.step()
    return h


def test_same_room_number_gives_same_fictive_data():
    a, b = Room.from_number("214"), Room.from_number("214")
    assert (a.orientation, a.target, a.true_temp) == (b.orientation, b.target, b.true_temp)
    assert a.floor == 2


def test_normal_operation_gives_no_alerts():
    h = new_hotel()
    for _ in range(36):
        h.step()
    assert h.alerts == []
    for room in h.rooms.values():
        if room.occupied:
            assert abs(room.reading - room.recommended) < 2
        else:  # Ledige værelser hviler i standby inden for standby-grænserne
            s = room.settings
            assert s.standby_heating_setpoint - 0.5 <= room.reading <= s.standby_cooling_setpoint + 0.5


def test_sensor_fault_locks_room_and_raises_alert():
    h = new_hotel()
    h.start_room_scenario("101", "sensor_fault")
    h.step()
    room = h.rooms["101"]
    assert room.locked
    assert room.action == "manual_review"
    assert any(a.room == "101" and a.type == "sudden_change" for a in h.alerts)


def test_hvac_failure_detected():
    h = new_hotel()
    h.start_room_scenario("102", "hvac_failure")
    for _ in range(18):
        h.step()
    assert any(a.room == "102" and a.type == "no_response" for a in h.alerts)
    assert h.rooms["102"].locked


def test_open_window_gives_cold_alert():
    h = new_hotel()
    h.set_window("201", True)
    for _ in range(12):
        h.step()
    types = {a.type for a in h.alerts if a.room == "201"}
    assert "very_cold" in types


def test_acknowledging_alerts_unlocks_room():
    h = new_hotel()
    h.start_room_scenario("101", "sensor_fault")
    h.step()
    for _ in range(4):  # Fejlen forsvinder igen
        h.step()
    for alert in list(h.alerts):
        if alert.room == "101":
            h.acknowledge(alert.id)
    assert not h.rooms["101"].locked


def test_alerts_are_not_duplicated():
    h = new_hotel()
    h.start_room_scenario("202", "hvac_stuck_on")
    for _ in range(18):
        h.step()
    open_alerts = [(a.room, a.type) for a in h.alerts if not a.acknowledged]
    assert len(open_alerts) == len(set(open_alerts))


def test_hvac_change_per_tick_is_limited():
    h = new_hotel()
    h.start_weather("cold_snap")
    for _ in range(24):
        h.step()
        for r in h.rooms.values():
            assert abs(r.adjustment) <= config.MAX_ADJUSTMENT_PER_STEP


def test_snapshot_contains_rooms_and_alerts():
    h = new_hotel()
    snap = h.snapshot()
    assert {r["number"] for r in snap["rooms"]} == set(ROOMS)
    assert "alerts" in snap and "forecast" in snap


def test_room_list_from_file():
    from app.hotel import load_room_numbers
    numbers = load_room_numbers()
    assert len(numbers) == 404
    assert numbers[0] == "001" and numbers[-1] == "753"
    floors = {Room.from_number(n).floor for n in numbers}
    assert floors == set(range(8))


def test_closing_window_heats_room_again():
    h = new_hotel()
    h.set_window("201", True)
    for _ in range(8):
        h.step()
    assert h.rooms["201"].ac_status == "paused"
    h.set_window("201", False)
    for alert in list(h.alerts):
        if alert.room == "201":
            h.acknowledge(alert.id)
    before = h.rooms["201"].true_temp
    for _ in range(8):
        h.step()
    assert h.rooms["201"].ac_status == "on"
    assert h.rooms["201"].true_temp > before  # Vinduet er lukket, og der varmes op igen
