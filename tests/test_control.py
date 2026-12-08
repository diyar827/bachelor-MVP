"""Tests af den regelbaserede styring (del 1)."""

from app import config
from app.control import decide


def test_normal_room_maintains():
    d = decide(room=22.4, target=22.0, outdoor=15.0, forecast=[15, 15, 15])
    assert d.action == "maintain"
    assert d.adjustment == 0.0


def test_hot_room_cools():
    d = decide(room=26.5, target=22.0, outdoor=20.0, forecast=[20, 20])
    assert d.action == "cool"
    assert d.adjustment < 0


def test_cold_room_heats():
    d = decide(room=18.0, target=22.0, outdoor=5.0, forecast=[5, 5])
    assert d.action == "heat"
    assert d.adjustment > 0


def test_warmer_weather_ahead_precools():
    # Inden for tolerancen, men det bliver markant varmere udenfor
    d = decide(room=22.5, target=22.0, outdoor=20.0, forecast=[24, 26, 28])
    assert d.action == "cool"
    assert "varmere" in d.reason


def test_warmer_weather_ahead_reduces_heating():
    flat = decide(room=19.0, target=22.0, outdoor=10.0, forecast=[10, 10])
    warming = decide(room=19.0, target=22.0, outdoor=10.0, forecast=[15, 16, 17])
    assert warming.action == "heat"
    assert warming.adjustment < flat.adjustment


def test_colder_weather_ahead_preheats():
    d = decide(room=21.5, target=22.0, outdoor=10.0, forecast=[6, 5, 4])
    assert d.action == "heat"
    assert "koldere" in d.reason


def test_colder_weather_ahead_reduces_cooling():
    flat = decide(room=25.0, target=22.0, outdoor=20.0, forecast=[20, 20])
    colder = decide(room=25.0, target=22.0, outdoor=20.0, forecast=[14, 13, 12])
    assert colder.action == "cool"
    assert abs(colder.adjustment) < abs(flat.adjustment)


def test_adjustment_never_exceeds_safety_limit():
    for room in [0.0, 10.0, 15.0, 30.0, 40.0]:
        d = decide(room=room, target=22.0, outdoor=15.0)
        assert abs(d.adjustment) <= config.MAX_ADJUSTMENT_PER_STEP


def test_unoccupied_room_has_wider_tolerance():
    assert decide(room=23.5, target=22.0, outdoor=15.0, occupied=True).action == "cool"
    assert decide(room=23.5, target=22.0, outdoor=15.0, occupied=False).action == "maintain"
