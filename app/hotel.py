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

Alle hændelser (styringsskift, agent, alarmer, vinduer, scenarier, indstillinger, mail og
system) skrives til den fælles hændelseslog i app/events.py (`hotel.events`). Styringen
logges KUN, når handlingen skifter, så 404 værelser × ticks ikke drukner loggen.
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
from app.agent import WindowAgent
from app.events import TECHNICIAN, WHOLE_HOTEL, Event, EventLog, temp
from app.notifier import notifier
from app.room_settings import (
    FAN_LABELS, FAN_RATE, FIELD_LABELS, K_FIELDS, RoomSettings, RoomSettingsUpdate, apply_settings, climate_mode,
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
# Hvilken model der traf styringsbeslutningen (kilde i hændelsesloggen)
MODEL_SOURCES = {"rules": "regelbaseret styring", "decision_tree": "beslutningstræ"}
ANOMALY_LABELS = {
    "window_sensor_fault": "vinduessensor fejl",
    "very_cold": "meget koldt",
    "very_hot": "meget varmt",
    "sensor_out_of_range": "urealistisk måling",
    "sudden_change": "pludseligt spring",
    "no_response": "ingen reaktion fra anlægget",
    "oscillation": "temperaturen svinger",
    "oscillation_persistent": "svingninger efter genstart",
}
# Konkret forslag til teknikeren, når værelset går i manuel kontrol (første match vinder)
TECHNICIAN_HINTS = [
    ("sensor_out_of_range", "Kontrollér temperatursensoren i værelse {n}: den måler {t}, hvilket er urealistisk."),
    ("sudden_change", "Kontrollér temperatursensoren i værelse {n}: målingen sprang pludseligt."),
    ("no_response", "Kontrollér varme-/køleanlægget i værelse {n}: temperaturen reagerer ikke, selvom det kører. "
                    "Tjek også, om et vindue står åbent."),
]
ACTION_SENTENCES = {
    "heat": "varmes op",
    "cool": "køles ned",
    "maintain": "holder temperaturen",
    "off": "slukker anlægget",
}
ACTION_RESULTS = {
    "heat": "Anlægget varmer (simuleret)",
    "cool": "Anlægget køler (simuleret)",
    "maintain": "Anlægget holder temperaturen (simuleret)",
    "off": "Anlægget er slukket (simuleret)",
    "manual_review": "Anlægget er slukket (manuel kontrol)",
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
    acknowledged_by: Optional[str] = None
    acknowledged_at: Optional[str] = None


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
            settings=RoomSettings.defaults_for(target),
            bath_temp=round(start + rng.uniform(0.0, 1.5), 1),
        )


class Hotel:
    """Holder alle værelser, alarmer og simuleringens tilstand."""

    def __init__(self, room_numbers: Optional[List[str]] = None, season: str = "vinter",
                 random_windows: bool = False):
        self.lock = threading.RLock()
        self.events = EventLog()  # Den fælles hændelseslog (app/events.py)
        self.agent = WindowAgent()
        self.random_windows = random_windows  # Tilfældige vindueshændelser fra "gæster"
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
        self.agent.reset()
        self.events.reset()
        self.log("system", "info",
                 f"Simuleringen er nulstillet med {len(self.rooms)} værelser og årstiden {self.season}.",
                 resultat="Ny, fiktiv start: alle værelser, alarmer og hændelser er startet forfra.",
                 kilde="system")

    # --- Hændelseslog ----------------------------------------------------------------

    def log(self, kategori: str, alvorlighed: str, haendelse: str, room: Optional["Room"] = None,
            **fields) -> Event:
        """Skriv én hændelse til den fælles log (med simuleret tid, værelse og etage)."""
        return self.events.add(
            kategori, alvorlighed, haendelse,
            vaerelse=room.number if room else WHOLE_HOTEL,
            etage=room.floor if room else None,
            sim_time=self.sim_time, **fields,
        )

    @property
    def model_source(self) -> str:
        return MODEL_SOURCES.get(self.decision_model, self.decision_model)

    def resolve_case(self, event_id: int, af: str = "Tekniker", note: str = "") -> Event:
        """Markér en kræver_tekniker-sag som håndteret. Rejser KeyError, hvis den ikke er åben.

        Værelsets tilstand ændres ikke: en manuel kontrol ophæves stadig kun ved at
        kvittere for værelsets alarmer.
        """
        with self.lock:
            case = self.events.resolve(event_id, af, self.sim_time, note)
            self._log_case_resolved(case, af, "markeret som håndteret" + (f" ({note})" if note else ""))
            return case

    def _log_case_resolved(self, case: Event, af: str, how: str) -> None:
        room = self.rooms.get(case.vaerelse)
        self.log(
            "tekniker", "handling",
            f"Sagen #{case.id} for værelse {case.vaerelse} er løst: {how} af {af}.",
            room,
            aarsag=f"Sagen gjaldt: {case.haendelse}",
            resultat="Sagen er lukket og fjernet fra listen \"Kræver tekniker\".",
            kilde="tekniker",
        )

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
                self._update_physics(room, outdoor)
                self._read_sensor(room)
            # Agenten overvåger og handler før temperaturstyringen (højere prioritet)
            if self.agent.enabled:
                self.agent.run_cycle(self)
            for room in self.rooms.values():
                self._decide(room, outdoor, forecast)
                self._tick_scenario(room)
            if self.weather:
                self.weather_ticks_left -= 1
                if self.weather_ticks_left <= 0:
                    self.log("vejr", "info",
                             f"Vejrscenariet {WEATHER_SCENARIOS[self.weather][2]} er slut.",
                             resultat="Udetemperaturen følger igen den normale døgnkurve.",
                             kilde="simulering")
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
                self._log_window(room, False, "tilfældig hændelse: en gæst lukkede det")
        elif room.occupied and 7 <= hour < 22 and self.window_rng.random() < P_WINDOW_OPEN:
            room.window_open = True
            self._log_window(room, True, "tilfældig hændelse: en gæst åbnede det")

    def _log_window(self, room: Room, is_open: bool, how: str) -> None:
        if room.window_sensor_fault:
            result = "Vinduessensoren er defekt, så hverken styringen eller agenten kan se det."
        elif self.agent.enabled:
            result = "Agenten vurderer vinduet i næste skridt."
        else:
            result = "Agenten er stoppet, så A/C påvirkes ikke automatisk."
        self.log("vindue", "info",
                 f"Vinduet i værelse {room.number} er {'åbnet' if is_open else 'lukket'} ({how}).",
                 room, resultat=result, kilde="simulering")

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
            target_temperature=room.target,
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
        room.climate_mode = (
            "off" if room.agent_paused or action == "manual_review"
            else climate_mode(action, room.settings, room.occupied)
        )

        if action != room.action:
            if action == "manual_review":
                self._open_manual_review_case(room, result)
            else:
                self._log_control_change(room, action, recommended, adjustment, explanation)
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

        for anomaly_type, message in zip(result.anomaly_types, result.alerts):
            if anomaly_type == "oscillation" and self.agent.enabled:
                continue  # Agentens regel R7 håndterer svingninger og alarmerer selv ved behov
            self._raise_alert(room, anomaly_type, message)
        if result.action == "manual_review":
            room.locked = True
            room.hvac_active_ticks = 0
        # Hvor længe har anlægget kørt uafbrudt? (bruges til svingningsdetektion)
        room.hvac_on_ticks = room.hvac_on_ticks + 1 if room.ac_status == "on" else 0

    def _log_control_change(self, room: Room, action: str, recommended: float,
                            adjustment: float, explanation: str) -> None:
        """Styringen skifter handling (fx varme → køl). Logges én gang pr. skift."""
        if room.reading < recommended - 0.05:
            relation = "under"
        elif room.reading > recommended + 0.05:
            relation = "over"
        else:
            relation = "lig med"
        verb = ACTION_SENTENCES.get(action, action)
        result = ACTION_RESULTS.get(action, action)
        if action in ("heat", "cool"):
            result += f", regulering {adjustment:+.1f} °C i dette skridt".replace(".", ",")
        previous = ACTION_RESULTS.get(room.action, room.action).split(" (")[0].lower()
        self.log(
            "styring", "handling" if action in ("heat", "cool") else "info",
            f"Værelse {room.number} {verb}: {temp(room.reading)} er {relation} anbefalet "
            f"{temp(recommended)} ({self.model_source}).",
            room,
            aarsag=explanation.strip(),
            resultat=f"{result}. Før: {previous}.",
            kilde=self.model_source,
        )

    def _open_manual_review_case(self, room: Room, result) -> None:
        """Værelset går i manuel kontrol: systemet kan ikke selv løse problemet."""
        labels = ", ".join(ANOMALY_LABELS.get(t, t) for t in result.anomaly_types) or "ukendt årsag"
        hint = next(
            (text for t, text in TECHNICIAN_HINTS if t in result.anomaly_types),
            "Kontrollér værelse {n}: mål temperaturen manuelt, og tjek sensor og anlæg.",
        )
        self.log(
            "styring", TECHNICIAN,
            f"Værelse {room.number} er sat i manuel kontrol, fordi målingerne ser upålidelige "
            f"ud ({labels}).",
            room,
            aarsag=" ".join(result.alerts) or result.explanation,
            resultat="Anlægget er slukket (sikker tilstand), indtil en tekniker kvitterer for alarmen.",
            forsoegt="Systemet har slukket anlægget, oprettet en alarm og regulerer ikke selv videre "
                     "på upålidelige data.",
            forslag=hint.format(n=room.number, t=temp(room.reading)),
            kilde=self.model_source,
            noegle="manual_review",
        )

    def _tick_scenario(self, room: Room) -> None:
        if room.scenario and room.scenario_ticks_left is not None:
            room.scenario_ticks_left -= 1
            if room.scenario_ticks_left <= 0:
                self.log("scenarie", "info",
                         f"Scenariet \"{ROOM_SCENARIOS[room.scenario][1]}\" på værelse {room.number} er slut.",
                         room, resultat="Værelset kører igen uden indlagt fejl.", kilde="simulering")
                room.scenario = None

    # --- Alarmer ---------------------------------------------------------------

    def has_open_alert(self, number: str, critical_only: bool = False) -> bool:
        return any(
            a.room == number and not a.acknowledged
            and (not critical_only or a.severity == "critical")
            for a in self.alerts
        )

    def raise_alert(self, room: Room, anomaly_type: str, message: str,
                    kilde: Optional[str] = None) -> None:
        self._raise_alert(room, anomaly_type, message, kilde)

    def _raise_alert(self, room: Room, anomaly_type: str, message: str,
                     kilde: Optional[str] = None) -> None:
        already_open = any(
            a.room == room.number and a.type == anomaly_type and not a.acknowledged
            for a in self.alerts
        )
        if already_open:
            return
        severity = "warning" if anomaly_type in ("very_cold", "very_hot", "oscillation") else "critical"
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
        level = "advarsel" if severity == "warning" else "kritisk"
        self.log(
            "alarm", "advarsel",
            f"Alarm #{alert.id} er oprettet for værelse {room.number}: "
            f"{ANOMALY_LABELS.get(anomaly_type, anomaly_type)} ({level}).",
            room, aarsag=message,
            resultat="Alarmen vises i dashboardet og afventer kvittering. Mail sendes, hvis det er sat op.",
            kilde=kilde or self.model_source,
        )
        # Mail (hvis sat op i .env). Resultatet logges, når mailen er sendt eller fejlet.
        notifier.watch(alert, self._mail_logger(alert, room))
        notifier.notify_alert(alert, room)

    def _mail_logger(self, alert: Alert, room: Room):
        def on_result(status: str, detail: Optional[str]) -> None:
            if status == "sent":
                self.log("mail", "info", f"Mail om alarm #{alert.id} for værelse {room.number} er sendt.",
                         room, resultat=f"Sendt til {detail}." if detail else "Sendt.", kilde="system")
            else:
                self.log("mail", "advarsel",
                         f"Mail om alarm #{alert.id} for værelse {room.number} blev ikke sendt.",
                         room, aarsag=detail or "", resultat="Alarmen ses stadig i dashboardet.",
                         kilde="system")
        return on_result

    def acknowledge(self, alert_id: int, af: str = "Tekniker") -> Alert:
        """Kvittér for en alarm. Er alle værelsets alarmer kvitteret, låses det op,
        og værelsets åbne kræver_tekniker-sager markeres som løst."""
        with self.lock:
            alert = next(a for a in self.alerts if a.id == alert_id)
            already = alert.acknowledged
            alert.acknowledged = True
            if not already:
                alert.acknowledged_by = af
                alert.acknowledged_at = self.sim_time.strftime("%d-%m %H:%M")
            room = self.rooms.get(alert.room)
            remaining = [a for a in self.alerts if a.room == alert.room and not a.acknowledged]
            if room and not remaining:
                was_locked = room.locked
                room.locked = False
                room.action = "maintain"
                room.hvac_active_ticks = 0
                result = ("Alle værelsets alarmer er kvitteret. Manuel kontrol er ophævet, og "
                          "temperaturstyringen genoptages." if was_locked
                          else "Alle værelsets alarmer er kvitteret.")
            else:
                result = f"Værelset har stadig {len(remaining)} åben(e) alarm(er)."
            if not already:
                self.log(
                    "alarm", "handling",
                    f"Alarm #{alert.id} for værelse {alert.room} er kvitteret af {af} "
                    f"kl. {alert.acknowledged_at} (simuleret tid).",
                    room, aarsag=alert.message, resultat=result, kilde="tekniker",
                )
            if room and not remaining:
                for case in self.events.open_for_room(room.number):
                    self.events.resolve(case.id, af, self.sim_time, "Kvitteret for værelsets alarmer")
                    self._log_case_resolved(case, af, "teknikeren har kvitteret for værelsets alarmer")
            return alert

    # --- Scenarier og indstillinger -----------------------------------------------

    def start_room_scenario(self, number: str, scenario: str) -> None:
        with self.lock:
            room = self.rooms[number]
            room.scenario = scenario
            room.scenario_ticks_left = ROOM_SCENARIOS[scenario][0]
            ticks, label = ROOM_SCENARIOS[scenario]
            self.log("scenarie", "handling",
                     f"Scenariet \"{label}\" er startet på værelse {number}.",
                     room, resultat=f"Fejlen er lagt ind i simuleringen i {ticks * TICK_MINUTES} min.",
                     kilde="simulering")

    def stop_room_scenario(self, number: str) -> None:
        """Afslut et scenarie før tid, fx 'luk vinduet'."""
        with self.lock:
            room = self.rooms[number]
            if room.scenario:
                self.log("scenarie", "info",
                         f"Scenariet \"{ROOM_SCENARIOS[room.scenario][1]}\" på værelse {number} er "
                         "stoppet manuelt.",
                         room, resultat="Værelset kører igen uden indlagt fejl.", kilde="tekniker")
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
                self.log("scenarie", "info",
                         f"Scenariet \"{ROOM_SCENARIOS[room.scenario][1]}\" på værelse {number} er "
                         "afsluttet af agentens genstart.",
                         room, resultat="I dette demo-scenarie fjerner genstarten fejlen.",
                         kilde="simulering")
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

    def set_hysteresis(self, number: str, value: float, kilde: str = "agent (regel R7)") -> float:
        """Simuleret kommando: ændr værelsets hysterese (valideres som i systemcenteret)."""
        return self.update_settings(number, RoomSettingsUpdate(hysteresis=value), kilde).hysteresis

    def recommend_for(self, number: str):
        """Hent en frisk temperaturanbefaling for et værelse (uden at ændre noget)."""
        with self.lock:
            return service.recommend(self.temperature_input(self.rooms[number]), log=False)

    # --- Systemcenter: indstillinger ----------------------------------------------------

    def update_settings(self, number: str, update: RoomSettingsUpdate,
                        kilde: str = "tekniker") -> RoomSettings:
        """Validér og gem nye indstillinger. Ændrer kun simuleringen. Rejser ValueError ved fejl."""
        with self.lock:
            room = self.rooms[number]
            new = update.merged(room.settings)  # Validerer hele kombinationen
            old = room.settings.model_dump()
            changed = {k: (old[k], v) for k, v in new.model_dump().items() if old[k] != v}
            room.settings = new
            room.target = new.desired_setpoint
            if changed:
                self.log(
                    "indstillinger", "handling",
                    f"Indstillingerne for værelse {number} er ændret"
                    + (" af agenten: " if kilde.startswith("agent") else " i systemcenteret: ")
                    + "; ".join(_setting_change(k, a, b) for k, (a, b) in changed.items()) + ".",
                    room,
                    aarsag="Ændret af agenten (midlertidig afhjælpning)" if kilde.startswith("agent")
                    else "Ændret manuelt i systemcenteret",
                    resultat="Gemt (kun i simuleringen). Styringen bruger de nye værdier fra næste skridt.",
                    kilde=kilde,
                )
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
            room = self.rooms[number]
            if room.window_open == is_open:
                return  # Ingen ændring, intet at logge
            room.window_open = is_open
            self._log_window(room, is_open, "manuelt i dashboardet")

    def set_window_sensor_fault(self, number: str, fault: bool) -> None:
        """Simulér at vinduessensoren svigter (melder ingen gyldig værdi) eller repareres."""
        with self.lock:
            room = self.rooms[number]
            if room.window_sensor_fault == fault:
                return
            room.window_sensor_fault = fault
            if fault:
                self.log("sensor", "advarsel",
                         f"Vinduessensoren i værelse {number} er gået i fejl (simuleret) og melder "
                         "ingen gyldig værdi.",
                         room, resultat="Agenten vurderer sensoren i næste skridt (regel R4)."
                         if self.agent.enabled else "Agenten er stoppet og reagerer ikke.",
                         kilde="simulering")
            else:
                self.log("sensor", "info",
                         f"Vinduessensoren i værelse {number} er repareret og melder igen en gyldig værdi.",
                         room, resultat="Agenten overvåger vinduet normalt igen.", kilde="tekniker")

    def start_weather(self, scenario: str) -> None:
        with self.lock:
            self.weather = scenario
            self.weather_ticks_left = WEATHER_SCENARIOS[scenario][0]
            ticks, change, label = WEATHER_SCENARIOS[scenario]
            self.log("vejr", "handling",
                     f"Vejrscenariet {label} er startet for hele hotellet.",
                     aarsag=f"Udetemperaturen ændres {change:+.0f} °C i {ticks * TICK_MINUTES // 60} timer.",
                     resultat="Styringen og ML-modellerne ser det i udetemperaturen og vejrudsigten.",
                     kilde="tekniker")

    def set_decision_model(self, model: str) -> None:
        with self.lock:
            if model == self.decision_model:
                return
            before = self.model_source
            self.decision_model = model
            self.log("system", "handling",
                     f"Styringsmodellen er skiftet fra {before} til {self.model_source}.",
                     resultat=f"Handlingerne (heat/cool/maintain/off) vælges nu af {self.model_source}.",
                     kilde="tekniker")

    def set_running(self, running: bool, speed: Optional[float] = None) -> None:
        with self.lock:
            if speed is not None:
                self.speed = speed
            if running == self.running:
                return
            self.running = running
            self.log("system", "info",
                     f"Simuleringen er {'startet' if running else 'sat på pause'}.",
                     resultat=f"{self.speed:g} ticks pr. sekund (1 tick = {TICK_MINUTES} min)."
                     if running else "Tiden står stille, indtil simuleringen startes igen.",
                     kilde="tekniker")

    def set_occupied(self, number: str, occupied: bool) -> None:
        with self.lock:
            room = self.rooms[number]
            if room.occupied == occupied:
                return
            room.occupied = occupied
            self.log("indstillinger", "info",
                     f"Værelse {number} er nu markeret som {'optaget' if occupied else 'ledigt'}.",
                     room, resultat="Komfort-tilstand." if occupied or not room.settings.standby_enabled
                     else "Standby-tilstand (sparer energi).", kilde="tekniker")

    # --- Til dashboardet ---------------------------------------------------------

    def status_of(self, room: Room) -> str:
        if room.locked:
            return "critical"
        if room.anomaly_types:
            return "warning"
        if room.agent_state != "normal":
            return "paused"  # Vindue-pause eller R7-forløb (afhjælpning/genstart/verifikation)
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
                "open_cases": [e.as_dict() for e in self.events.open_for_room(r.number)],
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
                # Kun de nyeste hændelser og de åbne sager, ikke hele loggen (se /api/events)
                "events": {
                    "latest": self.events.latest(20),
                    "total": self.events.total_logged,
                    "in_memory": len(self.events),
                },
                "technician": {
                    "open_count": self.events.open_count,
                    "open": self.events.open_cases_list(limit=50),
                },
                "random_windows": self.random_windows,
            }


def _setting_change(key: str, before, after) -> str:
    """'Hysterese fra 1,0 °C til 1,5 °C' eller 'Køling slået fra'."""
    label = FIELD_LABELS.get(key, key)
    if isinstance(after, bool):
        return f"{label} slået {'til' if after else 'fra'}"
    return f"{label} fra {_setting_text(key, before)} til {_setting_text(key, after)}"


def _setting_text(key: str, value) -> str:
    """Formatér en indstilling til loggen: 21.5 → '21,5 °C', True → 'til'."""
    if isinstance(value, bool):
        return "til" if value else "fra"
    if isinstance(value, (int, float)):
        unit = "K" if key in K_FIELDS else "°C"
        return f"{value:.1f}".replace(".", ",") + f" {unit}"
    return {"auto": "auto", "on": "til", "off": "fra", "low": "lav", "medium": "medium",
            "high": "høj"}.get(value, str(value))


# Én delt simulering for hele API'et (med tilfældige vindueshændelser slået til)
hotel = Hotel(random_windows=True)
