"""Simulering af et helt hotel med flere værelser (fiktive data).

Hvert værelse får en fiktiv profil (etage, verdenshjørne, isolering, komforttemperatur,
belægning), der genereres ud fra værelsesnummeret, så de samme numre altid giver de
samme data. Simuleringen kører i "ticks" á 10 simulerede minutter.

For hvert tick:
1. Udetemperaturen beregnes ud fra tidspunkt, årstid og evt. vejr-scenarie.
2. Værelsets "rigtige" temperatur ændres af udeluft, sol og anlæg (simuleret fysik).
3. Sensoren aflæser temperaturen (evt. med en indlagt sensorfejl).
4. Styringen (service.recommend) beslutter heat/cool/maintain/manual_review.
5. Anomalier bliver til alarmer. Ved manual_review låses værelset: anlægget slukkes,
   indtil en medarbejder har kvitteret for alarmen. Systemet gør aldrig selv noget risikabelt.
"""

import hashlib
import json
import math
import random
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

from app import anomaly, service
from app.notifier import notifier
from app.logging_config import get_logger
from app.schemas import TemperatureInput

logger = get_logger()

ROOMS_FILE = Path(__file__).resolve().parent.parent / "data" / "rooms.json"
TICK_MINUTES = 10
HVAC_RATE = 0.4          # Maks. °C anlægget kan flytte temperaturen pr. tick
KWH_PER_DEGREE = 0.3     # Simuleret energiforbrug: kWh pr. °C anlægget flytter
HISTORY_LENGTH = 72      # 72 ticks = 12 timer
RECENT_READINGS = 6      # Målinger brugt til anomalidetektion (1 time)

SEASONS = {
    # middeltemperatur, døgnudsving, solindstråling (°C pr. tick)
    "vinter": {"mean": 3.0, "amplitude": 3.0, "sun": 0.05},
    "sommer": {"mean": 19.0, "amplitude": 7.0, "sun": 0.25},
}
ORIENTATION_PEAK_HOUR = {"Øst": 9, "Syd": 13, "Vest": 17, "Nord": None}

# Scenarier, der kan startes på ét værelse: varighed i ticks + beskrivelse.
# Varighed None = varer, indtil det stoppes i dashboardet (fx "Luk vinduet").
ROOM_SCENARIOS = {
    "open_window": (None, "Åbent vindue"),
    "sensor_fault": (3, "Sensorfejl"),
    "hvac_failure": (18, "Anlæg virker ikke"),
    "hvac_stuck_on": (18, "Varme sidder fast på fuld"),
}
# Scenarier for hele hotellet (vejret)
WEATHER_SCENARIOS = {
    "heatwave": (24, 12.0, "Hedebølge"),
    "cold_snap": (24, -12.0, "Kuldeperiode"),
}


