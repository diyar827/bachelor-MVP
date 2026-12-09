"""Agentisk, regelbaseret automatisering af vinduer og A/C (simuleret).

Agenten kører automatisk i hvert simuleringsskridt, når den er slået til. For hvert
værelse gennemløber den de samme trin:

1. Observér:     læs vinduessensoren og værelsets A/C-status.
2. Opdag:        er der sket en ændring (vindue åbnet/lukket, sensorfejl)?
3. Validér:      er sensorværdien gyldig? Er der en aktiv alarm eller manuel kontrol?
4. Regler:       anvend faste, forudsigelige drifts- og sikkerhedsregler (ingen ML/LLM).
5. Handl:        send en simuleret kommando (sæt A/C på pause / genoptag).
6. Verificér:    læs tilstanden igen og tjek, at kommandoen virkede.
7. Log:          gem hændelse, beslutning, årsag og resultat i hændelsesloggen.
8. Vis:          dashboardet viser status, seneste handling og alarmer.

Regler:
- R1  Vindue åbent + A/C tændt + gyldig sensor  → sluk A/C (status paused_window_open).
- R2  Vindue åbent + A/C allerede slukket        → ingen handling (undgå unødige kommandoer).
- R3  Vindue lukket                              → vent `resume_delay_minutes`, hent en ny
                                                   temperaturanbefaling, og genoptag styringen.
- R4  Ugyldig/manglende vinduessensor            → ingen automatisk handling; opret advarsel
                                                   og markér værelset til manuel kontrol.
- R5  Hysterese: åbnes vinduet igen, mens agenten venter, forbliver A/C slukket, og
      ventetiden starter forfra. A/C tænder og slukker derfor ikke ved hver lille hændelse.
- R6  Aktiv alarm eller manuel kontrol går forud: agenten sætter ikke en ny pause i gang.
      (Den må godt ophæve sin egen pause, når vinduet lukkes; alarmen bliver liggende.)

ALT ER SIMULERET. Agenten er ikke forbundet til rigtige A/C-, HVAC- eller CTS-anlæg.
"""

from collections import deque
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Deque, Dict, List, Optional

from app.logging_config import get_logger

if TYPE_CHECKING:  # Kun til typehints, undgår cirkulær import
    from app.hotel import Hotel, Room

logger = get_logger()

TICK_MINUTES = 10
VALID_WINDOW_VALUES = ("open", "closed")


@dataclass
class AgentEvent:
    id: int
    time: str
    room: str
    event: str      # Hvad der skete, fx "Vindue åbnet"
    decision: str   # Hvad agenten besluttede, og hvorfor
    result: str     # Hvad der kom ud af det (verificeret)
    rule: str       # Hvilken regel der blev brugt (R1-R6)
    level: str = "info"  # info, action, warning


