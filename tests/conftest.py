import os

# Testene må aldrig sende rigtige mails, heller ikke hvis .env er udfyldt.
os.environ["ALERT_EMAIL_DISABLED"] = "1"
# API-nøglen slås fra i de almindelige tests (tests/test_security.py tester den for sig),
# så en API_KEY i en lokal .env ikke får testene til at fejle.
os.environ["API_KEY"] = ""
os.environ.pop("REQUIRE_API_KEY", None)
# Audit-loggen skrives til en midlertidig fil i stedet for logs/audit.jsonl
import tempfile  # noqa: E402

os.environ["AUDIT_LOG_FILE"] = os.path.join(tempfile.mkdtemp(prefix="audit-"), "audit.jsonl")

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


def payload(**overrides):
    """Et normalt standard-input, som de enkelte tests kan ændre i."""
    data = {
        "room_temperature": 22.0,
        "outdoor_temperature": 15.0,
        "forecast_temperatures": [15.0, 15.0, 15.0],
        "hour": 14,
        "occupied": True,
        "target_temperature": 22.0,
    }
    data.update(overrides)
    return data
