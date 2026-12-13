"""Indstillinger pr. værelse (systemcenteret) og hvordan de påvirker styringen.

ALT ER SIMULERET: indstillingerne ændrer kun simuleringens tilstand. Der er ingen
forbindelse til et rigtigt A/C-, HVAC- eller CTS-anlæg.

Temperaturskalaen (lav → høj):

    standby varme  <  varmesetpunkt  ≤  komfort min  ≤  ønsket  ≤  komfort max  ≤  kølesetpunkt  <  standby køl

- Ønsket setpunkt:   den temperatur, værelset skal have. ML-modellen bruger den som mål.
- Komfortområde:     det beregnede setpunkt (ML) holdes altid inden for dette interval.
- Varmesetpunkt:     kommer temperaturen under varmesetpunktet minus hysterese, varmes der altid.
- Kølesetpunkt:      kommer temperaturen over kølesetpunktet plus hysterese, køles der altid.
- Hysterese:         hvor langt temperaturen skal væk fra setpunktet, før anlægget skifter
                     mellem varme, køling og at holde temperaturen. Undgår hurtige skift.
- Standby:           i et ledigt værelse slukkes anlægget, og der varmes/køles kun, hvis
                     temperaturen kommer uden for standby-grænserne.
- Varme/køling fra:  så bruges den handling aldrig, uanset hvad modellerne foreslår.
- Setpunktsstiller:  gæstens justering i K (fx +1,0 K). Lægges oven i det beregnede setpunkt,
                     men kun inden for ± det tilladte område og mellem varme- og kølesetpunktet.
- Badeværelse:       eget setpunkt med gulvvarme og egen hysterese (gulvvarmen tænder under
                     setpunkt − hysterese/2 og slukker over setpunkt + hysterese/2). I standby
                     bruges badeværelsets standby-setpunkt.
"""

from dataclasses import dataclass
from typing import Literal, Optional, Tuple

from pydantic import BaseModel, Field, model_validator

from app import config

FanSpeed = Literal["auto", "low", "medium", "high"]
Ventilation = Literal["auto", "on", "off"]

FAN_LABELS = {"auto": "Auto", "low": "Lav", "medium": "Medium", "high": "Høj", "off": "Stoppet"}
FAN_RATE = {"low": 0.25, "medium": 0.4, "high": 0.55}  # Maks. °C pr. 10 min

# Danske navne på felterne (fejlbeskeder i API'et og hændelsesloggen)
FIELD_LABELS = {
    "desired_setpoint": "Ønsket setpunkt", "heating_setpoint": "Varmesetpunkt",
    "cooling_setpoint": "Kølesetpunkt", "comfort_min": "Komfort min", "comfort_max": "Komfort max",
    "standby_heating_setpoint": "Standby varme", "standby_cooling_setpoint": "Standby køl",
    "hysteresis": "Hysterese", "fan_speed": "Fan speed", "ventilation": "Ventilation",
    "setpoint_offset": "Setpunktsstiller", "setpoint_offset_range": "Setpunktsstillerens område",
    "bathroom_setpoint": "Badeværelse setpunkt", "bathroom_standby_setpoint": "Badeværelse standby",
    "bathroom_hysteresis": "Badeværelse hysterese",
    "heating_enabled": "Varme", "cooling_enabled": "Køling",
    "standby_enabled": "Standby", "floor_heating_enabled": "Gulvvarme",
}
K_FIELDS = {"setpoint_offset", "setpoint_offset_range"}  # Angives i K (kelvin), ikke °C


def _limit(name: str, default: Optional[float] = None):
    low, high, _ = config.SETTINGS_LIMITS[name]
    if default is None:
        return Field(ge=low, le=high)
    return Field(default=default, ge=low, le=high)


def _check_step(value: float, name: str, field: str) -> None:
    step = config.SETTINGS_LIMITS[name][2]
    if abs(round(value / step) * step - value) > 1e-6:
        unit = "K" if name.startswith("setpoint_offset") else "°C"
        raise ValueError(f"{field} skal angives i trin på {step:g} {unit} (fik {value:g}).")


