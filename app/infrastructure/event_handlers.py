"""Forbinder domæne-events med infrastrukturen (mail og audit-log).

Domænet (app/hotel.py) udgiver events. Her bestemmes, hvad der sker bagefter.
"""

from app.domain.events import AlertAcknowledged, AlertRaised, EventBus, TechnicianCaseOpened
from app.infrastructure.audit import audit_log
from app.infrastructure.email_notifier import notifier
from app.infrastructure.log import get_logger

logger = get_logger()


def send_alert_mail(event: AlertRaised) -> None:
    if event.notify:
        notifier.notify_alert(event.alert, event.room)


def send_technician_mail(event: TechnicianCaseOpened) -> None:
    notifier.notify_alert(event.alert, event.room)


def audit_alert(event: AlertRaised) -> None:
    a = event.alert
    audit_log.record("alert_raised", alert_id=a.id, room=a.room, type=a.type,
                     severity=a.severity, sim_time=a.time)


def audit_technician_case(event: TechnicianCaseOpened) -> None:
    a = event.alert
    audit_log.record("technician_case_opened", alert_id=a.id, room=a.room, cause=a.cause,
                     attempted=a.attempted, sim_time=a.time)


def audit_acknowledged(event: AlertAcknowledged) -> None:
    a = event.alert
    audit_log.record("alert_acknowledged", alert_id=a.id, room=a.room, type=a.type,
                     room_unlocked=event.room_unlocked)


def log_handler_error(exc: Exception) -> None:
    logger.error("Fejl i en event-lytter (styringen fortsætter): %s", exc)


def register_default_handlers(bus: EventBus) -> EventBus:
    bus.subscribe(AlertRaised, send_alert_mail)
    bus.subscribe(AlertRaised, audit_alert)
    bus.subscribe(TechnicianCaseOpened, send_technician_mail)
    bus.subscribe(TechnicianCaseOpened, audit_technician_case)
    bus.subscribe(AlertAcknowledged, audit_acknowledged)
    return bus
