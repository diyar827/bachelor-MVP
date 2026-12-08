"""Del 3: Simpel ML-baseret temperaturanbefaling.

PROTOTYPE – IKKE EN PRODUKTIONSKLAR AI-MODEL.
Der findes ingen rigtige historiske data i MVP'en, så modellen trænes på et lille
syntetisk datasæt, der genereres ved opstart. Formålet er kun at vise, hvordan en
ML-komponent kan indgå i løsningen.

Modellen (lineær regression) forudsiger en lille korrektion (offset) til
komforttemperaturen ud fra:
- aktuel rumtemperatur
- aktuel udetemperatur
- forventet udetemperatur (gennemsnit af vejrudsigten)
- tidspunkt (time på døgnet, kodet som sin/cos)
"""

import math
from typing import List, Optional, Tuple

import numpy as np
from sklearn.linear_model import LinearRegression

MODEL_NOTE = (
    "ML-komponenten er en prototype trænet på syntetiske data og er ikke en "
    "produktionsklar AI-model."
)
MAX_OFFSET = 1.5  # Modellen må højst flytte komforttemperaturen ±1,5 °C


def _features(room: float, outdoor: float, forecast_mean: float, hour: int) -> List[float]:
    angle = 2 * math.pi * hour / 24
    return [room, outdoor, forecast_mean, math.sin(angle), math.cos(angle)]


def generate_synthetic_data(n: int = 500, seed: int = 42):
    """Lav et syntetisk datasæt.

    Den 'sande' sammenhæng (som modellen skal lære) er en simpel antagelse:
    - Om natten foretrækkes op til 1 °C lavere temperatur.
    - Stiger udetemperaturen, sænkes setpointet lidt (forkøling), og omvendt.
    - Lidt støj for at efterligne virkelige data.
    """
    rng = np.random.default_rng(seed)
    room = rng.uniform(15, 30, n)
    outdoor = rng.uniform(-10, 35, n)
    forecast = outdoor + rng.normal(0, 4, n)
    hour = rng.integers(0, 24, n)

    # Natteffekt som glat kurve: -1 °C ved midnat, 0 °C ved middag
    night_effect = -0.5 * (1 + np.cos(2 * np.pi * hour / 24))
    offset = night_effect - 0.1 * (forecast - outdoor) + rng.normal(0, 0.2, n)

    X = np.array([_features(r, o, f, h) for r, o, f, h in zip(room, outdoor, forecast, hour)])
    return X, offset


class TemperatureModel:
    """Indpakning af en lineær regressionsmodel trænet på syntetiske data."""

    def __init__(self) -> None:
        X, y = generate_synthetic_data()
        self.model = LinearRegression().fit(X, y)
        self.r2 = float(self.model.score(X, y))

    def recommend(
        self,
        room: float,
        outdoor: float,
        forecast: Optional[List[float]],
        hour: int,
        target: float,
    ) -> Tuple[float, float]:
        """Returnér (anbefalet temperatur, confidence 0-1)."""
        forecast_mean = sum(forecast) / len(forecast) if forecast else outdoor
        offset = float(self.model.predict([_features(room, outdoor, forecast_mean, hour)])[0])
        offset = max(-MAX_OFFSET, min(MAX_OFFSET, offset))

        confidence = self.r2
        if not forecast:
            confidence *= 0.8  # Mindre sikker uden vejrudsigt
        if not (15 <= room <= 30 and -10 <= outdoor <= 35):
            confidence *= 0.6  # Uden for det område modellen er trænet på
        return round(target + offset, 1), round(confidence, 2)


# Én delt instans, der trænes når modulet indlæses
model = TemperatureModel()