def load_room_numbers(path: Path = ROOMS_FILE) -> List[str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return [str(n) for n in data["rooms"]]


@dataclass
class Alert:
    id: int
    room: str
    time: str
    type: str
    severity: str
    message: str
    acknowledged: bool = False


@dataclass
class Room:
    number: str
    floor: int
    orientation: str
    insulation: float        # Varmetab mod udeluft pr. tick (højere = dårligere isoleret)
    target: float
    occupied: bool
    true_temp: float         # Den "rigtige" temperatur i simuleringen
    reading: float = 0.0     # Det sensoren viser
    recommended: float = 22.0
    action: str = "maintain"
    adjustment: float = 0.0
    confidence: float = 0.0
    explanation: str = ""
    anomaly_types: List[str] = field(default_factory=list)
    hvac_active_ticks: int = 0
    locked: bool = False     # True = venter på manuel kontrol
    scenario: Optional[str] = None
    scenario_ticks_left: Optional[int] = 0
    history: List[float] = field(default_factory=list)
    setpoint_history: List[float] = field(default_factory=list)
    energy_kwh: float = 0.0
    models: Optional[dict] = None  # Hvad hver model foreslog ved seneste beslutning

    @property
    def window_open(self) -> bool:
        """Simuleret vindues-sensor."""
        return self.scenario == "open_window"

    @classmethod
    def from_number(cls, number: str) -> "Room":
        """Lav en fiktiv, men fast, profil ud fra værelsesnummeret."""
        seed = int(hashlib.md5(number.encode()).hexdigest(), 16) % (2**32)
        rng = random.Random(seed)
        digits = "".join(c for c in number if c.isdigit())
        floor = int(digits[:-2]) if len(digits) >= 3 else 1
        target = rng.choice([21.0, 21.5, 22.0, 22.5, 23.0])
        start = round(target + rng.uniform(-1.5, 1.5), 1)
        return cls(
            number=number,
            floor=floor,
            orientation=rng.choice(list(ORIENTATION_PEAK_HOUR)),
            insulation=round(rng.uniform(0.004, 0.01), 4),
            target=target,
            occupied=rng.random() < 0.75,
            true_temp=start,
            reading=start,
            recommended=target,
            history=[start],
            setpoint_history=[target],
        )


class Hotel:
    """Holder alle værelser, alarmer og simuleringens tilstand."""

    def __init__(self, room_numbers: Optional[List[str]] = None, season: str = "vinter"):
        self.lock = threading.Lock()
        self.reset(room_numbers, season)

    # --- Opsætning -------------------------------------------------------------

    def reset(self, room_numbers: Optional[List[str]] = None, season: Optional[str] = None) -> None:
        numbers = room_numbers or load_room_numbers()
        self.season = season or getattr(self, "season", "vinter")
        self.rooms: Dict[str, Room] = {n: Room.from_number(n) for n in numbers}
        self.alerts: List[Alert] = []
        self.next_alert_id = 1
        self.sim_time = datetime(2026, 12, 8, 6, 0)
        self.running = False
        self.speed = 2.0  # ticks pr. sekund
        self.decision_model = getattr(self, "decision_model", "rules")
        self.weather: Optional[str] = None
        self.weather_ticks_left = 0
        self.rng = random.Random(1)
        logger.info("SIMULERING nulstillet: %d værelser, årstid=%s", len(self.rooms), self.season)

    # --- Vejret ----------------------------------------------------------------

    def outdoor_at(self, when: datetime) -> float:
        s = SEASONS[self.season]
        hour = when.hour + when.minute / 60
        # Koldest kl. 4, varmest kl. 16
        temp = s["mean"] + s["amplitude"] * math.sin(2 * math.pi * (hour - 10) / 24)
        if self.weather:
            ticks_ahead = (when - self.sim_time).total_seconds() / 60 / TICK_MINUTES
            if ticks_ahead < self.weather_ticks_left:
                temp += WEATHER_SCENARIOS[self.weather][1]
        return round(temp, 1)

    def forecast(self) -> List[float]:
        return [self.outdoor_at(self.sim_time + timedelta(hours=h)) for h in (1, 2, 3)]

    def sun_gain(self, room: Room) -> float:
        peak = ORIENTATION_PEAK_HOUR[room.orientation]
        hour = self.sim_time.hour + self.sim_time.minute / 60
        if peak is None or not 6 <= hour <= 20:
            return 0.0
        return SEASONS[self.season]["sun"] * max(0.0, math.cos((hour - peak) / 8 * math.pi))

    # --- Ét tick ---------------------------------------------------------------

    def step(self) -> None:
        with self.lock:
            outdoor = self.outdoor_at(self.sim_time)
            forecast = self.forecast()
            for room in self.rooms.values():
                self._update_physics(room, outdoor)
                self._read_sensor(room)
                self._decide(room, outdoor, forecast)
                self._tick_scenario(room)
            if self.weather:
                self.weather_ticks_left -= 1
                if self.weather_ticks_left <= 0:
                    logger.info("SCENARIE slut: %s", self.weather)
                    self.weather = None
            self.sim_time += timedelta(minutes=TICK_MINUTES)

    def _update_physics(self, room: Room, outdoor: float) -> None:
        """Simpel fysik: udeluft + sol + anlæg."""
        loss = room.insulation * (outdoor - room.true_temp)
        if room.scenario == "open_window":
            loss = 0.08 * (outdoor - room.true_temp)
        passive = loss + self.sun_gain(room)

        gap = room.recommended - room.true_temp
        if room.locked:
            hvac = 0.0  # Sikker tilstand: anlægget er slukket
        elif room.action == "heat":
            hvac = max(0.0, min(HVAC_RATE, gap + 0.2))
        elif room.action == "cool":
            hvac = min(0.0, max(-HVAC_RATE, gap - 0.2))
        elif room.action == "off":
            hvac = 0.0  # Slukket for at spare energi
        else:
            # maintain: hold temperaturen og glid langsomt mod anbefalingen
            hvac = max(-HVAC_RATE, min(HVAC_RATE, -passive + 0.3 * gap))

        if room.scenario == "hvac_failure":
            hvac = 0.0
        elif room.scenario == "hvac_stuck_on":
            hvac = HVAC_RATE

        room.true_temp = round(room.true_temp + passive + hvac, 2)
        room.energy_kwh += abs(hvac) * KWH_PER_DEGREE

    def _read_sensor(self, room: Room) -> None:
        noise = self.rng.uniform(-0.05, 0.05)
        offset = 9.0 if room.scenario == "sensor_fault" else 0.0
        room.reading = round(room.true_temp + noise + offset, 1)
        room.history = (room.history + [room.reading])[-HISTORY_LENGTH:]

    def _decide(self, room: Room, outdoor: float, forecast: List[float]) -> None:
        if room.locked:
            # Anlægget er slukket. Vi overvåger stadig og alarmerer, men regulerer ikke.
            room.action, room.adjustment = "manual_review", 0.0
            room.setpoint_history = (room.setpoint_history + [room.recommended])[-HISTORY_LENGTH:]
            check = anomaly.detect(room.reading, room.history[-(RECENT_READINGS + 1):-1])
            room.anomaly_types = check.anomaly_types
            for anomaly_type, message in zip(check.anomaly_types, check.alerts):
                self._raise_alert(room, anomaly_type, message)
            return

        recent = room.history[-(RECENT_READINGS + 1):-1]
        hvac_mode = room.action if room.action in ("heat", "cool") else None
        data = TemperatureInput(
            room_temperature=room.reading,
            outdoor_temperature=outdoor,
            forecast_temperatures=forecast,
            hour=self.sim_time.hour,
            occupied=room.occupied,
            target_temperature=room.target,
            recent_room_temperatures=recent,
            hvac_active_minutes=room.hvac_active_ticks * TICK_MINUTES,
            hvac_mode=hvac_mode,
            window_open=room.window_open,
            decision_model=self.decision_model,
        )
        result = service.recommend(data, log=False)

        if result.action != room.action:
            logger.info(
                "HANDLING værelse %s: %s -> %s (%.1f °C)",
                room.number, room.action, result.action, room.reading,
            )
        if result.action in ("heat", "cool") and result.action == room.action:
            room.hvac_active_ticks += 1
        elif result.action in ("heat", "cool"):
            room.hvac_active_ticks = 1
        else:
            room.hvac_active_ticks = 0

        room.action = result.action
        room.adjustment = result.adjustment
        room.recommended = result.recommended_temperature
        room.confidence = result.confidence
        room.explanation = result.explanation
        room.anomaly_types = result.anomaly_types
        room.models = result.models.model_dump() if result.models else None
        room.setpoint_history = (room.setpoint_history + [room.recommended])[-HISTORY_LENGTH:]

        for anomaly_type, message in zip(result.anomaly_types, result.alerts):
            self._raise_alert(room, anomaly_type, message)
        if result.action == "manual_review":
            room.locked = True
            room.hvac_active_ticks = 0

    def _tick_scenario(self, room: Room) -> None:
        if room.scenario and room.scenario_ticks_left is not None:
            room.scenario_ticks_left -= 1
            if room.scenario_ticks_left <= 0:
                logger.info("SCENARIE slut: værelse %s %s", room.number, room.scenario)
                room.scenario = None

    # --- Alarmer ---------------------------------------------------------------

    def _raise_alert(self, room: Room, anomaly_type: str, message: str) -> None:
        already_open = any(
            a.room == room.number and a.type == anomaly_type and not a.acknowledged
            for a in self.alerts
        )
        if already_open:
            return
        severity = "warning" if anomaly_type in ("very_cold", "very_hot") else "critical"
        alert = Alert(
            id=self.next_alert_id,
            room=room.number,
            time=self.sim_time.strftime("%d-%m %H:%M"),
            type=anomaly_type,
            severity=severity,
            message=message,
        )
        self.next_alert_id += 1
        self.alerts.append(alert)
        logger.warning("ALARM #%d værelse %s: %s", alert.id, room.number, message)
        notifier.notify_alert(alert, room)  # Mail (hvis sat op i .env)

    def acknowledge(self, alert_id: int) -> Alert:
        """Kvittér for en alarm. Er alle værelsets alarmer kvitteret, låses det op."""
        with self.lock:
            alert = next(a for a in self.alerts if a.id == alert_id)
            alert.acknowledged = True
            room = self.rooms.get(alert.room)
            if room and not any(
                a.room == room.number and not a.acknowledged for a in self.alerts
            ):
                room.locked = False
                room.action = "maintain"
                room.hvac_active_ticks = 0
            logger.info("ALARM #%d kvitteret (værelse %s)", alert_id, alert.room)
            return alert

    # --- Scenarier og indstillinger -----------------------------------------------

    def start_room_scenario(self, number: str, scenario: str) -> None:
        with self.lock:
            room = self.rooms[number]
            room.scenario = scenario
            room.scenario_ticks_left = ROOM_SCENARIOS[scenario][0]
            logger.info("SCENARIE start: værelse %s %s", number, scenario)

    def stop_room_scenario(self, number: str) -> None:
        """Afslut et scenarie før tid, fx 'luk vinduet'."""
        with self.lock:
            room = self.rooms[number]
            if room.scenario:
                logger.info("SCENARIE stoppet manuelt: værelse %s %s", number, room.scenario)
            room.scenario = None
            room.scenario_ticks_left = 0

    def start_weather(self, scenario: str) -> None:
        with self.lock:
            self.weather = scenario
            self.weather_ticks_left = WEATHER_SCENARIOS[scenario][0]
            logger.info("SCENARIE start: %s", scenario)

    def set_decision_model(self, model: str) -> None:
        with self.lock:
            self.decision_model = model
            logger.info("MODEL skiftet: handlinger vælges nu af %s", model)

    def set_occupied(self, number: str, occupied: bool) -> None:
        with self.lock:
            self.rooms[number].occupied = occupied

    # --- Til dashboardet ---------------------------------------------------------

    def status_of(self, room: Room) -> str:
        if room.locked:
            return "critical"
        if room.anomaly_types:
            return "warning"
        return "ok"

    def room_detail(self, number: str) -> dict:
        """Ét værelse inkl. historik (til grafen i dashboardet)."""
        with self.lock:
            r = self.rooms[number]
            return {
                "number": r.number,
                "floor": r.floor,
                "orientation": r.orientation,
                "insulation": r.insulation,
                "occupied": r.occupied,
                "target": r.target,
                "temperature": r.reading,
                "recommended": r.recommended,
                "action": r.action,
                "adjustment": r.adjustment,
                "confidence": r.confidence,
                "explanation": r.explanation,
                "anomaly_types": r.anomaly_types,
                "status": self.status_of(r),
                "locked": r.locked,
                "scenario": ROOM_SCENARIOS[r.scenario][1] if r.scenario else None,
                "scenario_key": r.scenario,
                "scenario_ticks_left": r.scenario_ticks_left,
                "window_open": r.window_open,
                "energy_kwh": round(r.energy_kwh, 2),
                "models": r.models,
                "history": r.history,
                "setpoint_history": r.setpoint_history,
            }

    def snapshot(self) -> dict:
        """Overblik over hele hotellet (uden historik, så svaret er lille)."""
        with self.lock:
            return {
                "running": self.running,
                "speed": self.speed,
                "season": self.season,
                "decision_model": self.decision_model,
                "energy_kwh": round(sum(r.energy_kwh for r in self.rooms.values()), 1),
                "sim_time": self.sim_time.strftime("%d-%m-%Y %H:%M"),
                "outdoor": self.outdoor_at(self.sim_time),
                "forecast": self.forecast(),
                "weather": WEATHER_SCENARIOS[self.weather][2] if self.weather else None,
                "rooms": [
                    {
                        "number": r.number,
                        "floor": r.floor,
                        "orientation": r.orientation,
                        "occupied": r.occupied,
                        "target": r.target,
                        "temperature": r.reading,
                        "recommended": r.recommended,
                        "action": r.action,
                        "adjustment": r.adjustment,
                        "confidence": r.confidence,
                        "explanation": r.explanation,
                        "anomaly_types": r.anomaly_types,
                        "status": self.status_of(r),
                        "locked": r.locked,
                        "scenario": ROOM_SCENARIOS[r.scenario][1] if r.scenario else None,
                    }
                    for r in self.rooms.values()
                ],
                "alerts": [a.__dict__ for a in reversed(self.alerts)],
            }


# Én delt simulering for hele API'et
hotel = Hotel()
