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
- R7  Svingninger ("oscillation", se app/anomaly.py): afhjælp først, genstart derefter.
      a) Forudsætninger: gyldig vinduessensor, lukket vindue, ingen manuel kontrol og ingen
         andre åbne kritiske alarmer. Ellers gør agenten intet og logger hvorfor (som R6).
      b) Afhjælpning (restart_mitigating): hæv værelsets hysterese midlertidigt med
         RESTART_HYSTERESIS_STEP (inden for SETTINGS_LIMITS["hysteresis"]) og observér i
         RESTART_OBSERVE_MINUTES.
      c) Stoppet? Sæt hysteresen tilbage og log "løst uden genstart".
      d) Ellers genstart anlægget ÉN gang (restarting): pause_hvac(), vent
         RESTART_OFF_MINUTES, og resume_hvac() med en frisk anbefaling.
      e) Verificér i RESTART_OBSERVE_MINUTES (restart_verifying). Væk → "genstart virkede".
         Ellers manuel kontrol og en kritisk alarm, der også sendes som mail.
      f) Højst én genstart pr. værelse pr. RESTART_COOLDOWN_HOURS. Under cooldown går
         værelset direkte til manuel kontrol (trin e) uden ny genstart.
      Bliver en forudsætning brudt undervejs (fx et vindue åbnes), afbrydes R7, og
      hysteresen sættes tilbage. Alle grænser og tider står i app/config.py.
      Genstarten er den ENESTE indgribende handling, agenten selv må udføre; alt andet
      risikabelt overlades fortsat til personalet.
- R8  Kræver tekniker. Automatikken må kun sætte mål inden for 17–23 °C. Ligger værelset mere
      end TECH_MARGIN uden for grænsen i TECH_MINUTES, mens anlægget varmer (koldt) eller
      køler (varmt), og nærmer temperaturen sig grænsen langsommere end
      TECH_MIN_RECOVERY_PER_HOUR, stopper agenten: manuel kontrol, en kritisk alarm
      "Kræver tekniker", en hændelse i loggen og en mail. Det samme sker i alle andre
      situationer, der ender i manuel kontrol (sensorfejl, ingen reaktion, R4 og R7).
      Hver sag viser årsag, hvad automatikken har forsøgt, og et forslag til teknikeren.
      Kræver gyldig, lukket vinduessensor og normal agenttilstand (ellers gælder R1-R7).

