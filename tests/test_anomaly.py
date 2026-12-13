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


# --- Svingninger ("oscillation") ------------------------------------------------------

SWINGING = [22.0, 23.8, 22.1, 23.9, 22.0, 23.7]  # 1 time, anlægget kører hele tiden


def test_oscillation_is_detected_while_hvac_runs():
    r = detect(22.1, SWINGING, hvac_running=True)
    assert "oscillation" in r.anomaly_types
    assert r.severity == "warning"
    assert r.suggested_action == "maintain"  # Ingen risikabel handling fra detektionen selv


def test_oscillation_needs_running_hvac():
    r = detect(22.1, SWINGING, hvac_running=False)
    assert "oscillation" not in r.anomaly_types


def test_smooth_regulation_is_not_oscillation():
    # Jævn køling fra 25 °C mod 22 °C – stort udsving, men ingen retningsskift
    r = detect(22.4, [25.0, 24.5, 24.0, 23.5, 23.1, 22.7], hvac_running=True)
    assert "oscillation" not in r.anomaly_types
    # Sensorstøj omkring setpunktet – mange små retningsskift, men lille udsving
    r = detect(22.0, [22.0, 22.1, 22.0, 22.1, 21.9, 22.1], hvac_running=True)
    assert not r.anomaly_detected


def test_sensor_fault_still_gives_manual_review_not_oscillation():
    # Svingende og med et urealistisk spring → sensorproblem, ikke svingning
    r = detect(22.0, [22.0, 23.8, 22.1, 27.5, 22.0], hvac_running=True)
    assert "sudden_change" in r.anomaly_types
    assert "oscillation" not in r.anomaly_types
    assert r.suggested_action == "manual_review"
    r = detect(70.0, SWINGING, hvac_running=True)
    assert "sensor_out_of_range" in r.anomaly_types
    assert "oscillation" not in r.anomaly_types
    assert r.suggested_action == "manual_review"


def test_oscillation_window_overrides_recent():
    r = detect(22.1, [22.0, 22.0], hvac_running=True, oscillation_window=SWINGING)
    assert "oscillation" in r.anomaly_types
