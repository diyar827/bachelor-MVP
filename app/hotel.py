"""Simulering af et helt hotel med flere værelser (fiktive data).

Hvert værelse får en fiktiv profil (etage, verdenshjørne, isolering, komforttemperatur,
belægning), der genereres ud fra værelsesnummeret, så de samme numre altid giver de
samme data. Simuleringen kører i "ticks" á 10 simulerede minutter.

For hvert tick:
1. Udetemperaturen beregnes ud fra tidspunkt, årstid og evt. vejr-scenarie.
2. Værelsets "rigtige" temperatur ændres af udeluft, sol og anlæg (simuleret fysik).
3. Sensoren aflæser temperaturen (evt. med en indlagt sensorfejl).
4. Styringen (service.recommend) beslutter heat/cool/maintain/manual_review.
   (Før trin 4 kører agenten (app/agent.py), hvis den er slået til. Den overvåger
   vinduessensorerne og kan sætte A/C på pause; det går forud for ML-styringen.
   Ved svingninger kan den, som eneste undtagelse, genstarte et værelses anlæg (R7).
   Genstarten er simuleret og ikke forbundet til et rigtigt anlæg.)
5. Anomalier bliver til alarmer. Ved manual_review låses værelset: anlægget slukkes,
   indtil en medarbejder har kvitteret for alarmen. Systemet gør aldrig selv noget risikabelt.
   Alle veje til manuel kontrol opretter en sag "Kræver tekniker" (agentens regel R8) med
   årsag, hvad automatikken har forsøgt, og et forslag. Sagen sendes som én mail.

Værelset er i én af tre tilstande (se Room.occupancy_state):
- Optaget:    målet er standardtemperaturen (20 °C) + gæstens valg (±3 °C).
- Klargøring: efter check-out flyttes målet højst 0,5 °C i timen tilbage mod 20 °C.
- Standby:    et tomt, udtjekket værelse sigter efter 20 °C.
Automatikken sætter aldrig et mål uden for 17–23 °C (config.AUTO_MIN/MAX_SETPOINT).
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

from app import anomaly, config, service
from app.agent import WindowAgent
from app.notifier import notifier
from app.room_settings import (
    FAN_LABELS, FAN_RATE, RoomSettings, RoomSettingsUpdate, apply_settings, climate_mode,
    effective_fan, ventilation_on, bathroom_target, floor_heating_should_run,
)
from app.logging_config import get_logger
from app.schemas import TemperatureInput

logger = get_logger()

ROOMS_FILE = Path(__file__).resolve().parent.parent / "data" / "rooms.json"
TICK_MINUTES = 10
HVAC_RATE = 0.4          # Maks. °C anlægget kan flytte temperaturen pr. tick
KWH_PER_DEGREE = 0.3     # Simuleret energiforbrug: kWh pr. °C anlægget flytter
WINDOW_LOSS = 0.08       # Varmetab gennem et åbent vindue pr. tick
VENTILATION_LOSS = 0.004 # Ekstra luftskifte, når ventilationen kører
VENTILATION_KWH = 0.02   # Simuleret energi til ventilation pr. tick
BATH_COUPLING = 0.08     # Hvor hurtigt badeværelset nærmer sig værelsets temperatur pr. tick
FLOOR_HEAT_RATE = 0.35   # °C gulvvarmen kan hæve badeværelset pr. tick
FLOOR_HEAT_KWH = 0.12    # Simuleret energi til gulvvarme pr. tick
FAN_STEP = {"off": 0, "low": 1, "medium": 2, "high": 3}
FAN_PERCENT = {"off": 0, "low": 40, "medium": 75, "high": 100}
# Tilfældige vindueshændelser (pr. tick pr. værelse)
P_WINDOW_OPEN = 0.0006   # Gæst åbner vinduet (kun optagne værelser, kl. 7-22)
P_WINDOW_CLOSE = 0.12    # Et åbent vindue lukkes igen (i snit efter ca. 1½ time)
# Tilfældige gæster (pr. tick pr. værelse)
P_CHECK_OUT = 0.012      # Optaget værelse tjekker ud (kl. 7-12): ca. hver tredje gæst pr. dag
P_CHECK_IN = 0.01        # Standby-værelse får en ny gæst (kl. 14-22)
P_GUEST_ADJUST = 0.004   # Gæsten skruer på termostaten (optagne værelser, kl. 7-23)
GUEST_CHOICES = [-3.0, -2.0, -1.5, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0, 3.0]
OCCUPANCY_LABELS = {"occupied": "Optaget", "preparing": "Klargøring", "standby": "Standby"}
TECHNICIAN_ALERT = "technician_required"
HISTORY_LENGTH = 72      # 72 ticks = 12 timer
RECENT_READINGS = 6      # Målinger brugt til anomalidetektion (1 time)

SEASONS = {
    # middeltemperatur, døgnudsving, solindstråling (°C pr. tick)
    "vinter": {"mean": 3.0, "amplitude": 3.0, "sun": 0.05},
    "sommer": {"mean": 19.0, "amplitude": 7.0, "sun": 0.25},
}
ORIENTATION_PEAK_HOUR = {"Øst": 9, "Syd": 13, "Vest": 17, "Nord": None}

# Scenarier, der kan startes på ét værelse: varighed i ticks + beskrivelse.
# (Vinduer styres nu for sig selv: se set_window og agenten.)
ROOM_SCENARIOS = {
    "sensor_fault": (3, "Sensorfejl"),
    "hvac_failure": (18, "Anlæg virker ikke"),
    "hvac_stuck_on": (18, "Varme sidder fast på fuld"),
    "temperature_oscillation": (36, "Temperaturen svinger"),
    "temperature_oscillation_persistent": (36, "Temperaturen svinger (genstart hjælper ikke)"),
}
# Svingnings-scenarier: True = en genstart af anlægget afslutter scenariet (demo af R7)
OSCILLATION_SCENARIOS = {
    "temperature_oscillation": True,
    "temperature_oscillation_persistent": False,
}
OSCILLATION_SWING = 0.9  # °C over/under den "rigtige" temperatur, når scenariet pendler
# Agent-tilstande, hvor anlægget står stille (resten kører anlægget normalt)
AGENT_PAUSE_STATES = ("paused_window_open", "waiting_to_resume", "restarting")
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
    # Kun for sager "Kræver tekniker" (R8):
    cause: Optional[str] = None       # Årsag
    attempted: Optional[str] = None   # Hvad automatikken har forsøgt
    suggestion: Optional[str] = None  # Forslag til teknikeren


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
    window_open: bool = False          # Om vinduet RENT FYSISK er åbent (simuleret)
    window_sensor_fault: bool = False  # Simuleret fejl: sensoren melder ingen gyldig værdi
    # normal, paused_window_open, waiting_to_resume (vindue) eller
    # restart_mitigating, restarting, restart_verifying (R7: svingninger)
    agent_state: str = "normal"
    agent_last: Optional[dict] = None  # Agentens seneste hændelse for dette værelse
    settings: Optional[RoomSettings] = None  # Systemcenterets indstillinger
    climate_mode: str = "standby"      # heating, cooling, standby eller off
    fan: str = "low"                   # Fan-trin i brug lige nu
    hvac_power: float = 0.0            # Seneste effekt fra anlægget (°C pr. tick, + varme, − køl)
    ventilation_running: bool = False  # Kører ventilationen (spjæld åbne) lige nu
    bath_temp: float = 22.0            # Badeværelsets temperatur (simuleret)
    floor_heating_on: bool = False     # Gulvvarmen i badeværelset
    hvac_on_ticks: int = 0             # Antal ticks i træk, anlægget har kørt (til svingninger)
    oscillation_offset: float = 0.0    # Scenariets aktuelle udsving oven på temperaturen
    prep_target: Optional[float] = None  # Klargøring: målet, der flyttes gradvist mod 20 °C
    tech_ticks: int = 0                # R8: ticks i træk uden for grænsen (bruges af agenten)

    @property
    def occupancy_state(self) -> str:
        """'occupied' (Optaget), 'preparing' (Klargøring) eller 'standby'."""
        if self.occupied:
            return "occupied"
        return "preparing" if self.prep_target is not None else "standby"

    @property
    def guest_offset(self) -> float:
        """Gæstens valg i °C (gemt som setpunktsstilleren i systemcenteret)."""
        return self.settings.setpoint_offset if self.settings else 0.0

    @property
    def window_sensor(self) -> Optional[str]:
        """Det vinduessensoren melder: 'open', 'closed' eller None ved sensorfejl."""
        if self.window_sensor_fault:
            return None
        return "open" if self.window_open else "closed"

    @property
    def agent_paused(self) -> bool:
        """Står anlægget stille på grund af agenten (vindue eller R7-genstart)?"""
        return self.agent_state in AGENT_PAUSE_STATES

    @property
    def ac_status(self) -> str:
        """'paused' (agenten), 'off' (slukket/manuel kontrol) eller 'on'."""
        if self.agent_paused:
            return "paused"
        if self.locked or self.action in ("off", "manual_review"):
            return "off"
        return "on"

    @classmethod
    def from_number(cls, number: str) -> "Room":
        """Lav en fiktiv, men fast, profil ud fra værelsesnummeret."""
        seed = int(hashlib.md5(number.encode()).hexdigest(), 16) % (2**32)
        rng = random.Random(seed)
        digits = "".join(c for c in number if c.isdigit())
        floor = int(digits[:-2]) if len(digits) >= 3 else 1
        # Tidligere fik hvert værelse et tilfældigt mål på 21-23 °C. Nu har alle 20 °C som
        # standard. Trækket beholdes, så resten af profilen (sol, isolering, belægning) er uændret.
        rng.choice([21.0, 21.5, 22.0, 22.5, 23.0])
        target = config.DEFAULT_TARGET_TEMPERATURE
        start = round(target + rng.uniform(-1.5, 1.5), 1)  # Starttemperaturen varierer stadig lidt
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
            settings=RoomSettings.defaults_for(target),
            bath_temp=round(start + rng.uniform(0.0, 1.5), 1),
        )


class Hotel:
    """Holder alle værelser, alarmer og simuleringens tilstand."""

    def __init__(self, room_numbers: Optional[List[str]] = None, season: str = "vinter",
                 random_windows: bool = False, random_guests: bool = False):
        self.lock = threading.RLock()
        self.agent = WindowAgent()
        self.random_windows = random_windows  # Tilfældige vindueshændelser fra "gæster"
        self.random_guests = random_guests    # Tilfældige check-ins, check-outs og justeringer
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
        self.window_rng = random.Random(2)
        self.guest_rng = random.Random(3)  # Egen generator, så vinduerne er uændrede
        self.agent.reset()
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
                if self.random_windows:
                    self._random_window_event(room)
                if self.random_guests:
                    self._random_guest_event(room)
                self._update_physics(room, outdoor)
                self._read_sensor(room)
                self._update_target(room)
            # Agenten overvåger og handler før temperaturstyringen (højere prioritet)
            if self.agent.enabled:
                self.agent.run_cycle(self)
            for room in self.rooms.values():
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
        if room.window_open:
            loss = WINDOW_LOSS * (outdoor - room.true_temp)
        # Ventilationen sættes også på pause ved manuel kontrol eller agent-pause
        vent_on = ventilation_on(room.settings, room.occupied) and not (room.locked or room.agent_paused)
        room.ventilation_running = vent_on
        if vent_on:
            loss += VENTILATION_LOSS * (outdoor - room.true_temp)
            room.energy_kwh += VENTILATION_KWH
        passive = loss + self.sun_gain(room)

        gap = room.recommended - room.true_temp
        room.fan = effective_fan(room.settings, gap)
        rate = FAN_RATE[room.fan]
        if room.locked:
            hvac = 0.0  # Sikker tilstand: anlægget er slukket
        elif room.agent_paused:
            hvac = 0.0  # Agenten har sat A/C på pause (vindue åbent)
        elif room.action == "heat":
            # Anlægget dækker også varmetabet, så det ikke går i stå tæt på målet (fx i standby)
            hvac = max(0.0, min(rate, gap + 0.2) - min(0.0, passive))
        elif room.action == "cool":
            hvac = min(0.0, max(-rate, gap - 0.2) - max(0.0, passive))
        elif room.action == "off":
            hvac = 0.0  # Slukket for at spare energi
        else:
            # maintain: hold temperaturen og glid langsomt mod anbefalingen
            hvac = max(-rate, min(rate, -passive + 0.3 * gap))

        if room.scenario == "hvac_failure":
            hvac = 0.0
        elif room.scenario == "hvac_stuck_on":
            hvac = HVAC_RATE

        if room.locked or room.agent_paused or room.action in ("off", "manual_review"):
            room.fan = "off"  # Ventilatoren står stille, når anlægget er slukket
        room.hvac_power = hvac
        room.true_temp = round(room.true_temp + passive + hvac + self._oscillation(room), 2)
        room.energy_kwh += abs(hvac) * KWH_PER_DEGREE
        self._update_bathroom(room, outdoor)

    def _oscillation(self, room: Room) -> float:
        """Scenariet 'Temperaturen svinger': mens anlægget kører, pendler temperaturen op
        og ned hvert tick (som et anlæg, der "jager"). Står anlægget stille, falder den til ro.
        Returnerer ændringen, der lægges oven i temperaturen i dette tick."""
        swinging = room.scenario in OSCILLATION_SCENARIOS and room.ac_status == "on"
        new = (-OSCILLATION_SWING if room.oscillation_offset > 0 else OSCILLATION_SWING) if swinging else 0.0
        change = new - room.oscillation_offset
        room.oscillation_offset = new
        return change

    def _update_bathroom(self, room: Room, outdoor: float) -> None:
        """Badeværelset: følger værelsets temperatur og har egen gulvvarme med hysterese."""
        room.floor_heating_on = not room.locked and floor_heating_should_run(
            room.settings, room.bath_temp, room.occupied, room.floor_heating_on
        )
        change = BATH_COUPLING * (room.true_temp - room.bath_temp) + 0.002 * (outdoor - room.bath_temp)
        if room.floor_heating_on:
            change += FLOOR_HEAT_RATE
            room.energy_kwh += FLOOR_HEAT_KWH
        room.bath_temp = round(room.bath_temp + change, 2)

    def _read_sensor(self, room: Room) -> None:
        noise = self.rng.uniform(-0.05, 0.05)
        offset = 9.0 if room.scenario == "sensor_fault" else 0.0
        room.reading = round(room.true_temp + noise + offset, 1)
        room.history = (room.history + [room.reading])[-HISTORY_LENGTH:]

    def _random_window_event(self, room: Room) -> None:
        """Realistiske, tilfældige vindueshændelser: gæster åbner og lukker vinduer."""
        hour = self.sim_time.hour
        if room.window_open:
            if self.window_rng.random() < P_WINDOW_CLOSE:
                room.window_open = False
                logger.info("VINDUE lukket (tilfældig hændelse): værelse %s", room.number)
        elif room.occupied and 7 <= hour < 22 and self.window_rng.random() < P_WINDOW_OPEN:
            room.window_open = True
            logger.info("VINDUE åbnet (tilfældig hændelse): værelse %s", room.number)

    def _random_guest_event(self, room: Room) -> None:
        """Tilfældige gæster: check-out om formiddagen, check-in om eftermiddagen og
        justeringer på termostaten. Bruger sin egen tilfældighedsgenerator."""
        hour = self.sim_time.hour
        draw = self.guest_rng.random()
        if room.occupied:
            if 7 <= hour < 12 and draw < P_CHECK_OUT:
                self._check_out(room, "tilfældig hændelse")
            elif 7 <= hour < 23 and draw > 1 - P_GUEST_ADJUST:
                allowed = min(room.settings.setpoint_offset_range, config.GUEST_OFFSET_RANGE)
                offset = max(-allowed, min(allowed, self.guest_rng.choice(GUEST_CHOICES)))
                self._set_guest_offset(room, offset, "tilfældig hændelse")
        elif room.occupancy_state == "standby" and 14 <= hour < 22 and draw < P_CHECK_IN:
            self._check_in(room, "tilfældig hændelse")

    # --- Gæster og mål ------------------------------------------------------------

    def _update_target(self, room: Room) -> None:
        """Beregn værelsets mål ud fra tilstanden (Optaget / Klargøring / Standby)."""
        base = room.settings.desired_setpoint
        if room.occupied:
            room.prep_target = None
            room.target = round(base + room.guest_offset, 2)
        elif room.prep_target is not None:
            step = config.PREP_RATE_PER_HOUR * TICK_MINUTES / 60
            gap = base - room.prep_target
            if abs(gap) <= step + 1e-9:
                room.prep_target = None
                room.target = base
                logger.info("KLARGØRING færdig: værelse %s er i standby (%.1f °C)", room.number, base)
            else:
                room.prep_target = round(room.prep_target + (step if gap > 0 else -step), 3)
                room.target = round(room.prep_target, 2)
        else:
            room.target = base

    def _check_in(self, room: Room, how: str = "manuelt") -> None:
        room.occupied = True
        room.prep_target = None
        room.settings = room.settings.model_copy(update={"setpoint_offset": 0.0})
        self._update_target(room)
        logger.info("CHECK-IN (%s): værelse %s, mål %.1f °C", how, room.number, room.target)

    def _check_out(self, room: Room, how: str = "manuelt") -> None:
        """Check-out: gæstens valg nulstilles, og målet flyttes gradvist mod 20 °C."""
        current = room.target
        room.occupied = False
        room.settings = room.settings.model_copy(update={"setpoint_offset": 0.0})
        room.prep_target = current if abs(current - room.settings.desired_setpoint) > 1e-9 else None
        self._update_target(room)
        logger.info("CHECK-OUT (%s): værelse %s, klargøring fra %.1f °C", how, room.number, current)

    def _set_guest_offset(self, room: Room, offset: float, how: str = "gæst") -> None:
        room.settings = room.settings.model_copy(update={"setpoint_offset": offset})
        self._update_target(room)
        logger.info("TERMOSTAT (%s): værelse %s, gæstens valg %+.1f °C → mål %.1f °C",
                    how, room.number, offset, room.target)

    def check_in(self, number: str) -> None:
        with self.lock:
            room = self.rooms[number]
            if not room.occupied:
                self._check_in(room)

    def check_out(self, number: str) -> None:
        with self.lock:
            room = self.rooms[number]
            if room.occupied:
                self._check_out(room)

    def set_guest_setpoint(self, number: str, setpoint: float) -> float:
        """Gæstens termostat: vælg 17–23 °C (standard ±3 °C) i trin på 0,5 °C.

        Rejser ValueError, hvis værelset ikke er optaget, eller værdien er uden for området.
        """
        with self.lock:
            room = self.rooms[number]
            if not room.occupied:
                raise ValueError("Termostaten kan kun bruges, når værelset er optaget.")
            base = room.settings.desired_setpoint
            allowed = min(room.settings.setpoint_offset_range, config.GUEST_OFFSET_RANGE)
            offset = round(setpoint - base, 1)
            if abs(offset * 2 - round(offset * 2)) > 1e-6:
                raise ValueError("Termostaten indstilles i trin på 0,5 °C.")
            if abs(offset) > allowed + 1e-9:
                raise ValueError(
                    f"Gæsten kan vælge {base - allowed:.1f}–{base + allowed:.1f} °C "
                    f"(±{allowed:g} °C fra {base:.1f} °C)."
                )
            low, high = self.automation_limits(room)
            if not low - 1e-9 <= setpoint <= high + 1e-9:
                raise ValueError(f"Gæsten kan højst vælge {low:.1f}–{high:.1f} °C.")
            self._set_guest_offset(room, offset)
            return room.target

    def automation_limits(self, room: Room):
        """Det interval, automatikken må styre efter: 17–23 °C, eller teknikerens setpunkt."""
        s = room.settings
        if s.technician_override:
            return (min(config.AUTO_MIN_SETPOINT, s.desired_setpoint),
                    max(config.AUTO_MAX_SETPOINT, s.desired_setpoint))
        return (max(config.AUTO_MIN_SETPOINT, s.comfort_min), min(config.AUTO_MAX_SETPOINT, s.comfort_max))

    def temperature_input(self, room: Room, outdoor: Optional[float] = None,
                          forecast: Optional[List[float]] = None) -> TemperatureInput:
        """Byg input til temperaturstyringen for et værelse.

        window_open sendes ikke med her: i simuleringen ejes vinduesreglen af agenten,
        som er forudsigelig og har højere prioritet end ML-modellerne.
        """
        if outdoor is None:
            outdoor = self.outdoor_at(self.sim_time)
        if forecast is None:
            forecast = self.forecast()
        recent = room.history[-(RECENT_READINGS + 1):-1]
        if room.hvac_active_ticks:
            # Ved "ingen reaktion" må kun målinger fra den periode, anlægget har kørt, tælle med.
            # Ellers kan fx en stigning før kølingen startede ligne, at kølingen ikke virker.
            recent = recent[-room.hvac_active_ticks:]
        hvac_mode = room.action if room.action in ("heat", "cool") else None
        # Svingninger vurderes kun på målinger fra den periode, anlægget har kørt (højst 1 time)
        on_ticks = min(room.hvac_on_ticks, RECENT_READINGS)
        oscillation_window = room.history[-(on_ticks + 1):-1] if on_ticks else []
        return TemperatureInput(
            room_temperature=room.reading,
            outdoor_temperature=outdoor,
            forecast_temperatures=forecast,
            hour=self.sim_time.hour,
            occupied=room.occupied,
            # Automatikken får aldrig et mål uden for 17–23 °C (teknikerens setpunkt lægges på
            # bagefter i apply_settings)
            target_temperature=service.clamp_to_automation_limits(room.target),
            recent_room_temperatures=recent,
            hvac_active_minutes=room.hvac_active_ticks * TICK_MINUTES,
            hvac_mode=hvac_mode,
            hvac_running=on_ticks > 0,
            oscillation_window=oscillation_window,
            decision_model=self.decision_model,
            tolerance=room.settings.hysteresis,
        )

    def _decide(self, room: Room, outdoor: float, forecast: List[float]) -> None:
        if room.locked:
            # Anlægget er slukket. Vi overvåger stadig og alarmerer, men regulerer ikke.
            room.action, room.adjustment = "manual_review", 0.0
            room.climate_mode = "off"
            room.explanation = (
                "Værelset afventer manuel kontrol. Anlægget er slukket, indtil en medarbejder "
                "har kvitteret for alarmen."
            )
            room.setpoint_history = (room.setpoint_history + [room.recommended])[-HISTORY_LENGTH:]
            check = anomaly.detect(room.reading, room.history[-(RECENT_READINGS + 1):-1])
            room.anomaly_types = check.anomaly_types
            for anomaly_type, message in zip(check.anomaly_types, check.alerts):
                self._raise_alert(room, anomaly_type, message)
            return

        data = self.temperature_input(room, outdoor, forecast)
        result = service.recommend(data, log=False)
        action, explanation = result.action, result.explanation
        if room.agent_paused and action != "manual_review":
            # Agentens driftsregel går forud for ML: A/C forbliver slukket.
            action = "off"
            explanation = {
                "paused_window_open": "A/C er sat på pause af agenten, fordi vinduet er åbent.",
                "restarting": "Agenten genstarter anlægget (simuleret), fordi temperaturen svinger.",
            }.get(
                room.agent_state,
                "Vinduet er lukket. Agenten venter lidt, før temperaturstyringen genoptages.",
            )
            if result.alerts:
                explanation += " " + " ".join(result.alerts)

        recommended = result.recommended_temperature
        adjustment = result.adjustment if action == result.action else 0.0
        if not room.agent_paused and action != "manual_review":
            # Systemcenterets indstillinger (standby, faste grænser, varme/køl fra)
            climate = apply_settings(
                room.settings, room.reading, room.occupied, action, recommended, room.action
            )
            if climate.action != action:
                adjustment = 0.0
                if climate.action in ("heat", "cool"):
                    adjustment = round(max(-2.0, min(2.0, climate.recommended - room.reading)), 1)
            action, recommended = climate.action, climate.recommended
            if climate.note:
                explanation = climate.note + " " + explanation
            explanation = self._occupancy_note(room) + explanation
        room.climate_mode = (
            "off" if room.agent_paused or action == "manual_review"
            else climate_mode(action, room.settings, room.occupied)
        )

        if action != room.action:
            logger.info(
                "HANDLING værelse %s: %s -> %s (%.1f °C)",
                room.number, room.action, action, room.reading,
            )
        if action in ("heat", "cool") and action == room.action:
            room.hvac_active_ticks += 1
        elif action in ("heat", "cool"):
            room.hvac_active_ticks = 1
        else:
            room.hvac_active_ticks = 0

        room.action = action
        room.adjustment = adjustment
        room.recommended = recommended
        room.confidence = result.confidence
        room.explanation = explanation
        room.anomaly_types = result.anomaly_types
        room.models = result.models.model_dump() if result.models else None
        room.setpoint_history = (room.setpoint_history + [room.recommended])[-HISTORY_LENGTH:]

        manual = result.action == "manual_review"
        for anomaly_type, message in zip(result.anomaly_types, result.alerts):
            if anomaly_type == "oscillation" and self.agent.enabled:
                continue  # Agentens regel R7 håndterer svingninger og alarmerer selv ved behov
            # Ender det i manuel kontrol, sendes én samlet mail via sagen "Kræver tekniker"
            self._raise_alert(room, anomaly_type, message, notify=not manual)
        if manual:
            active_minutes = data.hvac_active_minutes
            self.require_technician(room, *self._manual_review_case(result.anomaly_types, result.alerts,
                                                                    active_minutes, data.hvac_mode))
            room.hvac_active_ticks = 0
        # Hvor længe har anlægget kørt uafbrudt? (bruges til svingningsdetektion)
        room.hvac_on_ticks = room.hvac_on_ticks + 1 if room.ac_status == "on" else 0

    @staticmethod
    def _occupancy_note(room: Room) -> str:
        if room.occupancy_state == "occupied":
            if room.guest_offset:
                return (f"Optaget: gæsten har valgt {room.target:.1f} °C "
                        f"({room.guest_offset:+.1f} °C fra {room.settings.desired_setpoint:.1f} °C). ")
            return ""
        if room.occupancy_state == "preparing":
            return (f"Klargøring: målet flyttes {config.PREP_RATE_PER_HOUR:g} °C i timen mod "
                    f"{room.settings.desired_setpoint:.1f} °C (nu {room.target:.1f} °C). ")
        return ""

    @staticmethod
    def _manual_review_case(types: List[str], alerts: List[str], active_minutes: int,
                            hvac_mode: Optional[str]):
        """Årsag, hvad automatikken har forsøgt, og forslag for en manual_review-situation."""
        cause = " ".join(alerts) or "Data ser upålidelige ud."
        if "no_response" in types:
            mode = {"heat": "varmet", "cool": "kølet"}.get(hvac_mode, "reguleret")
            attempted = (f"Anlægget har {mode} i {active_minutes} min uden effekt. Automatikken har "
                         "derefter stoppet reguleringen og slukket anlægget (sikker tilstand).")
            suggestion = ("Kontrollér anlægget (ventil, blæser, strøm) og temperaturføleren, og om et "
                          "vindue eller en dør står åbent.")
        else:
            attempted = ("Automatikken har ikke reguleret på den upålidelige måling. Anlægget er "
                         "slukket (sikker tilstand), og setpunktet er uændret.")
            suggestion = "Kontrollér og kalibrér temperaturføleren, og tjek dens kabel og placering."
        return cause, attempted, suggestion

    # --- Kræver tekniker (R8) ---------------------------------------------------------

    def open_technician_case(self, number: str) -> Optional[Alert]:
        return next((a for a in self.alerts if a.room == number and a.type == TECHNICIAN_ALERT
                     and not a.acknowledged), None)

    def require_technician(self, room: Room, cause: str, attempted: str, suggestion: str) -> Alert:
        """Stop automatikken på værelset og opret en sag "Kræver tekniker" (regel R8).

        Værelset sættes i manuel kontrol (anlægget slukkes), der oprettes en kritisk alarm med
        årsag, forsøg og forslag, sagen logges i agentens hændelseslog, og der sendes mail.
        Er der allerede en åben sag på værelset, oprettes ingen ny.
        """
        room.locked = True
        room.hvac_active_ticks = 0
        room.tech_ticks = 0
        existing = self.open_technician_case(room.number)
        if existing:
            return existing
        alert = self._raise_alert(
            room, TECHNICIAN_ALERT, f"Kræver tekniker: {cause}",
            cause=cause, attempted=attempted, suggestion=suggestion,
        )
        self.agent.log_event(
            self, room, "Kræver tekniker",
            f"Automatikken stopper. Årsag: {cause} Forsøgt: {attempted}",
            f"Manuel kontrol, alarm og mail oprettet. Forslag: {suggestion}", "R8", "warning",
        )
        return alert

    def resolve_technician(self, number: str) -> int:
        """Teknikeren afslutter sagen: alle værelsets åbne alarmer kvitteres, og styringen
        genoptages. Returnerer antallet af kvitterede alarmer."""
        with self.lock:
            open_alerts = [a for a in self.alerts if a.room == number and not a.acknowledged]
            for alert in open_alerts:
                self.acknowledge(alert.id)
            room = self.rooms[number]
            if open_alerts:
                self.agent.log_event(self, room, "Sag afsluttet af tekniker",
                                     f"{len(open_alerts)} alarm(er) kvitteret",
                                     "Temperaturstyringen genoptages", "R8", "info")
            return len(open_alerts)

    def _tick_scenario(self, room: Room) -> None:
        if room.scenario and room.scenario_ticks_left is not None:
            room.scenario_ticks_left -= 1
            if room.scenario_ticks_left <= 0:
                logger.info("SCENARIE slut: værelse %s %s", room.number, room.scenario)
                room.scenario = None

    # --- Alarmer ---------------------------------------------------------------

    def has_open_alert(self, number: str, critical_only: bool = False) -> bool:
        return any(
            a.room == number and not a.acknowledged
            and (not critical_only or a.severity == "critical")
            for a in self.alerts
        )

    def raise_alert(self, room: Room, anomaly_type: str, message: str, notify: bool = True) -> None:
        self._raise_alert(room, anomaly_type, message, notify=notify)

    def _raise_alert(self, room: Room, anomaly_type: str, message: str, notify: bool = True,
                     **case) -> Optional[Alert]:
        already_open = any(
            a.room == room.number and a.type == anomaly_type and not a.acknowledged
            for a in self.alerts
        )
        if already_open:
            return None
        severity = "warning" if anomaly_type in ("very_cold", "very_hot", "oscillation") else "critical"
        alert = Alert(
            id=self.next_alert_id,
            room=room.number,
            time=self.sim_time.strftime("%d-%m %H:%M"),
            type=anomaly_type,
            severity=severity,
            message=message,
            **case,
        )
        self.next_alert_id += 1
        self.alerts.append(alert)
        logger.warning("ALARM #%d værelse %s: %s", alert.id, room.number, message)
        if notify:
            notifier.notify_alert(alert, room)  # Mail (hvis sat op i .env)
        return alert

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
                room.tech_ticks = 0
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

    # --- Simulerede aktuatorer (bruges af agenten) -----------------------------------

    def pause_hvac(self, number: str, state: str = "paused_window_open") -> None:
        """Simuleret kommando: sluk A/C i værelset (agent-pause).

        state="restarting" bruges af R7 til en genstart. I demo-scenariet, som en genstart
        kan reparere, afslutter genstarten scenariet (flaget i OSCILLATION_SCENARIOS).
        """
        with self.lock:
            room = self.rooms[number]
            room.agent_state = state
            if state == "restarting" and OSCILLATION_SCENARIOS.get(room.scenario):
                logger.info("SCENARIE repareret af genstart: værelse %s %s", number, room.scenario)
                room.scenario = None
                room.scenario_ticks_left = 0
            room.action, room.adjustment, room.hvac_active_ticks = "off", 0.0, 0
            room.climate_mode = "off"

    def resume_hvac(self, number: str) -> None:
        """Simuleret kommando: giv temperaturstyringen kontrollen tilbage."""
        with self.lock:
            room = self.rooms[number]
            room.agent_state = "normal"
            if not room.locked:
                room.action = "maintain"

    def oscillation_detected(self, number: str) -> bool:
        """Svinger temperaturen lige nu? (samme detektion som styringen, med sensorfejl først)"""
        with self.lock:
            data = self.temperature_input(self.rooms[number])
            check = anomaly.detect(
                data.room_temperature, data.recent_room_temperatures, data.hvac_active_minutes,
                data.hvac_mode, data.hvac_running, data.oscillation_window,
            )
            return "oscillation" in check.anomaly_types

    def reset_oscillation_window(self, number: str) -> None:
        """Start svingningsdetektionen forfra, så gamle målinger ikke tæller med igen."""
        with self.lock:
            self.rooms[number].hvac_on_ticks = 0

    def set_hysteresis(self, number: str, value: float) -> float:
        """Simuleret kommando: ændr værelsets hysterese (valideres som i systemcenteret)."""
        return self.update_settings(number, RoomSettingsUpdate(hysteresis=value)).hysteresis

    def recommend_for(self, number: str):
        """Hent en frisk temperaturanbefaling for et værelse (uden at ændre noget)."""
        with self.lock:
            return service.recommend(self.temperature_input(self.rooms[number]), log=False)

    # --- Systemcenter: indstillinger ----------------------------------------------------

    def update_settings(self, number: str, update: RoomSettingsUpdate) -> RoomSettings:
        """Validér og gem nye indstillinger. Ændrer kun simuleringen. Rejser ValueError ved fejl."""
        with self.lock:
            room = self.rooms[number]
            new = update.merged(room.settings)  # Validerer hele kombinationen
            changed = {
                k: v for k, v in new.model_dump().items() if room.settings.model_dump()[k] != v
            }
            room.settings = new
            if not room.occupied and new.setpoint_offset:
                # Gæstens valg gælder kun et optaget værelse
                room.settings = new = new.model_copy(update={"setpoint_offset": 0.0})
            self._update_target(room)
            logger.info("SYSTEMCENTER værelse %s: %s", number, changed or "ingen ændringer")
            return new

    def device_status(self, room: Room) -> dict:
        """Status for varme, A/C (køling) og ventilation, som systemcenteret viser dem."""
        def unit(enabled: bool, running: bool, running_text: str) -> str:
            if room.locked:
                return "Spærret (manuel kontrol)"
            if room.agent_paused:
                return "Pause (agent)"
            if not enabled:
                return "Slået fra"
            return running_text if running else "Klar"

        vent = ventilation_on(room.settings, room.occupied)
        mode = room.settings.ventilation
        paused = room.locked or room.agent_paused
        return {
            "heating": unit(room.settings.heating_enabled, room.action == "heat", "Varmer"),
            "cooling": unit(room.settings.cooling_enabled, room.action == "cool", "Køler"),
            "ventilation": "Pause" if paused and vent else
            ("Kører" if vent else "Slukket") + (" (auto)" if mode == "auto" else ""),
            "fan": FAN_LABELS[room.fan] + (" (auto)" if room.settings.fan_speed == "auto" else ""),
        }

    def schematic(self, room: Room) -> dict:
        """Tal til værelsesskemaet: spjæld, ventilator, ventiler og badeværelse (alt simuleret)."""
        max_rate = max(FAN_RATE.values())
        heat_valve = round(min(100.0, max(0.0, room.hvac_power) / max_rate * 100))
        cool_valve = round(min(100.0, max(0.0, -room.hvac_power) / max_rate * 100))
        s = room.settings
        if not s.floor_heating_enabled:
            floor = "Slået fra"
        elif room.locked:
            floor = "Spærret (manuel kontrol)"
        else:
            floor = "Indkoblet" if room.floor_heating_on else "Udkoblet"
        return {
            "supply_damper": "Åben" if room.ventilation_running else "Lukket",
            "exhaust_damper": "Åben" if room.ventilation_running else "Lukket",
            "fan_step": FAN_STEP[room.fan],
            "fan_percent": FAN_PERCENT[room.fan],
            "fan_mode": "Auto" if s.fan_speed == "auto" else "Manuel",
            "heating_valve": heat_valve,
            "cooling_valve": cool_valve,
            "bathroom": {
                "temperature": round(room.bath_temp, 1),
                "setpoint": bathroom_target(s, room.occupied),
                "hysteresis": s.bathroom_hysteresis,
                "floor_heating": floor,
                "floor_heating_on": room.floor_heating_on,
            },
        }

    def room_status(self, room: Room) -> str:
        """Værelsets status til bundlinjen: komfort, standby, pause eller manuel kontrol."""
        if room.locked:
            return "Manuel kontrol"
        if room.agent_state == "restarting":
            return "Genstarter (agent)"
        if room.agent_paused:
            return "Pause (vindue åbent)"
        if room.occupied or not room.settings.standby_enabled:
            return "Komfort"
        if room.occupancy_state == "preparing":
            return "Klargøring"
        return "Standby"

    def comfort_status(self, room: Room) -> str:
        s = room.settings
        if room.reading < s.comfort_min:
            return "under"
        if room.reading > s.comfort_max:
            return "over"
        return "inside"

    # --- Vinduer --------------------------------------------------------------------

    def set_window(self, number: str, is_open: bool) -> None:
        """Simulér at en gæst åbner eller lukker vinduet."""
        with self.lock:
            self.rooms[number].window_open = is_open
            logger.info("VINDUE %s (manuelt): værelse %s", "åbnet" if is_open else "lukket", number)

    def set_window_sensor_fault(self, number: str, fault: bool) -> None:
        """Simulér at vinduessensoren svigter (melder ingen gyldig værdi) eller repareres."""
        with self.lock:
            self.rooms[number].window_sensor_fault = fault
            logger.info("VINDUESSENSOR %s: værelse %s", "fejl" if fault else "repareret", number)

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
        """Bruges af det gamle "optaget"-flueben: svarer til check-in/check-out."""
        if occupied:
            self.check_in(number)
        else:
            self.check_out(number)

    # --- Til dashboardet ---------------------------------------------------------

    def status_of(self, room: Room) -> str:
        if room.locked:
            return "critical"
        if room.anomaly_types:
            return "warning"
        if room.agent_state != "normal":
            return "paused"  # Vindue-pause eller R7-forløb (afhjælpning/genstart/verifikation)
        return "ok"

    def guest_info(self, room: Room) -> dict:
        """Tilstand og gæstetermostat til værelsespanelet."""
        s = room.settings
        allowed = min(s.setpoint_offset_range, config.GUEST_OFFSET_RANGE)
        low, high = self.automation_limits(room)
        return {
            "occupancy_state": room.occupancy_state,
            "occupancy_label": OCCUPANCY_LABELS[room.occupancy_state],
            "standard_temperature": s.desired_setpoint,
            "guest_offset": room.guest_offset,
            "guest_setpoint": round(s.desired_setpoint + room.guest_offset, 1),
            "guest_min": max(low, s.desired_setpoint - allowed),
            "guest_max": min(high, s.desired_setpoint + allowed),
            "prep_target": None if room.prep_target is None else round(room.prep_target, 1),
            "automation_limits": [low, high],
            "technician_override": s.technician_override,
        }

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
                **self.guest_info(r),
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
                "window": r.window_sensor or "fault",
                "ac": r.ac_status,
                "climate_mode": r.climate_mode,
                "devices": self.device_status(r),
                "comfort": self.comfort_status(r),
                "schematic": self.schematic(r),
                "room_status": self.room_status(r),
                "settings": r.settings.model_dump(),
                "active_alerts": [
                    a.__dict__ for a in reversed(self.alerts) if a.room == r.number and not a.acknowledged
                ],
                "agent_state": r.agent_state,
                "agent_last": r.agent_last,
                "agent_events": self.agent.events_for(r.number, limit=10),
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
                        "occupancy_state": r.occupancy_state,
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
                        "window": r.window_sensor or "fault",
                        "ac": r.ac_status,
                        "climate_mode": r.climate_mode,
                        "agent_state": r.agent_state,
                        "agent_touched": r.agent_last is not None,
                    }
                    for r in self.rooms.values()
                ],
                "alerts": [a.__dict__ for a in reversed(self.alerts)],
                "agent": self.agent.status(),
                "random_windows": self.random_windows,
                "random_guests": self.random_guests,
                "automation_limits": [config.AUTO_MIN_SETPOINT, config.AUTO_MAX_SETPOINT],
            }


# Én delt simulering for hele API'et (med tilfældige vinduer og gæster slået til)
hotel = Hotel(random_windows=True, random_guests=True)