class WindowAgent:
    def __init__(self, resume_delay_minutes: int = 30, enabled: bool = True, max_events: int = 1000):
        self.enabled = enabled
        self.resume_delay_minutes = resume_delay_minutes
        self.max_events = max_events
        self.reset()

    # --- Styring ---------------------------------------------------------------------

    def reset(self) -> None:
        self.events: Deque[AgentEvent] = deque(maxlen=self.max_events)
        self.next_id = 1
        self._last_window: Dict[str, Optional[str]] = {}
        self._closed_ticks: Dict[str, int] = {}
        self.actions_taken = 0
        self.cycles = 0

    def start(self) -> None:
        self.enabled = True
        logger.info("AGENT startet")

    def stop(self, hotel: "Hotel") -> None:
        """Stop overvågningen. Agentens egne pauser ophæves, så værelser ikke hænger fast."""
        self.enabled = False
        for room in hotel.rooms.values():
            if room.agent_paused:
                hotel.resume_hvac(room.number)
                self._log(hotel, room, "Agent stoppet", "Ophæv agentens pause",
                          "Temperaturstyringen styrer værelset igen", "-", "info")
        logger.info("AGENT stoppet")

    @property
    def resume_delay_ticks(self) -> int:
        return max(1, round(self.resume_delay_minutes / TICK_MINUTES))

    # --- Ét gennemløb ----------------------------------------------------------------

    def run_cycle(self, hotel: "Hotel") -> None:
        """Gennemløb alle værelser én gang (kaldes automatisk i hvert simuleringsskridt)."""
        self.cycles += 1
        for room in hotel.rooms.values():
            self._handle_room(hotel, room)

    def _handle_room(self, hotel: "Hotel", room: "Room") -> None:
        # 1) Observér
        sensor = room.window_sensor
        previous = self._last_window.get(room.number, "closed")
        # 2) Opdag ændring
        changed = sensor != previous
        self._last_window[room.number] = sensor

        # 3) Validér sensoren  → R4
        if sensor not in VALID_WINDOW_VALUES:
            if changed:
                hotel.raise_alert(
                    room, "window_sensor_fault",
                    "Vinduessensoren melder ingen gyldig værdi. Agenten handler ikke automatisk; "
                    "kontrollér vinduet og sensoren.",
                )
                room.locked = True  # Manuel kontrol (eksisterende sikkerhedsmekanisme)
                self._log(hotel, room, "Vinduessensor ugyldig",
                          "Ingen automatisk handling på en ugyldig måling. Markér til manuel kontrol",
                          "Advarsel oprettet, værelset afventer manuel kontrol", "R4", "warning")
            return

        if sensor == "open":
            self._closed_ticks[room.number] = 0
            self._on_window_open(hotel, room, changed)
        else:
            self._on_window_closed(hotel, room, changed)

    def _on_window_open(self, hotel: "Hotel", room: "Room", changed: bool) -> None:
        if room.agent_state == "paused_window_open":
            return  # Allerede håndteret
        if room.agent_state == "waiting_to_resume":
            # R5: Hysterese – vinduet blev åbnet igen, mens vi ventede
            room.agent_state = "paused_window_open"
            self._log(hotel, room, "Vindue åbnet igen",
                      "A/C forbliver slukket (hysterese), ventetiden starter forfra",
                      "Ingen ny kommando sendt", "R5", "info")
            return

        # 3) Validér driftstilstand → R6
        if room.locked or hotel.has_open_alert(room.number):
            if changed:
                self._log(hotel, room, "Vindue åbnet",
                          "Ingen handling: en aktiv alarm eller manuel kontrol har forrang",
                          "Værelsets tilstand er uændret", "R6", "warning")
            return

        # 4) Regler → R2 / R1
        if room.ac_status != "on":
            if changed:
                self._log(hotel, room, "Vindue åbnet",
                          "Ingen handling: A/C er allerede slukket",
                          "Ingen kommando sendt", "R2", "info")
            return

        # 5) Handl
        was = {"cool": "A/C'en kølede", "heat": "varmen var tændt"}.get(room.action, "anlægget kørte")
        hotel.pause_hvac(room.number)
        self.actions_taken += 1
        # 6) Verificér
        ok = room.ac_status == "paused"
        # 7) Log
        self._log(hotel, room, "Vindue åbnet",
                  f"A/C sat på pause, fordi vinduet er åbent ({was}, og sensoren er gyldig)",
                  "A/C slukket (verificeret)" if ok else "FEJL: A/C blev ikke slukket",
                  "R1", "action" if ok else "warning")

    def _on_window_closed(self, hotel: "Hotel", room: "Room", changed: bool) -> None:
        if not room.agent_paused:
            return  # Agenten har ikke sat noget på pause her

        if room.agent_state == "paused_window_open":
            room.agent_state = "waiting_to_resume"
            self._closed_ticks[room.number] = 0
            self._log(hotel, room, "Vindue lukket",
                      f"Vent {self.resume_delay_minutes} min, før temperaturstyringen genoptages",
                      "Venter", "R3", "info")

        self._closed_ticks[room.number] = self._closed_ticks.get(room.number, 0) + 1
        if self._closed_ticks[room.number] < self.resume_delay_ticks:
            return

        # R3: Hent ny anbefaling og genoptag
        recommendation = hotel.recommend_for(room.number)
        hotel.resume_hvac(room.number)
        self.actions_taken += 1
        ok = room.agent_state == "normal"
        note = " Manuel kontrol er stadig aktiv." if room.locked else ""
        self._log(
            hotel, room, "Ventetid udløbet",
            f"Genoptag styring. Ny anbefaling: {recommendation.recommended_temperature:.1f} °C "
            f"({recommendation.action})",
            ("Temperaturstyring genoptaget (verificeret)" if ok else "FEJL: kunne ikke genoptage") + note,
            "R3", "action" if ok else "warning",
        )

    # --- Log -------------------------------------------------------------------------

    def _log(self, hotel: "Hotel", room: "Room", event: str, decision: str, result: str,
             rule: str, level: str) -> None:
        entry = AgentEvent(
            id=self.next_id,
            time=hotel.sim_time.strftime("%d-%m %H:%M"),
            room=room.number,
            event=event,
            decision=decision,
            result=result,
            rule=rule,
            level=level,
        )
        self.next_id += 1
        self.events.append(entry)
        room.agent_last = asdict(entry)
        logger.info("AGENT værelse %s: %s → %s → %s", room.number, event, decision, result)

    def events_for(self, number: Optional[str] = None, limit: int = 100) -> List[dict]:
        items = [e for e in reversed(self.events) if number is None or e.room == number]
        return [asdict(e) for e in items[:limit]]

    def status(self) -> dict:
        return {
            "enabled": self.enabled,
            "resume_delay_minutes": self.resume_delay_minutes,
            "actions_taken": self.actions_taken,
            "cycles": self.cycles,
            "events": self.events_for(limit=60),
        }
