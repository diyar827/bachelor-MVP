"""Tests af mail ved alarmer. Der sendes aldrig rigtige mails: SMTP erstattes af en liste."""

import time

from app.hotel import Alert, Hotel
from app.infrastructure.email_notifier import EmailNotifier, EmailSettings, read_env_file


def make_notifier(max_per_minute=10):
    sent = []
    settings = EmailSettings(
        host="smtp.example.com", port=587, user="afsender@example.com", password="hemmelig",
        sender="afsender@example.com", recipients=["modtager@example.com"],
        max_per_minute=max_per_minute,
    )
    return EmailNotifier(settings, sender=lambda s, m: sent.append(m)), sent


def wait_for(sent, count):
    for _ in range(50):
        if len(sent) >= count:
            return
        time.sleep(0.02)


def alert(i=1):
    return Alert(id=i, room="104", time="08-12 10:00", type="very_cold",
                 severity="warning", message="Værelset er meget koldt (15.0 °C).")


def test_not_configured_sends_nothing():
    n = EmailNotifier(EmailSettings(), sender=lambda s, m: None)
    assert not n.settings.configured
    assert n.notify_alert(alert()) is False


def test_alert_mail_content():
    n, sent = make_notifier()
    assert n.notify_alert(alert())
    wait_for(sent, 1)
    msg = sent[0]
    assert msg["To"] == "modtager@example.com"
    assert msg["From"] == "afsender@example.com"
    assert "104" in msg["Subject"]
    assert "meget koldt" in msg.get_content()


def test_rate_limit_prevents_spam():
    n, sent = make_notifier(max_per_minute=3)
    results = [n.notify_alert(alert(i)) for i in range(5)]
    assert results == [True, True, True, False, False]
    wait_for(sent, 3)
    assert len(sent) == 3
    assert n.status()["skipped"] == 2


def test_send_error_is_recorded_not_raised():
    def failing(settings, message):
        raise OSError("forbindelse afvist")
    n = EmailNotifier(make_notifier()[0].settings, sender=failing)
    n.notify_alert(alert())
    for _ in range(50):
        if n.last_error:
            break
        time.sleep(0.02)
    assert "afvist" in n.last_error


def test_read_env_file(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# kommentar\nSMTP_HOST=smtp.office365.com\nALERT_EMAIL_TO = a@b.dk \n\n")
    values = read_env_file(env)
    assert values == {"SMTP_HOST": "smtp.office365.com", "ALERT_EMAIL_TO": "a@b.dk"}


def test_hotel_sends_one_mail_per_new_alert(monkeypatch):
    n, sent = make_notifier()
    monkeypatch.setattr("app.infrastructure.event_handlers.notifier", n)
    h = Hotel(["101", "102"])
    for _ in range(6):
        h.step()
    h.set_window("101", True)
    for _ in range(20):
        h.step()
    wait_for(sent, len(h.alerts))
    assert len(h.alerts) >= 1
    assert len(sent) == len(h.alerts)  # Én mail pr. alarm, ingen gentagelser
