"""Beslutningstræ, der vælger en HANDLING (heat, cool, maintain eller off).

PROTOTYPE – IKKE EN PRODUKTIONSKLAR AI-MODEL.

Forskellen på de to ML-modeller i prototypen:
- Lineær regression (ml_model.py) forudsiger et TAL: den anbefalede temperatur.
- Beslutningstræet (denne fil) forudsiger en KATEGORI: hvad anlægget skal gøre.
  Et træ er let at forklare, fordi hver beslutning er en række ja/nej-spørgsmål,
  fx "Er vinduet åbent? Ja → sluk anlægget".

Træet trænes på et syntetisk datasæt, der efterligner "historiske beslutninger" fra
en erfaren driftsleder. Ud over de almindelige regler sparer driftslederen strøm:
- Vinduet er åbent → sluk varme/køling.
- Værelset er ledigt om natten og ikke for koldt → sluk.
Træet skal selv lære disse mønstre ud fra data; de er ikke skrevet ind i træet.
"""

import math
from typing import List, Optional, Tuple

import numpy as np
from sklearn.tree import DecisionTreeClassifier, export_text

from app import config

FEATURES = [
    "temperaturforskel",   # rumtemperatur minus anbefalet temperatur (°C)
    "udetemperatur",       # °C
    "prognose_aendring",   # forventet minus aktuel udetemperatur (°C)
    "time",                # 0-23
    "optaget",             # 1 = ja, 0 = nej
    "vindue_aabent",       # 1 = ja, 0 = nej
]
FEATURE_LABELS = {
    "temperaturforskel": "Temperaturforskel",
    "udetemperatur": "Udetemperatur",
    "prognose_aendring": "Ændring i vejrudsigt",
    "time": "Klokken",
    "optaget": "Optaget",
    "vindue_aabent": "Vindue åbent",
}
BOOLEAN_FEATURES = {"optaget", "vindue_aabent"}


def expert_label(diff: float, trend: float, hour: int, occupied: bool, window: bool) -> str:
    """Den "driftsleder-adfærd", som det syntetiske datasæt bygger på."""
    if window:
        return "off"
    night = hour < 6 or hour >= 23
    if not occupied and night and diff > -3:
        return "off"
    tolerance = config.TOLERANCE if occupied else config.UNOCCUPIED_TOLERANCE
    if diff > tolerance:
        return "cool"
    if diff < -tolerance:
        return "heat"
    if trend >= config.FORECAST_TREND_THRESHOLD and diff > 0:
        return "cool"
    if trend <= -config.FORECAST_TREND_THRESHOLD and diff < 0:
        return "heat"
    return "maintain"


def generate_synthetic_data(n: int = 3000, seed: int = 7, noise: float = 0.02):
    rng = np.random.default_rng(seed)
    diff = rng.uniform(-6, 6, n)
    outdoor = rng.uniform(-10, 35, n)
    trend = rng.uniform(-8, 8, n)
    hour = rng.integers(0, 24, n)
    occupied = rng.random(n) < 0.7
    window = rng.random(n) < 0.15
    labels = np.array([
        expert_label(d, t, int(h), bool(o), bool(w))
        for d, t, h, o, w in zip(diff, trend, hour, occupied, window)
    ])
    # Lidt støj: virkelige data er aldrig helt konsekvente
    flip = rng.random(n) < noise
    labels[flip] = rng.choice(["heat", "cool", "maintain", "off"], flip.sum())
    X = np.column_stack([diff, outdoor, trend, hour, occupied, window]).astype(float)
    return X, labels


class DecisionTreeModel:
    def __init__(self, max_depth: int = 6) -> None:
        X, y = generate_synthetic_data()
        # ccp_alpha beskærer små, støjede grene væk, så træet er let at læse
        self.model = DecisionTreeClassifier(
            max_depth=max_depth, min_samples_leaf=10, ccp_alpha=0.002, random_state=0
        )
        self.model.fit(X, y)
        self.accuracy = float(self.model.score(X, y))

    @staticmethod
    def features(room: float, recommended: float, outdoor: float,
                 forecast: Optional[List[float]], hour: int, occupied: bool,
                 window_open: bool) -> List[float]:
        trend = (sum(forecast) / len(forecast) - outdoor) if forecast else 0.0
        return [room - recommended, outdoor, trend, hour, float(occupied), float(window_open)]

    def predict(self, x: List[float]) -> Tuple[str, float, List[str]]:
        """Returnér (handling, sikkerhed 0-1, beslutningssti som læsbare trin)."""
        sample = np.array([x])
        action = str(self.model.predict(sample)[0])
        confidence = float(self.model.predict_proba(sample).max())
        return action, round(confidence, 2), self.path(sample)

    def path(self, sample) -> List[str]:
        tree = self.model.tree_
        nodes = self.model.decision_path(sample).indices
        steps = []
        for node in nodes:
            if tree.children_left[node] == tree.children_right[node]:
                continue  # Blad
            name = FEATURES[tree.feature[node]]
            threshold = tree.threshold[node]
            value = sample[0, tree.feature[node]]
            label = FEATURE_LABELS[name]
            if name in BOOLEAN_FEATURES:
                steps.append(f"{label}: {'ja' if value > threshold else 'nej'}")
            else:
                sign = "≤" if value <= threshold else ">"
                steps.append(f"{label} {sign} {threshold:.1f} (er {value:.1f})")
        return steps

    def as_text(self) -> str:
        return export_text(self.model, feature_names=FEATURES, decimals=1)

    def importances(self) -> dict:
        return {
            FEATURE_LABELS[name]: round(float(v), 3)
            for name, v in zip(FEATURES, self.model.feature_importances_)
        }


tree_model = DecisionTreeModel()
