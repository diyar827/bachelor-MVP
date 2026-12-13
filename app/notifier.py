"""Sender en e-mail, hver gang der opstår en ny alarm.

Opsætningen læses fra filen .env (se .env.example) eller fra miljøvariabler.
Er mailen ikke sat op, logges alarmerne blot, og prototypen kører videre som normalt.

Mails sendes i en baggrundstråd, så simuleringen ikke venter på mailserveren.
For at undgå spam sendes én mail pr. ny alarm (samme alarm gentages ikke, før den er
kvitteret), og der sendes højst ALERT_EMAIL_MAX_PER_MINUTE mails pr. minut.
"""

import os
import queue
import smtplib
import threading
import time
from collections import deque
from dataclasses import dataclass
from email.message import EmailMessage
from pathlib import Path
from typing import Callable, Deque, Dict, List, Optional

from app.logging_config import get_logger

logger = get_logger()

# on_result(status, detalje): status er "sent", "failed" eller "skipped"
ResultCallback = Callable[[str, Optional[str]], None]
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def read_env_file(path: Path = ENV_FILE) -> Dict[str, str]:
    """Læs en simpel .env-fil med linjer som NØGLE=værdi."""
    values: Dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


@dataclass
class EmailSettings:
    host: str = ""
    port: int = 587
    user: str = ""
    password: str = ""
    sender: str = ""
    recipients: List[str] = None
    max_per_minute: int = 10
    disabled: bool = False

    @property
    def configured(self) -> bool:
        return not self.disabled and all(
            [self.host, self.user, self.password, self.sender, self.recipients]
        )

    @classmethod
    def load(cls) -> "EmailSettings":
        values = read_env_file()
        values.update({k: v for k, v in os.environ.items() if k.startswith(("SMTP_", "ALERT_EMAIL_"))})
        recipients = [r.strip() for r in values.get("ALERT_EMAIL_TO", "").split(",") if r.strip()]
        return cls(
            host=values.get("SMTP_HOST", ""),
            port=int(values.get("SMTP_PORT", "587") or 587),
            user=values.get("SMTP_USER", ""),
            password=values.get("SMTP_PASSWORD", ""),
            sender=values.get("ALERT_EMAIL_FROM", "") or values.get("SMTP_USER", ""),
            recipients=recipients,
            max_per_minute=int(values.get("ALERT_EMAIL_MAX_PER_MINUTE", "10") or 10),
            # Bruges af testene, så de aldrig sender rigtige mails
            disabled=values.get("ALERT_EMAIL_DISABLED", "") == "1",
        )


def smtp_send(settings: EmailSettings, message: EmailMessage) -> None:
    """Send én mail via SMTP med STARTTLS (bruges af Microsoft 365, Gmail m.fl.)."""
    with smtplib.SMTP(settings.host, settings.port, timeout=20) as server:
        server.starttls()
        server.login(settings.user, settings.password)
        server.send_message(message)


