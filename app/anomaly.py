"""Del 2: Detektion og håndtering af temperaturanomalier.

Systemet registrerer anomalien, foreslår en SIKKER handling og opretter en advarsel.
Det udfører aldrig selv risikable handlinger: ved mistanke om sensorfejl eller
defekt anlæg er handlingen altid 'manual_review', og setpointet ændres ikke.

Svingninger ('oscillation') er en advarsel, ikke en sensorfejl: temperaturen pendler op og
ned, mens anlægget kører. Den forslåede handling er 'maintain' (rør ikke ved setpointet);
agentens regel R7 (app/agent.py) står for den videre, afgrænsede afhjælpning.
"""

from typing import List, Optional

from app import config
from app.infrastructure.log import get_logger
from app.schemas import AnomalyResult

logger = get_logger()


def direction_changes(readings: List[float], min_step: float = config.OSC_MIN_STEP) -> int:
    """Tæl hvor mange gange målingerne skifter retning (op → ned eller ned → op).

    Ændringer mindre end min_step regnes som sensorstøj og springes over.
    """
    changes, last_sign = 0, 0
    for a, b in zip(readings, readings[1:]):
        diff = b - a
        if abs(diff) < min_step:
            continue
        sign = 1 if diff > 0 else -1
        if last_sign and sign != last_sign:
            changes += 1
        last_sign = sign
    return changes


def is_oscillating(
    readings: List[float],
    min_changes: int = config.OSC_MIN_DIRECTION_CHANGES,
    min_amplitude: float = config.OSC_MIN_AMPLITUDE,
) -> bool:
    """Svinger målingerne? Kræver både nok retningsskift og et stort nok udsving."""
    if len(readings) < min_changes + 2:
        return False
    amplitude = max(readings) - min(readings)
    return amplitude >= min_amplitude and direction_changes(readings) >= min_changes


def detect(
    room: float,
    recent: Optional[List[float]] = None,
    hvac_active_minutes: int = 0,
    hvac_mode: Optional[str] = None,
    hvac_running: bool = False,
    oscillation_window: Optional[List[float]] = None,
) -> AnomalyResult:
    """Find anomalier i en måling.

    recent: seneste målinger (ældste først), som dækker perioden anlægget har kørt.
    hvac_mode: 'heat' eller 'cool', hvis anlægget aktuelt varmer/køler.
    hvac_running: anlægget har kørt (ikke slukket/sat på pause) i hele svingningsvinduet.
    oscillation_window: målinger (ældste først) fra den seneste time, mens anlægget kørte.
        Udelades den, bruges `recent`.
    """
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

    # 3) Temperaturen reagerer ikke, selvom anlægget har kørt længe.
    #    Kendes retningen (heat/cool), skal temperaturen bevæge sig den vej;
    #    ellers kræves blot, at den har ændret sig.
    if hvac_active_minutes >= config.STUCK_MINUTES and len(readings) >= 3:
        change = readings[-1] - readings[0]
        if hvac_mode == "heat":
            stuck = change <= config.STUCK_RANGE
        elif hvac_mode == "cool":
            stuck = change >= -config.STUCK_RANGE
        else:
            stuck = max(readings) - min(readings) <= config.STUCK_RANGE
        if stuck:
            types.append("no_response")
            alerts.append(
                f"Temperaturen reagerer ikke, selvom anlægget har været aktivt i "
                f"{hvac_active_minutes} min – mulig fejl på anlæg eller sensor, eller et åbent vindue."
            )

    sensor_problem = bool(types)

    # 4) Svingninger – kun når anlægget kører, og målingerne i øvrigt ser troværdige ud.
    #    Sensorfejl, spring og urealistiske målinger går forud og giver manual_review.
    if not sensor_problem and hvac_running:
        window = list(recent if oscillation_window is None else oscillation_window) + [room]
        if is_oscillating(window):
            types.append("oscillation")
            alerts.append(
                f"Temperaturen svinger: {direction_changes(window)} retningsskift og "
                f"{max(window) - min(window):.1f} °C udsving inden for den seneste time, "
                "mens anlægget kører."
            )

    # 5) Meget koldt / meget varmt (kun hvis målingen ser troværdig ud)
    if not sensor_problem:
        if room < config.VERY_COLD:
            types.append("very_cold")
            alerts.append(f"Værelset er meget koldt ({room} °C).")
        elif room > config.VERY_HOT:
            types.append("very_hot")
            alerts.append(f"Værelset er meget varmt ({room} °C).")

    if sensor_problem:
        severity, action = "critical", "manual_review"
    elif types:
        severity = "warning"
        if "very_cold" in types:
            action = "heat"
        elif "very_hot" in types:
            action = "cool"
        else:
            action = "maintain"  # Kun svingninger: rør ikke ved setpointet (R7 tager over)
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
