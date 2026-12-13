"""Agentisk, regelbaseret automatisering af vinduer og A/C (simuleret).

Agenten kører automatisk i hvert simuleringsskridt, når den er slået til. For hvert
værelse gennemløber den de samme trin:

1. Observér:     læs vinduessensoren og værelsets A/C-status.
2. Opdag:        er der sket en ændring (vindue åbnet/lukket, sensorfejl)?
3. Validér:      er sensorværdien gyldig? Er der en aktiv alarm eller manuel kontrol?
4. Regler:       anvend faste, forudsigelige drifts- og sikkerhedsregler (ingen ML/LLM).
5. Handl:        send en simuleret kommando (sæt A/C på pause / genoptag).
6. Verificér:    læs tilstanden igen og tjek, at kommandoen virkede.
7. Log:          gem hændelse, beslutning, årsag og resultat i den fælles hændelseslog
                 (app/events.py, kategori "agent"). Kan agenten ikke selv løse problemet
                 (R4, en handling der ikke kunne verificeres "FEJL: ...", eller R7 giver op),
                 får hændelsen alvorligheden "kræver_tekniker" og bliver en åben sag.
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

ALT ER SIMULERET. Agenten er ikke forbundet til rigtige A/C-, HVAC- eller CTS-anlæg.
Også genstarten i R7 er kun en simuleret kommando til simuleringen i app/hotel.py.
"""

from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Deque, Dict, List, Optional, Set

from app import config
from app.anomaly import is_oscillating
from app.events import TECHNICIAN
from app.logging_config import get_logger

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
    rule: str       # Hvilken regel der blev brugt (R1-R7)
    level: str = "info"  # info, action, warning


# Agentens niveau → alvorlighed i den fælles hændelseslog
SEVERITY_FOR_LEVEL = {"info": "info", "action": "handling", "warning": "advarsel"}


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

    def start(self, hotel: Optional["Hotel"] = None) -> None:
        was_enabled = self.enabled
        self.enabled = True
        if hotel is not None and not was_enabled:
            hotel.log("system", "handling", "Agenten er startet.",
                      resultat="Vinduessensorer og svingninger overvåges igen automatisk (R1-R7).",
                      kilde="tekniker")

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
        hotel.log("system", "handling", "Agenten er stoppet.",
                  aarsag="Stoppet fra dashboardet.",
                  resultat="Vinduer overvåges ikke, og A/C bliver ikke slukket automatisk. "
                           "Agentens egne pauser er ophævet.",
                  kilde="tekniker")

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
                    kilde="agent (regel R4)",
                )
                room.locked = True  # Manuel kontrol (eksisterende sikkerhedsmekanisme)
                self._log(hotel, room, "Vinduessensor ugyldig",
                          "Ingen automatisk handling på en ugyldig måling. Markér til manuel kontrol",
                          "Advarsel oprettet, værelset afventer manuel kontrol", "R4", "warning",
                          forsoegt="Agenten har ikke handlet på den ugyldige måling. Værelset er sat i "
                                   "manuel kontrol (anlægget slukket), og der er oprettet en alarm.",
                          forslag=f"Kontrollér vinduessensoren i værelse {room.number} (og om vinduet "
                                  "er lukket). Reparér sensoren, og kvittér derefter for alarmen.")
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
        """Trin e: manuel kontrol + kritisk alarm (sendes som mail via notifieren).

        Agenten giver op her, så hændelsen bliver en åben "kræver tekniker"-sag.
        """
        restarted = self._last_restart.get(room.number)
        self._end_r7(hotel, room)
        room.locked = True
        hotel.raise_alert(room, "oscillation_persistent", ESCALATION_MESSAGE + ".",
                          kilde="agent (regel R7)")
        ok = room.locked and hotel.has_open_alert(room.number, critical_only=True)
        tried = (f"Agenten har hævet hysteresen midlertidigt og genstartet anlægget (simuleret) "
                 f"kl. {restarted.strftime('%H:%M')}, men temperaturen svinger stadig."
                 if restarted else "Agenten har hævet hysteresen midlertidigt, men temperaturen svinger stadig.")
        self._log(hotel, room, event, decision,
                  "Manuel kontrol og kritisk alarm oprettet (verificeret). Mail sendes, hvis sat op"
                  if ok else "FEJL: værelset kunne ikke sættes i manuel kontrol",
                  "R7", "warning",
                  forsoegt=tried + " Anlægget er nu slukket (manuel kontrol).",
                  forslag=f"Kontrollér reguleringen i værelse {room.number} (ventil, termostat og "
                          "temperaturføler), og kvittér derefter for alarmen.")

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

    # --- Log -------------------------------------------------------------------------

    def _log(self, hotel: "Hotel", room: "Room", event: str, decision: str, result: str,
             rule: str, level: str, forsoegt: str = "", forslag: str = "") -> None:
        """Log til agentens egen liste (bagudkompatibel: /api/agent/events og agent_last)
        og til den fælles hændelseslog, som også skriver til Python-loggeren.

        forslag eller et resultat, der starter med "FEJL", betyder, at agenten ikke selv kan
        løse problemet: hændelsen får alvorligheden kræver_tekniker og bliver en åben sag.
        """
        failed = result.startswith("FEJL")
        needs_technician = bool(forslag) or failed
        if failed and not forslag:
            forsoegt = forsoegt or f"Agenten forsøgte: {decision}."
            forslag = (f"Kontrollér anlægget i værelse {room.number}: agentens kommando kunne ikke "
                       "verificeres. Tjek A/C-status, og markér sagen som håndteret bagefter.")
        hotel.log(
            "agent", TECHNICIAN if needs_technician else SEVERITY_FOR_LEVEL.get(level, "info"),
            f"{event} i værelse {room.number}." + (f" Agenten anvender regel {rule}." if rule != "-" else ""),
            room,
            aarsag=decision.rstrip(".") + ".",
            resultat=result.rstrip(".") + ".",
            kilde=f"agent (regel {rule})" if rule != "-" else "agent",
            regel="" if rule == "-" else rule,
            forsoegt=forsoegt,
            forslag=forslag,
            noegle=f"agent-{rule}" if needs_technician else None,
        )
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
            "actions_taken": self.actions_taken,
            "cycles": self.cycles,
            "events": self.events_for(limit=60),
        }
