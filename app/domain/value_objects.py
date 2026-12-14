"""Value objects: små, uforanderlige værdier, der validerer sig selv.

Et value object har ingen identitet. To temperaturer på 21,5 °C er den samme værdi.
De er `frozen`, så de ikke kan ændres ved et uheld, efter de er oprettet.
"""

import re
from dataclasses import dataclass

from app import config

# Fysisk mulige rumtemperaturer (samme grænser som API-valideringen i app/schemas.py)
MIN_ROOM_TEMPERATURE = -50.0
MAX_ROOM_TEMPERATURE = 100.0
_ROOM_NUMBER = re.compile(r"^[0-9A-Za-z][0-9A-Za-z-]{0,9}$")


@dataclass(frozen=True)
class Temperature:
    """En temperatur i °C. Afviser NaN, uendelig og fysisk umulige værdier."""

    celsius: float

    def __post_init__(self) -> None:
        value = float(self.celsius)
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError("Temperaturen er ikke et tal")
        if not MIN_ROOM_TEMPERATURE <= value <= MAX_ROOM_TEMPERATURE:
            raise ValueError(
                f"Temperaturen {value} °C ligger uden for {MIN_ROOM_TEMPERATURE}–{MAX_ROOM_TEMPERATURE} °C"
            )
        object.__setattr__(self, "celsius", value)

    def difference(self, other: "Temperature") -> float:
        """Forskel i grader (self − other)."""
        return round(self.celsius - other.celsius, 2)


@dataclass(frozen=True)
class Setpoint:
    """Et mål for rumtemperaturen, som automatikken må sætte.

    Domæneregel: automatikken holder sig ALTID inden for 17–23 °C
    (config.AUTO_MIN_SETPOINT–config.AUTO_MAX_SETPOINT). Kun en tekniker kan gå udenfor.
    """

    celsius: float

    def __post_init__(self) -> None:
        if not config.AUTO_MIN_SETPOINT <= self.celsius <= config.AUTO_MAX_SETPOINT:
            raise ValueError(
                f"Setpunktet {self.celsius} °C ligger uden for automatikkens grænse "
                f"{config.AUTO_MIN_SETPOINT}–{config.AUTO_MAX_SETPOINT} °C"
            )

    @classmethod
    def within_automation_limits(cls, value: float) -> "Setpoint":
        """Lav et setpunkt, der er skubbet ind i automatikkens grænse og afrundet til 0,1 °C."""
        clamped = max(config.AUTO_MIN_SETPOINT, min(config.AUTO_MAX_SETPOINT, value))
        return cls(round(clamped, 1))


@dataclass(frozen=True)
class RoomNumber:
    """Et værelsesnummer, fx '101' eller 'A-12'. Kun bogstaver, tal og bindestreg."""

    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not _ROOM_NUMBER.match(self.value):
            raise ValueError(f"Ugyldigt værelsesnummer: {self.value!r}")

    def __str__(self) -> str:
        return self.value
