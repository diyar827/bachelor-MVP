"""Entiteten Room: et hotelværelse.

Værelset identificeres ved sit nummer. Det samler værelsets tilstand (måling, mål,
handling, belægning, vindue, agentens tilstand) og de regler, der kun handler om
værelset selv (fx occupancy_state og ac_status).

Bemærk (prototype): fordi værelserne er simulerede, bærer entiteten også simuleringens
"rigtige" temperatur (true_temp) og en fiktiv profil (from_number). I et rigtigt
system ville de komme fra sensorer og et PMS-system i infrastrukturlaget.
"""

import hashlib
import random
from dataclasses import dataclass, field
from typing import List, Optional

from app import config
from app.room_settings import RoomSettings

ORIENTATION_PEAK_HOUR = {"Øst": 9, "Syd": 13, "Vest": 17, "Nord": None}
# Agent-tilstande, hvor anlægget står stille (resten kører anlægget normalt)
AGENT_PAUSE_STATES = ("paused_window_open", "waiting_to_resume", "restarting")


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
        seed = int(hashlib.md5(number.encode(), usedforsecurity=False).hexdigest(), 16) % (2**32)
        rng = random.Random(seed)  # nosec B311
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
