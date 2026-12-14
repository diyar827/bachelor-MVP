"""DevSecOps: API-nøgle, sikkerheds-headere, audit-log og inputvalidering."""

import json

import pytest
from fastapi.testclient import TestClient

from app.infrastructure import security
from app.infrastructure.audit import AuditLog
from app.infrastructure.security import ApiKeySettings
from app.main import app

KEY = "test-key-123"


@pytest.fixture
def secured(monkeypatch):
    """API'et med en API-nøgle slået til."""
    monkeypatch.setattr(security, "api_keys", ApiKeySettings(key=KEY))
    monkeypatch.setattr("app.main.api_keys", security.api_keys)
    return TestClient(app)


def test_mutating_endpoint_rejects_missing_key(secured):
    res = secured.post("/api/simulation/stop")
    assert res.status_code == 401


def test_mutating_endpoint_rejects_wrong_key(secured):
    res = secured.post("/api/simulation/stop", headers={"X-API-Key": "forkert"})
    assert res.status_code == 401


def test_mutating_endpoint_accepts_correct_key(secured):
    res = secured.post("/api/simulation/stop", headers={"X-API-Key": KEY})
    assert res.status_code == 200


def test_read_and_calculation_endpoints_stay_open(secured):
    assert secured.get("/health").status_code == 200
    assert secured.get("/api/state").status_code == 200
    payload = {"room_temperature": 22, "outdoor_temperature": 10, "hour": 12}
    assert secured.post("/temperature/recommendation", json=payload).status_code == 200


def test_dashboard_gets_key_only_from_local_machine(secured):
    # TestClient kalder fra "testclient" (ikke en lokal adresse): ingen nøgle i siden
    assert KEY not in secured.get("/").text
    local = TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 50000))
    assert f'<meta name="api-key" content="{KEY}">' in local.get("/").text


def test_dashboard_key_not_leaked_to_foreign_host_name(secured):
    """DNS rebinding: et fremmed domænenavn, der peger på 127.0.0.1, får ikke nøglen."""
    rebound = TestClient(app, base_url="http://evil.example:8000", client=("127.0.0.1", 50000))
    assert KEY not in rebound.get("/").text


def test_require_api_key_refuses_start_without_key():
    with pytest.raises(RuntimeError):
        ApiKeySettings(key="", required=True)


def test_security_headers(client):
    res = client.get("/health")
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "DENY"


def test_invalid_room_number_is_rejected(client):
    assert client.get("/api/rooms/101;DROP/settings").status_code in (404, 422)
    assert client.post("/api/rooms/%3Cscript%3E/check-in").status_code == 422


def test_audit_log_writes_json_lines(tmp_path):
    log = AuditLog(path=tmp_path / "audit.jsonl", enabled=True)
    log.record("api_call", method="POST", path="/api/x", status=401, authorized=False)
    entry = json.loads((tmp_path / "audit.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert entry["event"] == "api_call" and entry["status"] == 401 and entry["authorized"] is False
    assert "time" in entry


def test_api_calls_are_audited(secured, monkeypatch, tmp_path):
    log = AuditLog(path=tmp_path / "audit.jsonl", enabled=True)
    monkeypatch.setattr("app.main.audit_log", log)
    secured.post("/api/simulation/stop")
    secured.post("/api/simulation/stop", headers={"X-API-Key": KEY})
    entries = [json.loads(x) for x in (tmp_path / "audit.jsonl").read_text().splitlines()]
    assert [e["status"] for e in entries] == [401, 200]
    assert [e["authorized"] for e in entries] == [False, True]
    assert KEY not in (tmp_path / "audit.jsonl").read_text()  # Nøglen logges aldrig