class EmailNotifier:
    def __init__(
        self,
        settings: Optional[EmailSettings] = None,
        sender: Callable[[EmailSettings, EmailMessage], None] = smtp_send,
    ):
        self.settings = settings or EmailSettings.load()
        self.send_function = sender
        self.queue: "queue.Queue[EmailMessage]" = queue.Queue()
        self.sent_times: Deque[float] = deque()
        self.sent = 0
        self.skipped = 0
        self.last_error: Optional[str] = None
        self.worker: Optional[threading.Thread] = None
        self._watchers: Dict[int, tuple] = {}
        if self.settings.configured:
            logger.info("MAIL slået til: alarmer sendes til %s", ", ".join(self.settings.recipients))
        else:
            logger.info("MAIL ikke sat op (.env): alarmer bliver kun logget")

    # --- Offentlige metoder --------------------------------------------------------

    def notify_alert(self, alert, room=None, on_result: Optional[ResultCallback] = None) -> bool:
        """Læg en mail om en ny alarm i kø. Returnerer True, hvis den blev sat i kø.

        on_result(status, detalje) kaldes, når mailen er sendt ("sent", modtagere),
        fejlet ("failed", fejlbesked) eller sprunget over ("skipped", årsag). Hotellet
        bruger det til at skrive mail-hændelser i den fælles hændelseslog.
        """
        watched = self._watchers.pop(id(alert), None)
        if on_result is None and watched is not None and watched[0] is alert:
            on_result = watched[1]
        if not self.settings.configured:
            return False
        if not self._within_rate_limit():
            self.skipped += 1
            logger.warning("MAIL springes over for alarm #%s (grænse pr. minut nået)", alert.id)
            self._callback(on_result, "skipped",
                           f"Grænsen på {self.settings.max_per_minute} mails pr. minut er nået.")
            return False
        self._enqueue(self._build_alert_message(alert, room), on_result)
        return True

    def watch(self, alert, on_result: ResultCallback) -> None:
        """Registrér, hvem der vil have besked om mailen til `alert` (sendt/fejlet/sprunget over).

        Alternativ til on_result-argumentet, så notify_alert(alert, room) bevarer sin signatur.
        """
        self._watchers[id(alert)] = (alert, on_result)

    def send_test(self) -> None:
        """Send en testmail med det samme (bruges af knappen i dashboardet)."""
        if not self.settings.configured:
            raise RuntimeError("Mail er ikke sat op. Udfyld filen .env og genstart.")
        message = self._new_message(
            "[Hotel-prototype] Testmail",
            "Mail-opsætningen virker. Alarmer fra hotel-prototypen sendes til denne adresse.",
        )
        try:
            self.send_function(self.settings, message)
            self.sent += 1
            self.last_error = None
        except Exception as exc:  # noqa: BLE001 - vis fejlen i dashboardet
            self.last_error = str(exc)
            raise

    def status(self) -> dict:
        return {
            "configured": self.settings.configured,
            "recipients": self.settings.recipients or [],
            "sender": self.settings.sender,
            "sent": self.sent,
            "skipped": self.skipped,
            "last_error": self.last_error,
        }

    # --- Internt -----------------------------------------------------------------

    def _within_rate_limit(self) -> bool:
        now = time.monotonic()
        while self.sent_times and now - self.sent_times[0] > 60:
            self.sent_times.popleft()
        if len(self.sent_times) >= self.settings.max_per_minute:
            return False
        self.sent_times.append(now)
        return True

    def _new_message(self, subject: str, body: str) -> EmailMessage:
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = self.settings.sender
        message["To"] = ", ".join(self.settings.recipients)
        message.set_content(body)
        return message

    def _build_alert_message(self, alert, room=None) -> EmailMessage:
        level = "Advarsel" if alert.severity == "warning" else "Kritisk"
        lines = [
            f"{level}: ny alarm på værelse {alert.room}",
            "",
            alert.message,
            "",
            f"Tidspunkt (simuleret): {alert.time}",
            f"Alarmtype: {alert.type}",
        ]
        if room is not None:
            lines += [
                f"Målt temperatur: {room.reading:.1f} °C",
                f"Systemets handling: {room.action}",
            ]
        lines += [
            "",
            "Kvittér for alarmen i dashboardet: http://127.0.0.1:8000",
            "",
            "Denne mail er sendt af en prototype med simulerede data.",
        ]
        return self._new_message(f"[Hotel-alarm] Værelse {alert.room}: {level.lower()}", "\n".join(lines))

    @staticmethod
    def _callback(on_result: Optional[ResultCallback], status: str, detail: Optional[str]) -> None:
        if on_result is None:
            return
        try:
            on_result(status, detail)
        except Exception as exc:  # noqa: BLE001 - logning må aldrig stoppe mails
            logger.error("MAIL: kunne ikke logge resultatet: %s", exc)

    def _enqueue(self, message: EmailMessage, on_result: Optional[ResultCallback] = None) -> None:
        self.queue.put((message, on_result))
        if self.worker is None or not self.worker.is_alive():
            self.worker = threading.Thread(target=self._work, daemon=True)
            self.worker.start()

    def _work(self) -> None:
        while True:
            try:
                message, on_result = self.queue.get(timeout=5)
            except queue.Empty:
                return
            try:
                self.send_function(self.settings, message)
                self.sent += 1
                self.last_error = None
                logger.info("MAIL sendt: %s", message["Subject"])
                self._callback(on_result, "sent", ", ".join(self.settings.recipients))
            except Exception as exc:  # noqa: BLE001 - fejl må ikke stoppe simuleringen
                self.last_error = str(exc)
                logger.error("MAIL kunne ikke sendes: %s", exc)
                self._callback(on_result, "failed", f"Mailen kunne ikke sendes: {exc}")


notifier = EmailNotifier()
