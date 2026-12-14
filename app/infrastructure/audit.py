"""Audit-log: én JSON-linje pr. vigtig hændelse i logs/audit.jsonl.

Hvad der logges:
- alarmer og sager "Kræver tekniker" (fra domæne-events)
- kvitteringer for alarmer
- alle kald til API'et, der ændrer noget (metode, sti, statuskode, klient og om
  API-nøglen blev godkendt), også afviste kald

Der logges aldrig hemmeligheder (API-nøgle, SMTP-adgangskode).
Filen roteres ved 1 MB, og der gemmes 5 gamle filer.

Miljøvariabler:
  AUDIT_LOG_FILE      sti til filen (standard: logs/audit.jsonl)
  AUDIT_LOG_DISABLED  sæt til 1 for at slå audit-loggen fra
"""

import json
import logging
import os
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Optional

DEFAULT_FILE = Path(__file__).resolve().parents[2] / "logs" / "audit.jsonl"


class AuditLog:
    def __init__(self, path: Optional[Path] = None, enabled: Optional[bool] = None):
        if enabled is None:
            enabled = os.environ.get("AUDIT_LOG_DISABLED", "") != "1"
        self.enabled = enabled
        self.path = Path(path or os.environ.get("AUDIT_LOG_FILE") or DEFAULT_FILE)
        self._logger: Optional[logging.Logger] = None

    def _get_logger(self) -> logging.Logger:
        if self._logger is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            logger = logging.getLogger(f"audit.{self.path}")
            logger.propagate = False  # Audit-linjer skal kun i filen, ikke i konsollen
            logger.setLevel(logging.INFO)
            if not logger.handlers:
                handler = RotatingFileHandler(self.path, maxBytes=1_000_000, backupCount=5, encoding="utf-8")
                handler.setFormatter(logging.Formatter("%(message)s"))
                logger.addHandler(handler)
            self._logger = logger
        return self._logger

    def record(self, event: str, **fields: Any) -> None:
        """Skriv én hændelse som en JSON-linje."""
        if not self.enabled:
            return
        entry = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": event}
        entry.update({k: v for k, v in fields.items() if v is not None})
        try:
            self._get_logger().info(json.dumps(entry, ensure_ascii=False, default=str))
        except OSError:
            # Kan filen ikke skrives (fx skrivebeskyttet mappe), må styringen ikke stoppe.
            self.enabled = False


audit_log = AuditLog()
