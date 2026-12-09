"""Tests af API'et: statuskoder, validering og hele flowet."""

from app import config
from tests.conftest import payload

REC = "/temperature/recommendation"
ANOM = "/temperature/anomaly"


# --- Statuskoder ------------------------------------------------------------

def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_docs_available(client):
    assert client.get("/docs").status_code == 200


def test_recommendation_ok(client):
    assert client.post(REC, json=payload()).status_code == 200


def test_anomaly_ok(client):
    assert client.post(ANOM, json=payload()).status_code == 200


# --- Scenarier --------------------------------------------------------------

def test_normal_room(client):
    body = client.post(REC, json=payload(room_temperature=21.8)).json()
    assert body["action"] == "maintain"
    assert body["anomaly_detected"] is False
    assert body["explanation"]


def test_very_hot_room(client):
    body = client.post(REC, json=payload(room_temperature=30.0)).json()
    assert body["action"] == "cool"
    assert body["anomaly_detected"] is True
    assert body["adjustment"] == -config.MAX_ADJUSTMENT_PER_STEP


def test_very_cold_room(client):
    body = client.post(REC, json=payload(room_temperature=14.0)).json()
    assert body["action"] == "heat"
    assert body["anomaly_detected"] is True
    assert body["adjustment"] == config.MAX_ADJUSTMENT_PER_STEP


def test_extreme_measurement_gives_manual_review(client):
    body = client.post(REC, json=payload(room_temperature=60.0)).json()
    assert body["action"] == "manual_review"
    assert body["adjustment"] == 0.0


def test_invalid_measurement_rejected(client):
    assert client.post(REC, json=payload(room_temperature=500)).status_code == 422
    assert client.post(REC, json=payload(room_temperature="varm")).status_code == 422


def test_missing_room_temperature(client):
    data = payload()
    del data["room_temperature"]
    assert client.post(REC, json=data).status_code == 422
    assert client.post(ANOM, json=data).status_code == 422


def test_missing_forecast_is_handled(client):
    data = payload(room_temperature=25.0)
    del data["forecast_temperatures"]
    r = client.post(REC, json=data)
    assert r.status_code == 200
    assert "ingen vejrudsigt" in r.json()["explanation"]


def test_warmer_weather_ahead(client):
    body = client.post(
        REC, json=payload(room_temperature=24.0, outdoor_temperature=20.0,
                          forecast_temperatures=[25, 27, 29])
    ).json()
    assert body["action"] == "cool"
    assert "stigende" in body["explanation"]


def test_colder_weather_ahead(client):
    body = client.post(
        REC, json=payload(room_temperature=19.0, outdoor_temperature=10.0,
                          forecast_temperatures=[5, 4, 2])
    ).json()
    assert body["action"] == "heat"
    assert "faldende" in body["explanation"]


def test_adjustments_within_safety_limit(client):
    for room in [6.0, 15.0, 19.0, 22.0, 25.0, 29.0, 40.0]:
        body = client.post(REC, json=payload(room_temperature=room)).json()
        assert abs(body["adjustment"]) <= config.MAX_ADJUSTMENT_PER_STEP
        steps = body["simulation"]["steps"]
        for a, b in zip(steps, steps[1:]):
            assert abs(b - a) <= config.MAX_ADJUSTMENT_PER_STEP + 1e-9


def test_anomaly_endpoint_detects_jump(client):
    body = client.post(
        ANOM, json=payload(room_temperature=30.0, recent_room_temperatures=[22.0, 22.1])
    ).json()
    assert body["anomaly_detected"] is True
    assert body["suggested_action"] == "manual_review"


# --- Dashboard og simulering ----------------------------------------------------

def test_dashboard_page(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Hotel-temperaturstyring" in r.text


def test_simulation_endpoints(client):
    assert client.post("/api/simulation/reset", json={"season": "sommer"}).status_code == 200
    assert client.post("/api/simulation/step").status_code == 200
    state = client.get("/api/state").json()
    assert state["season"] == "sommer"
    assert len(state["rooms"]) > 0
    number = state["rooms"][0]["number"]
    detail = client.get(f"/api/rooms/{number}").json()
    assert len(detail["history"]) >= 2
    assert client.get("/api/rooms/9999").status_code == 404
    assert client.post(f"/api/rooms/{number}/scenario", json={"scenario": "sensor_fault"}).status_code == 200
    client.post("/api/simulation/step")
    alerts = client.get("/api/state").json()["alerts"]
    assert alerts
    ack = client.post(f"/api/alerts/{alerts[0]['id']}/acknowledge")
    assert ack.status_code == 200 and ack.json()["acknowledged"] is True


def test_simulation_errors(client):
    assert client.post("/api/rooms/9999/scenario", json={"scenario": "sensor_fault"}).status_code == 404
    client.post("/api/simulation/reset", json={})
    number = client.get("/api/state").json()["rooms"][0]["number"]
    assert client.post(f"/api/rooms/{number}/scenario", json={"scenario": "ufo"}).status_code == 422
    assert client.post("/api/weather", json={"scenario": "ufo"}).status_code == 422
    assert client.post("/api/alerts/9999/acknowledge").status_code == 404
    assert client.post("/api/simulation/reset", json={"season": "efterår"}).status_code == 422


def test_close_window_and_email_endpoints(client):
    client.post("/api/simulation/reset", json={})
    number = client.get("/api/state").json()["rooms"][0]["number"]
    client.post(f"/api/rooms/{number}/scenario", json={"scenario": "hvac_failure"})
    assert client.post(f"/api/rooms/{number}/scenario/stop").status_code == 200
    assert client.get(f"/api/rooms/{number}").json()["scenario"] is None
    assert client.post("/api/rooms/9999/scenario/stop").status_code == 404
    status = client.get("/api/email/status")
    assert status.status_code == 200
    assert status.json()["configured"] is False  # Testene kører altid uden mail
    assert client.post("/api/email/test").status_code == 400


def test_decision_tree_via_api(client):
    body = client.post(REC, json=payload(room_temperature=19.0, window_open=True,
                                         decision_model="decision_tree")).json()
    assert body["action"] == "off"
    assert body["models"]["decision_tree_action"] == "off"
    assert body["models"]["rules_action"] == "off"
    assert client.post(REC, json=payload(decision_model="magi")).status_code == 422


def test_model_endpoints(client):
    info = client.get("/api/models").json()
    assert "vindue_aabent" in info["decision_tree"]["tree_text"]
    assert client.post("/api/simulation/model", json={"decision_model": "decision_tree"}).status_code == 200
    assert client.get("/api/state").json()["decision_model"] == "decision_tree"
    client.post("/api/simulation/model", json={"decision_model": "rules"})
