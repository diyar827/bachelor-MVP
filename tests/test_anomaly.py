"""Tests af anomalidetektion (del 2)."""

from app.anomaly import detect


def test_normal_room_no_anomaly():
    r = detect(22.0, [21.9, 22.0, 22.1])
    assert not r.anomaly_detected
    assert r.severity == "none"


def test_very_hot_room():
    r = detect(31.0)
    assert "very_hot" in r.anomaly_types
    assert r.suggested_action == "cool"
    assert r.alerts


def test_very_cold_room():
    r = detect(13.0)
    assert "very_cold" in r.anomaly_types
    assert r.suggested_action == "heat"
    assert r.alerts


def test_extreme_value_is_sensor_fault():
    r = detect(70.0)
    assert "sensor_out_of_range" in r.anomaly_types
    assert r.suggested_action == "manual_review"
    assert r.severity == "critical"


def test_sudden_jump_is_flagged():
    r = detect(29.0, [22.0, 22.1, 22.0])
    assert "sudden_change" in r.anomaly_types
    assert r.suggested_action == "manual_review"


def test_no_response_while_hvac_active():
    r = detect(26.0, [26.0, 26.1, 26.0, 26.0], hvac_active_minutes=45)
    assert "no_response" in r.anomaly_types
    assert r.suggested_action == "manual_review"