ALT ER SIMULERET. Agenten er ikke forbundet til rigtige A/C-, HVAC- eller CTS-anlæg.
Også genstarten i R7 er kun en simuleret kommando til simuleringen i app/hotel.py.
"""

from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Deque, Dict, List, Optional, Set

from app import config
from app.anomaly import is_oscillating
from app.infrastructure.log import get_logger

if TYPE_CHECKING:  # Kun til typehints, undgår cirkulær import
    from app.hotel import Hotel, Room

logger = get_logger()

TICK_MINUTES = 10
VALID_WINDOW_VALUES = ("open", "closed")
R7_STATES = ("restart_mitigating", "restarting", "restart_verifying")
ESCALATION_MESSAGE = "Svingninger fortsætter efter genstart – kontakt tekniker"


@dataclass
class AgentEvent:
    id: int
    time: str
    room: str
    event: str      # Hvad der skete, fx "Vindue åbnet"
    decision: str   # Hvad agenten besluttede, og hvorfor
    result: str     # Hvad der kom ud af det (verificeret)
    rule: str       # Hvilken regel der blev brugt (R1-R8)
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
        # R7: forløb pr. værelse (ticks i nuværende trin, oprindelig hysterese)
        self._r7: Dict[str, dict] = {}
        self._last_restart: Dict[str, datetime] = {}
        self._r7_blocked: Set[str] = set()  # Værelser, hvor "ingen handling" allerede er logget

    def start(self) -> None:
        self.enabled = True
        logger.info("AGENT startet")

    def stop(self, hotel: "Hotel") -> None:
        """Stop overvågningen. Agentens egne pauser ophæves, så værelser ikke hænger fast."""
        self.enabled = False
        for room in hotel.rooms.values():
            if room.agent_state in R7_STATES:
                was_restarting = room.agent_state == "restarting"
                self._end_r7(hotel, room)
                if was_restarting:
                    hotel.resume_hvac(room.number)
                self._log(hotel, room, "Agent stoppet", "Afslut R7 og sæt hysteresen tilbage",
                          "Temperaturstyringen styrer værelset igen", "R7", "info")
            if room.agent_paused:
                hotel.resume_hvac(room.number)
                self._log(hotel, room, "Agent stoppet", "Ophæv agentens pause",
                          "Temperaturstyringen styrer værelset igen", "-", "info")
        logger.info("AGENT stoppet")

    @property
    def resume_delay_ticks(self) -> int:
        return max(1, round(self.resume_delay_minutes / TICK_MINUTES))

    @staticmethod
    def _ticks(minutes: float) -> int:
        return max(1, round(minutes / TICK_MINUTES))

    # --- Ét gennemløb ----------------------------------------------------------------

    def run_cycle(self, hotel: "Hotel") -> None:
        """Gennemløb alle værelser én gang (kaldes automatisk i hvert simuleringsskridt)."""
        self.cycles += 1
        for room in hotel.rooms.values():
            self._handle_room(hotel, room)

    def _handle_room(self, hotel: "Hotel", room: "Room") -> None:
        # R7 i gang? Fortsæt forløbet, medmindre en forudsætning er brudt undervejs.
        if room.agent_state in R7_STATES:
            blocker = self._r7_blocker(hotel, room)
            if blocker is None:
                self._continue_r7(hotel, room)
                return
            self._abort_r7(hotel, room, blocker)

        self._handle_window(hotel, room)
        if room.agent_state == "normal":
            self._maybe_start_r7(hotel, room)
        if room.agent_state == "normal":
            self._check_limits(hotel, room)

    def _handle_window(self, hotel: "Hotel", room: "Room") -> None:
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
                    notify=False,  # Mailen sendes med sagen "Kræver tekniker" (R8)
                )
                room.locked = True  # Manuel kontrol (eksisterende sikkerhedsmekanisme)
                self._log(hotel, room, "Vinduessensor ugyldig",
                          "Ingen automatisk handling på en ugyldig måling. Markér til manuel kontrol",
                          "Advarsel oprettet, værelset afventer manuel kontrol", "R4", "warning")
                hotel.require_technician(
                    room, "Vinduessensoren melder ingen gyldig værdi.",
                    "Agenten har ikke handlet på den ugyldige måling og har sat værelset i manuel "
                    "kontrol (R4).",
                    "Kontrollér vinduet og vinduessensoren (batteri, magnet og forbindelse).",
                )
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

    # --- R7: svingninger → afhjælp først, genstart derefter ------------------------------

    def _r7_blocker(self, hotel: "Hotel", room: "Room") -> Optional[str]:
        """Forudsætninger for R7 (trin a). Returnerer årsagen, hvis agenten ikke må handle."""
        sensor = room.window_sensor
        if sensor not in VALID_WINDOW_VALUES:
            return "vinduessensoren melder ingen gyldig værdi"
        if sensor == "open":
            return "vinduet er åbent"
        if room.locked:
            return "værelset er i manuel kontrol"
        if hotel.has_open_alert(room.number, critical_only=True):
            return "der er en anden åben kritisk alarm"
        return None

    def _maybe_start_r7(self, hotel: "Hotel", room: "Room") -> None:
        if not hotel.oscillation_detected(room.number):
            self._r7_blocked.discard(room.number)
            return

        # a) Forudsætninger
        blocker = self._r7_blocker(hotel, room)
        if blocker:
            if room.number not in self._r7_blocked:  # Log kun én gang pr. forløb
                self._r7_blocked.add(room.number)
                self._log(hotel, room, "Temperaturen svinger",
                          f"Ingen handling: {blocker}",
                          "Værelsets tilstand er uændret", "R7", "warning")
            return
        self._r7_blocked.discard(room.number)

        # f) Cooldown: højst én genstart pr. RESTART_COOLDOWN_HOURS → direkte til manuel kontrol
        last = self._last_restart.get(room.number)
        if last is not None and hotel.sim_time - last < timedelta(hours=config.RESTART_COOLDOWN_HOURS):
            self._escalate(
                hotel, room, "Temperaturen svinger igen",
                f"Anlægget blev genstartet kl. {last.strftime('%H:%M')}, og der må højst "
                f"genstartes én gang pr. {config.RESTART_COOLDOWN_HOURS} timer. Sæt værelset "
                "i manuel kontrol",
            )
            return

        # b) Almindelig afhjælpning først: midlertidig ekstra hysterese
        original = room.settings.hysteresis
        upper = config.SETTINGS_LIMITS["hysteresis"][1]
        wanted = round(min(upper, original + config.RESTART_HYSTERESIS_STEP), 1)
        try:
            applied = hotel.set_hysteresis(room.number, wanted)
        except ValueError:
            applied = original
        self._r7[room.number] = {"ticks": 0, "hysteresis": original}
        room.agent_state = "restart_mitigating"
        hotel.reset_oscillation_window(room.number)
        self.actions_taken += 1
        ok = applied == wanted
        self._log(
            hotel, room, "Temperaturen svinger",
            f"R7 afhjælpning: hysterese {original:.1f} → {wanted:.1f} °C midlertidigt. "
            f"Observér i {config.RESTART_OBSERVE_MINUTES} min",
            f"Hysterese sat til {applied:.1f} °C (verificeret)" if ok
            else f"Hysteresen kunne ikke hæves (er {applied:.1f} °C). Observerer alligevel",
            "R7", "action" if ok else "warning",
        )

    def _continue_r7(self, hotel: "Hotel", room: "Room") -> None:
        state = self._r7.setdefault(room.number, {"ticks": 0, "hysteresis": room.settings.hysteresis})
        state["ticks"] += 1
        observe = self._ticks(config.RESTART_OBSERVE_MINUTES)

        if room.agent_state == "restart_mitigating":
            if state["ticks"] < observe:
                return
            if not self._still_oscillating(room, observe):
                # c) Løst uden genstart
                restored = self._end_r7(hotel, room)
                self._log(hotel, room, "Observation efter afhjælpning",
                          "Svingningerne er stoppet. Sæt hysteresen tilbage",
                          f"Løst uden genstart. Hysterese {restored:.1f} °C (verificeret)",
                          "R7", "action")
                return
            # d) Genstart anlægget én gang
            self._end_r7(hotel, room, keep_state=True)
            hotel.pause_hvac(room.number, state="restarting")
            self._last_restart[room.number] = hotel.sim_time
            state["ticks"] = 0
            self.actions_taken += 1
            ok = room.ac_status == "paused"
            self._log(hotel, room, "Svingningerne fortsætter",
                      f"R7 genstart: hysteresen er sat tilbage, og anlægget slukkes i "
                      f"{config.RESTART_OFF_MINUTES} min (simuleret genstart)",
                      "Anlægget slukket (verificeret)" if ok else "FEJL: anlægget blev ikke slukket",
                      "R7", "action" if ok else "warning")
            return

        if room.agent_state == "restarting":
            if state["ticks"] < self._ticks(config.RESTART_OFF_MINUTES):
                return
            recommendation = hotel.recommend_for(room.number)
            hotel.resume_hvac(room.number)
            ok = room.ac_status == "on"
            room.agent_state = "restart_verifying"
            hotel.reset_oscillation_window(room.number)
            state["ticks"] = 0
            self.actions_taken += 1
            self._log(hotel, room, "Genstart: anlægget tændes igen",
                      f"Genoptag med ny anbefaling: {recommendation.recommended_temperature:.1f} °C "
                      f"({recommendation.action}). Verificér i {config.RESTART_OBSERVE_MINUTES} min",
                      "Anlægget tændt igen (verificeret)" if ok else "FEJL: anlægget blev ikke tændt",
                      "R7", "action" if ok else "warning")
            return

        if room.agent_state == "restart_verifying":
            if state["ticks"] < observe:
                return
            if self._still_oscillating(room, observe):
                # e) Genstarten hjalp ikke → manuel kontrol og kritisk alarm
                self._escalate(hotel, room, "Svingningerne fortsætter efter genstart",
                               "Genstarten hjalp ikke. Sæt værelset i manuel kontrol")
                return
            self._end_r7(hotel, room)
            self._log(hotel, room, "Observation efter genstart",
                      "Svingningerne er stoppet",
                      "Genstart virkede. Normal temperaturstyring", "R7", "action")

    @staticmethod
    def _still_oscillating(room: "Room", observe_ticks: int) -> bool:
        """Svinger temperaturen stadig i observationsperioden?

        Perioden er kort (fx 4 målinger på 30 min), så kravet er OSC_VERIFY_DIRECTION_CHANGES
        retningsskift i stedet for OSC_MIN_DIRECTION_CHANGES. Udsvinget skal stadig være
        mindst OSC_MIN_AMPLITUDE.
        """
        readings = room.history[-(observe_ticks + 1):]
        return is_oscillating(readings, min_changes=config.OSC_VERIFY_DIRECTION_CHANGES)

    def _end_r7(self, hotel: "Hotel", room: "Room", keep_state: bool = False) -> float:
        """Afslut R7-forløbet: sæt hysteresen tilbage og start svingningsdetektionen forfra."""
        state = self._r7.pop(room.number, None) if not keep_state else self._r7.get(room.number)
        if state and room.settings.hysteresis != state["hysteresis"]:
            try:
                hotel.set_hysteresis(room.number, state["hysteresis"])
            except ValueError:
                logger.warning("AGENT værelse %s: kunne ikke sætte hysteresen tilbage", room.number)
        hotel.reset_oscillation_window(room.number)
        if not keep_state:
            room.agent_state = "normal"
        return room.settings.hysteresis

    def _escalate(self, hotel: "Hotel", room: "Room", event: str, decision: str) -> None:
        """Trin e: manuel kontrol + kritisk alarm (sendes som mail via notifieren)."""
        self._end_r7(hotel, room)
        room.locked = True
        # Mailen sendes med sagen "Kræver tekniker" herunder (R8), så der kun kommer én
        hotel.raise_alert(room, "oscillation_persistent", ESCALATION_MESSAGE + ".", notify=False)
        ok = room.locked and hotel.has_open_alert(room.number, critical_only=True)
        self._log(hotel, room, event, decision,
                  "Manuel kontrol og kritisk alarm oprettet (verificeret). Mail sendes, hvis sat op"
                  if ok else "FEJL: værelset kunne ikke sættes i manuel kontrol",
                  "R7", "warning")
        restarted = self._last_restart.get(room.number)
        hotel.require_technician(
            room, ESCALATION_MESSAGE + ".",
            f"Hysteresen er hævet midlertidigt med {config.RESTART_HYSTERESIS_STEP:g} °C"
            + (f", og anlægget er genstartet (simuleret) kl. {restarted.strftime('%H:%M')}"
               if restarted else "")
            + ". Svingningerne fortsatte (R7).",
            "Kontrollér regulatorens indstillinger, ventilen og temperaturføleren.",
        )

    def _abort_r7(self, hotel: "Hotel", room: "Room", reason: str) -> None:
        """En forudsætning er brudt undervejs: stop R7 sikkert, og lad R1-R6 tage over."""
        was_restarting = room.agent_state == "restarting"
        self._end_r7(hotel, room)
        if was_restarting:
            if room.window_sensor == "open":
                # A/C er allerede slukket: lad vinduesreglerne (R1/R3) overtage pausen
                room.agent_state = "paused_window_open"
                self._last_window[room.number] = "open"
            else:
                hotel.resume_hvac(room.number)
        self._log(hotel, room, "R7 afbrudt",
                  f"Afhjælpningen stoppes, fordi {reason}. Hysteresen er sat tilbage",
                  "Ingen genstart. De øvrige regler (R1-R6) gælder", "R7", "warning")

    # --- R8: kan værelset ikke holdes inden for 17–23 °C? --------------------------------

    def _check_limits(self, hotel: "Hotel", room: "Room") -> None:
        """R8: værelset ligger uden for grænsen, selvom anlægget arbejder → kræver tekniker."""
        if room.locked or room.window_sensor != "closed":
            room.tech_ticks = 0
            return
        low, high = hotel.automation_limits(room)
        margin = config.TECH_MARGIN
        cold = room.reading < low - margin and room.action == "heat"
        hot = room.reading > high + margin and room.action == "cool"
        if not (cold or hot):
            room.tech_ticks = 0
            return
        room.tech_ticks += 1
        window = self._ticks(config.TECH_MINUTES)
        if room.tech_ticks < window:
            return
        readings = room.history[-(window + 1):]
        progress = (readings[-1] - readings[0]) * (1 if cold else -1)
        needed = config.TECH_MIN_RECOVERY_PER_HOUR * config.TECH_MINUTES / 60
        if progress >= needed:
            return  # Temperaturen er på vej tilbage, fx efter et åbent vindue
        limit = low if cold else high
        what = "varmet" if cold else "kølet"
        hotel.require_technician(
            room,
            f"Værelset kan ikke holdes inden for {low:.0f}–{high:.0f} °C: målt {room.reading:.1f} °C, "
            f"{'under' if cold else 'over'} grænsen på {limit:.0f} °C i {config.TECH_MINUTES} min.",
            f"Anlægget har {what} mod {room.recommended:.1f} °C (styringen står ved grænsen), "
            f"men temperaturen har kun flyttet sig {progress:+.1f} °C den seneste time.",
            "Kontrollér anlæggets kapacitet og ventil, og om vinduer, døre eller facade er utætte. "
            "Teknikeren kan om nødvendigt sætte et setpunkt uden for grænsen i systemcenteret.",
        )

    # --- Log -------------------------------------------------------------------------

    def log_event(self, hotel: "Hotel", room: "Room", event: str, decision: str, result: str,
                  rule: str, level: str = "info") -> None:
        """Skriv en hændelse i agentens log (bruges også af hotellet til sager, R8)."""
        self._log(hotel, room, event, decision, result, rule, level)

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
            "restart": {
                "observe_minutes": config.RESTART_OBSERVE_MINUTES,
                "off_minutes": config.RESTART_OFF_MINUTES,
                "cooldown_hours": config.RESTART_COOLDOWN_HOURS,
                "hysteresis_step": config.RESTART_HYSTERESIS_STEP,
                "in_progress": len(self._r7),
            },
            "technician": {
                "margin": config.TECH_MARGIN,
                "minutes": config.TECH_MINUTES,
                "limits": [config.AUTO_MIN_SETPOINT, config.AUTO_MAX_SETPOINT],
            },
            "actions_taken": self.actions_taken,
            "cycles": self.cycles,
            "events": self.events_for(limit=60),
        }
