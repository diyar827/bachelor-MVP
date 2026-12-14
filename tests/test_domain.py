"""DDD: value objects, entiteter, domæne-events og repository."""

import math
from dataclasses import FrozenInstanceError

import pytest

from app import config
from app.domain.alert import Alert, severity_for
from app.domain.events import AlertAcknowledged, AlertRaised, EventBus, TechnicianCaseOpened
from app.domain.value_objects import RoomNumber, Setpoint, Temperature
from app.hotel import TECHNICIAN_ALERT, Hotel


def test_temperature_rejects_impossible_values():
    for bad in (math.nan, math.inf, -80.0, 150.0):
        with pytest.raises(ValueError):
            Temperature(bad)
    assert Temperature(24.0).difference(Temperature(22.0)) == 2.0


def test_value_objects_are_immutable_and_compared_by_value():
    t = Temperature(21.5)
    with pytest.raises(FrozenInstanceError):
        t.celsius = 30  # type: ignore[misc]
    assert Temperature(21.5) == t
    assert RoomNumber("101") == RoomNumber("101")


def test_setpoint_stays_within_automation_limits():
    assert Setpoint.within_automation_limits(30).celsius == config.AUTO_MAX_SETPOINT
    assert Setpoint.within_automation_limits(5).celsius == config.AUTO_MIN_SETPOINT
    with pytest.raises(ValueError):
        Setpoint(config.AUTO_MAX_SETPOINT + 1)


@pytest.mark.parametrize("bad", ["", "../etc", "1 01", "<script>", "a" * 20])
def test_room_number_validation(bad):
    with pytest.raises(ValueError):
        RoomNumber(bad)


def test_alert_entity_rules():
    alert = Alert(1, "101", "08-12 06:00", "very_cold", severity_for("very_cold"), "Koldt")
    assert alert.severity == "warning"
    assert severity_for("sensor_fault") == "critical"
    assert alert.is_open_for("101", "very_cold")
    alert.acknowledge()
    assert not alert.is_open_for("101")


def recording_bus():
    bus, seen = EventBus(), []
    for event_type in (AlertRaised, TechnicianCaseOpened, AlertAcknowledged):
        bus.subscribe(event_type, seen.append)
    return bus, seen


def test_hotel_publishes_domain_events():
    bus, seen = recording_bus()
    h = Hotel(["101"], events=bus)
    room = h.rooms.get("101")
    h.raise_alert(room, "very_cold", "Koldt")
    h.require_technician(room, "Årsag", "Forsøgt", "Forslag")
    h.acknowledge(h.alerts[0].id)
    kinds = [type(e).__name__ for e in seen]
    assert kinds == ["AlertRaised", "TechnicianCaseOpened", "AlertAcknowledged"]
    assert seen[1].alert.type == TECHNICIAN_ALERT


def test_failing_listener_does_not_stop_the_domain():
    bus = EventBus()
    bus.subscribe(AlertRaised, lambda e: (_ for _ in ()).throw(RuntimeError("mail nede")))
    errors = []
    h = Hotel(["101"], events=bus)
    h.events.publish(AlertRaised(None), on_error=errors.append)
    h.raise_alert(h.rooms.get("101"), "very_hot", "Varmt")  # Må ikke kaste en fejl
    assert len(errors) == 1 and len(h.alerts) == 1


def test_room_repository():
    h = Hotel(["101", "102"])
    assert h.rooms.numbers() == ["101", "102"]
    assert h.rooms.get("101").number == "101"
    assert h.rooms.get("999") is None
    assert len(list(h.rooms.all())) == 2


def test_hotel_rejects_invalid_room_numbers():
    with pytest.raises(ValueError):
        Hotel(["101", "../x"])