class RoomSettings(BaseModel):
    """Alle indstillinger for ét værelse, med validering."""

    desired_setpoint: float = _limit("setpoint")
    heating_enabled: bool = True
    heating_setpoint: float = _limit("setpoint")
    cooling_enabled: bool = True
    cooling_setpoint: float = _limit("setpoint")
    fan_speed: FanSpeed = "auto"
    ventilation: Ventilation = "auto"
    standby_enabled: bool = True
    standby_heating_setpoint: float = _limit("standby_heating")
    standby_cooling_setpoint: float = _limit("standby_cooling")
    comfort_min: float = _limit("setpoint")
    comfort_max: float = _limit("setpoint")
    hysteresis: float = _limit("hysteresis")
    setpoint_offset: float = _limit("setpoint_offset", 0.0)
    setpoint_offset_range: float = _limit("setpoint_offset_range", 3.0)
    bathroom_setpoint: float = _limit("bathroom_setpoint", 22.0)
    bathroom_standby_setpoint: float = _limit("bathroom_standby", 18.0)
    bathroom_hysteresis: float = _limit("hysteresis", 2.0)
    floor_heating_enabled: bool = True

    @model_validator(mode="after")
    def check_relations(self) -> "RoomSettings":
        for field, name, label in [
            ("desired_setpoint", "setpoint", "Ønsket setpunkt"),
            ("heating_setpoint", "setpoint", "Varmesetpunkt"),
            ("cooling_setpoint", "setpoint", "Kølesetpunkt"),
            ("comfort_min", "setpoint", "Komfort min"),
            ("comfort_max", "setpoint", "Komfort max"),
            ("standby_heating_setpoint", "standby_heating", "Standby varme"),
            ("standby_cooling_setpoint", "standby_cooling", "Standby køl"),
            ("hysteresis", "hysteresis", "Hysterese"),
            ("setpoint_offset", "setpoint_offset", "Setpunktsstiller"),
            ("setpoint_offset_range", "setpoint_offset_range", "Setpunktsstillerens område"),
            ("bathroom_setpoint", "bathroom_setpoint", "Badeværelse setpunkt"),
            ("bathroom_standby_setpoint", "bathroom_standby", "Badeværelse standby"),
            ("bathroom_hysteresis", "hysteresis", "Badeværelse hysterese"),
        ]:
            _check_step(getattr(self, field), name, label)

        if self.comfort_min >= self.comfort_max:
            raise ValueError("Komfort min skal være lavere end komfort max.")
        if not self.comfort_min <= self.desired_setpoint <= self.comfort_max:
            raise ValueError("Ønsket setpunkt skal ligge inden for komfortområdet.")
        if self.heating_setpoint > self.comfort_min:
            raise ValueError("Varmesetpunktet må ikke være højere end komfort min.")
        if self.cooling_setpoint < self.comfort_max:
            raise ValueError("Kølesetpunktet må ikke være lavere end komfort max.")
        if self.cooling_setpoint - self.heating_setpoint < config.MIN_DEADBAND:
            raise ValueError(
                f"Der skal være mindst {config.MIN_DEADBAND:g} °C mellem varme- og kølesetpunkt."
            )
        if self.standby_heating_setpoint >= self.heating_setpoint:
            raise ValueError("Standby varme skal være lavere end varmesetpunktet.")
        if self.standby_cooling_setpoint <= self.cooling_setpoint:
            raise ValueError("Standby køl skal være højere end kølesetpunktet.")
        if abs(self.setpoint_offset) > self.setpoint_offset_range + 1e-9:
            raise ValueError(
                f"Setpunktsstilleren må højst flytte ±{self.setpoint_offset_range:g} K "
                f"(fik {self.setpoint_offset:+g} K)."
            )
        if self.bathroom_standby_setpoint >= self.bathroom_setpoint:
            raise ValueError("Badeværelsets standby-setpunkt skal være lavere end dets setpunkt.")
        return self

    @classmethod
    def defaults_for(cls, target: float) -> "RoomSettings":
        """Standardindstillinger ud fra værelsets komforttemperatur."""
        return cls(
            desired_setpoint=target,
            heating_setpoint=target - 1.5,
            cooling_setpoint=target + 1.5,
            standby_heating_setpoint=18.0,
            standby_cooling_setpoint=26.5,
            comfort_min=target - 1.0,
            comfort_max=target + 1.0,
            hysteresis=1.0,
        )


class RoomSettingsUpdate(BaseModel):
    """Delvis opdatering: kun de felter, der sendes, ændres. Resultatet valideres samlet."""

    desired_setpoint: Optional[float] = None
    heating_enabled: Optional[bool] = None
    heating_setpoint: Optional[float] = None
    cooling_enabled: Optional[bool] = None
    cooling_setpoint: Optional[float] = None
    fan_speed: Optional[FanSpeed] = None
    ventilation: Optional[Ventilation] = None
    standby_enabled: Optional[bool] = None
    standby_heating_setpoint: Optional[float] = None
    standby_cooling_setpoint: Optional[float] = None
    comfort_min: Optional[float] = None
    comfort_max: Optional[float] = None
    hysteresis: Optional[float] = None
    setpoint_offset: Optional[float] = None
    setpoint_offset_range: Optional[float] = None
    bathroom_setpoint: Optional[float] = None
    bathroom_standby_setpoint: Optional[float] = None
    bathroom_hysteresis: Optional[float] = None
    floor_heating_enabled: Optional[bool] = None

    def merged(self, current: RoomSettings) -> RoomSettings:
        data = current.model_dump()
        data.update(self.model_dump(exclude_none=True))
        return RoomSettings(**data)


