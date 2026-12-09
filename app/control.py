"""Del 1: Regelbaseret temperaturstyring under normale forhold.

Reglerne:
1. Sammenlign rumtemperatur med ønsket temperatur.
2. Inden for tolerancen (±1 °C) gøres intet – det undgår konstante små reguleringer.
3. Er vinduet åbent, slukkes varme/køling for at spare energi.
4. Vejrudsigten kan udløse en lille forebyggende regulering, hvis udetemperaturen
   ændrer sig markant i de kommende timer.
5. Ændringen begrænses altid til sikkerhedsgrænsen pr. step.
"""

from dataclasses import dataclass
from typing import List, Optional

from app import config


@dataclass
class ControlDecision:
    action: str          # heat, cool, maintain eller off
    adjustment: float    # Ønsket ændring af setpoint i dette step (°C)
    reason: str


def forecast_trend(outdoor: float, forecast: Optional[List[float]]) -> float:
    """Forskel mellem gennemsnitlig forventet og aktuel udetemperatur (+ = varmere)."""
    if not forecast:
        return 0.0
    return sum(forecast) / len(forecast) - outdoor


def clamp_adjustment(value: float) -> float:
    """Sikkerhedsgrænse: ændringen må aldrig overstige MAX_ADJUSTMENT_PER_STEP."""
    limit = config.MAX_ADJUSTMENT_PER_STEP
    return round(max(-limit, min(limit, value)), 1)


def decide(
    room: float,
    target: float,
    outdoor: float,
    forecast: Optional[List[float]] = None,
    occupied: bool = True,
    window_open: bool = False,
    tolerance: Optional[float] = None,
) -> ControlDecision:
    """Beslut om der skal køles, varmes, holdes uændret eller slukkes."""
    if window_open:
        # Det giver ingen mening at varme/køle for åbent vindue: sluk og spar energi.
        return ControlDecision(
            "off", 0.0,
            "Vinduet er åbent, så varme og køling slukkes for at spare energi.",
        )
    if tolerance is None:
        tolerance = config.TOLERANCE if occupied else config.UNOCCUPIED_TOLERANCE
    diff = room - target                      # + = for varmt, - = for koldt
    trend = forecast_trend(outdoor, forecast)
    warming = trend >= config.FORECAST_TREND_THRESHOLD
    cooling = trend <= -config.FORECAST_TREND_THRESHOLD

    if diff > tolerance:
        adjustment = -diff
        reason = f"Værelset er {diff:.1f} °C over den anbefalede temperatur"
        if cooling:
            # Udeluften bliver koldere og hjælper selv med at køle: køl mindre.
            adjustment /= 2
            reason += ", men vejrudsigten viser faldende udetemperatur, så der køles mindre"
        elif warming:
            reason += ", og vejrudsigten viser stigende udetemperatur"
        return ControlDecision("cool", clamp_adjustment(adjustment), reason + ".")

    if diff < -tolerance:
        adjustment = -diff
        reason = f"Værelset er {abs(diff):.1f} °C under den anbefalede temperatur"
        if warming:
            adjustment /= 2
            reason += ", men vejrudsigten viser stigende udetemperatur, så der varmes mindre"
        elif cooling:
            reason += ", og vejrudsigten viser faldende udetemperatur"
        return ControlDecision("heat", clamp_adjustment(adjustment), reason + ".")

    # Inden for tolerancen: kun forebyggende regulering ved markant vejrskifte.
    if warming and diff > 0:
        return ControlDecision(
            "cool", -0.5,
            "Temperaturen er inden for tolerancen, men det bliver markant varmere udenfor, "
            "så der forkøles en smule.",
        )
    if cooling and diff < 0:
        return ControlDecision(
            "heat", 0.5,
            "Temperaturen er inden for tolerancen, men det bliver markant koldere udenfor, "
            "så der forvarmes en smule.",
        )
    return ControlDecision(
        "maintain", 0.0,
        f"Temperaturen er inden for ±{tolerance:g} °C af den anbefalede temperatur.",
    )
