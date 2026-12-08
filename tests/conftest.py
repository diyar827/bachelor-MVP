import os

# Testene må aldrig sende rigtige mails, heller ikke hvis .env er udfyldt.
os.environ["ALERT_EMAIL_DISABLED"] = "1"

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
