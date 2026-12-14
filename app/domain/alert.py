"""Entiteten Alert: en alarm eller en sag "Kræver tekniker" (R8).

En entitet har en identitet (id), der er den samme hele dens levetid, også når
tilstanden ændres (fx når der kvitteres for alarmen).
"""

from dataclasses import dataclass
from typing import Optional

# Anomalier, der "kun" er advarsler. Alle andre alarmtyper er kritiske.
WARNING_TYPES = ("very_cold", "very_hot", "oscillation")


def severity_for(alert_type: str) -> str:
    """Domæneregel: hvor alvorlig er en alarm af denne type?"""
    return "warning" if alert_type in WARNING_TYPES else "critical"


@dataclass
class Alert:
    id: int
    room: str
    time: str
    type: str
    severity: str
    message: str
    acknowledged: bool = False
    # Kun for sager "Kræver tekniker" (R8):
    cause: Optional[str] = None       # Årsag
    attempted: Optional[str] = None   # Hvad automatikken har forsøgt
    suggestion: Optional[str] = None  # Forslag til teknikeren

    def acknowledge(self) -> None:
        """En medarbejder har set alarmen. Det kan ikke fortrydes."""
        self.acknowledged = True

    def is_open_for(self, room: str, alert_type: Optional[str] = None) -> bool:
        """Er alarmen åben for værelset (og evt. af en bestemt type)?"""
        return (
            not self.acknowledged and self.room == room
            and (alert_type is None or self.type == alert_type)
        )
