"""Del 2: Detektion og håndtering af temperaturanomalier.

Systemet registrerer anomalien, foreslår en SIKKER handling og opretter en advarsel.
Det udfører aldrig selv risikable handlinger: ved mistanke om sensorfejl eller
defekt anlæg er handlingen altid 'manual_review', og setpointet ændres ikke.
"""

from typing import List, Optional

from app import config
from app.logging_config import get_logger
from app.schemas import AnomalyResult

logger = get_logger()


def detect(
    room: float,
    recent: Optional[List[float]] = None,
    hvac_active_minutes: int = 0,
) -> AnomalyResult:
    recent = list(recent or [])
    readings = recent + [room]
    types: List[str] = []
    alerts: List[str] = []

    # 1) Urealistisk måling – sandsynligvis sensorfejl
    if room < config.SENSOR_MIN or room > config.SENSOR_MAX:
        types.append("sensor_out_of_range")
        alerts.append(f"Urealistisk rumtemperatur ({room} °C) – kontrollér sensoren.")

    # 2) Pludselig ændring mellem to målinger
    jumps = [abs(b - a) for a, b in zip(readings, readings[1:])]
    if jumps and max(jumps) > config.MAX_JUMP:
        types.append("sudden_change")
        alerts.append(
            f"Pludselig temperaturændring på {max(jumps):.1f} °C mellem to målinger – mulig sensorfejl."
        )

    # 3) Temperaturen flytter sig ikke, selvom anlægget har kørt længe
    if hvac_active_minutes >= config.STUCK_MINUTES and len(readings) >= 3:
        if max(readings) - min(readings) <= config.STUCK_RANGE:
            types.append("no_response")
            alerts.append(
                f"Temperaturen har ikke ændret sig, selvom anlægget har været aktivt i "
                f"{hvac_active_minutes} min – mulig fejl på anlæg eller sensor."
            )

    sensor_problem = bool(types)

    # 4) Meget koldt / meget varmt (kun hvis målingen ser troværdig ud)
    if not sensor_problem:
        if room < config.VERY_COLD:
            types.append("very_cold")
            alerts.append(f"Værelset er meget koldt ({room} °C). Der varmes gradvist op.")
        elif room > config.VERY_HOT:
            types.append("very_hot")
            alerts.append(f"Værelset er meget varmt ({room} °C). Der køles gradvist ned.")

    if sensor_problem:
        severity, action = "critical", "manual_review"
    elif types:
        severity = "warning"
        action = "heat" if "very_cold" in types else "cool"
    else:
        severity, action = "none", "maintain"

    if types:
        logger.warning("ANOMALI %s room=%s action=%s", types, room, action)

    return AnomalyResult(
        anomaly_detected=bool(types),
        anomaly_types=types,
        severity=severity,
        suggested_action=action,
        alerts=alerts,
    )