@dataclass
class ClimateDecision:
    action: str          # heat, cool, maintain eller off
    recommended: float   # Beregnet setpunkt efter komfortgrænser
    mode: str            # heating, cooling, standby eller off (til visning)
    note: str            # Forklaring, hvis indstillingerne ændrede noget ("" ellers)


def apply_settings(
    settings: RoomSettings,
    reading: float,
    occupied: bool,
    action: str,
    recommended: float,
    previous_action: str = "maintain",
) -> ClimateDecision:
    """Læg værelsets indstillinger oven på modellernes forslag.

    Rækkefølgen er: standby (ledigt værelse) → faste varme/køle-grænser →
    varme/køl slået fra. Sikkerhed (manuel kontrol) og agentens pause håndteres før dette.
    """
    s = settings
    recommended = min(max(recommended, s.comfort_min), s.comfort_max)
    note = ""
    if s.setpoint_offset:
        # Setpunktsstilleren flytter det beregnede setpunkt, men aldrig forbi varme-/kølegrænsen
        recommended = min(max(recommended + s.setpoint_offset, s.heating_setpoint), s.cooling_setpoint)
    # Er setpunktet flyttet, så handlingen ikke længere giver mening, holdes temperaturen i stedet
    # (fx: modellen ville køle mod 18,5 °C, men komfortgrænsen siger mindst 20 °C).
    if (action == "cool" and reading <= recommended) or (action == "heat" and reading >= recommended):
        action = "maintain"

    if s.standby_enabled and not occupied:
        # Standby: kun varme/køl uden for standby-grænserne; ellers slukket.
        if reading < s.standby_heating_setpoint or (
            previous_action == "heat" and reading < s.standby_heating_setpoint + s.hysteresis
        ):
            action, recommended = "heat", s.standby_heating_setpoint + s.hysteresis
            note = "Standby: varmer op til standby-grænsen."
        elif reading > s.standby_cooling_setpoint or (
            previous_action == "cool" and reading > s.standby_cooling_setpoint - s.hysteresis
        ):
            action, recommended = "cool", s.standby_cooling_setpoint - s.hysteresis
            note = "Standby: køler ned til standby-grænsen."
        else:
            action = "off"
            note = "Standby: værelset er ledigt, så anlægget hviler inden for standby-grænserne."
    else:
        if reading < s.heating_setpoint - s.hysteresis:
            action, note = "heat", "Under varmesetpunktet minus hysterese: der varmes."
        elif reading > s.cooling_setpoint + s.hysteresis:
            action, note = "cool", "Over kølesetpunktet plus hysterese: der køles."

    if action == "heat" and not s.heating_enabled:
        action, note = "off", "Varmen er slået fra i systemcenteret."
    elif action == "cool" and not s.cooling_enabled:
        action, note = "off", "Køling/A/C er slået fra i systemcenteret."

    return ClimateDecision(action, round(recommended, 1), climate_mode(action, s, occupied), note)


def climate_mode(action: str, settings: RoomSettings, occupied: bool) -> str:
    if action == "heat":
        return "heating"
    if action == "cool":
        return "cooling"
    if action == "maintain" or (action == "off" and settings.standby_enabled and not occupied):
        return "standby"
    return "off"


def effective_fan(settings: RoomSettings, gap: float) -> str:
    """Fan-trin i brug. Auto vælger ud fra hvor langt der er til setpunktet."""
    if settings.fan_speed != "auto":
        return settings.fan_speed
    if abs(gap) > 2.0:
        return "high"
    if abs(gap) > 0.8:
        return "medium"
    return "low"


def ventilation_on(settings: RoomSettings, occupied: bool) -> bool:
    if settings.ventilation == "auto":
        return occupied
    return settings.ventilation == "on"


def bathroom_target(settings: RoomSettings, occupied: bool) -> float:
    """Badeværelsets setpunkt lige nu: komfort, eller standby i et ledigt værelse."""
    if settings.standby_enabled and not occupied:
        return settings.bathroom_standby_setpoint
    return settings.bathroom_setpoint


def floor_heating_should_run(settings: RoomSettings, temp: float, occupied: bool, running: bool) -> bool:
    """Termostat med hysterese: tænd under setpunkt − h/2, sluk over setpunkt + h/2."""
    if not settings.floor_heating_enabled:
        return False
    target = bathroom_target(settings, occupied)
    half = settings.bathroom_hysteresis / 2
    if temp < target - half:
        return True
    if temp > target + half:
        return False
    return running


def limits() -> dict:
    """Grænser og trin til systemcenterets formular."""
    return {k: {"min": v[0], "max": v[1], "step": v[2]} for k, v in config.SETTINGS_LIMITS.items()} | {
        "min_deadband": config.MIN_DEADBAND
    }
