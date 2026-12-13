"""Én fælles hændelseslog for hele prototypen.

Alt, hvad der sker i simuleringen, skrives hertil som en `Event`: styringens skift
mellem varme/køling/hold/sluk, agentens regler (R1-R7), alarmer og kvitteringer,
vinduer og sensorer, scenarier og vejr, ændringer i systemcenteret, mails og
systemhændelser (nulstilling, modelskift, agent startet/stoppet).

Hver hændelse har:
- kategori:    styring, agent, alarm, tekniker, vindue, sensor, scenarie, vejr,
               indstillinger, mail, system
- alvorlighed: info, handling, advarsel, kræver_tekniker
- kilde:       regelbaseret styring, beslutningstræ, agent (regel Rx), tekniker,
               simulering eller system
- en hændelse, en årsag og et resultat, skrevet i hele sætninger.

"Kræver tekniker" (alvorlighed kræver_tekniker) bruges, når systemet IKKE selv kan
løse problemet. Sådan en hændelse er en "sag" med status åben/løst, hvad systemet
allerede har forsøgt, og et konkret forslag til teknikeren. Sagen løses, når
teknikeren kvitterer for værelsets alarmer eller trykker "Markér som håndteret".

Python-loggeren skriver stadig, men nu ud fra den samme hændelse (én kilde til sandheden).
Loggen holder de nyeste MAX_EVENTS hændelser i hukommelsen. Åbne sager gemmes også
for sig, så de aldrig forsvinder, selv om loggen løber fuld.
"""

import csv
import io
import logging
import threading
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Deque, Dict, Iterable, List, Optional

from app.logging_config import get_logger

logger = get_logger()

MAX_EVENTS = 5000

CATEGORIES = (
    "styring", "agent", "alarm", "tekniker", "vindue", "sensor",
    "scenarie", "vejr", "indstillinger", "mail", "system",
)
SEVERITIES = ("info", "handling", "advarsel", "kræver_tekniker")
TECHNICIAN = "kræver_tekniker"
SOURCES = ("regelbaseret styring", "beslutningstræ", "agent", "tekniker", "simulering", "system")
WHOLE_HOTEL = "-"

# Alvorlighed → niveau i Python-loggeren
_LOG_LEVELS = {
    "info": logging.INFO,
    "handling": logging.INFO,
    "advarsel": logging.WARNING,
    TECHNICIAN: logging.ERROR,
}
# Accepterede stavemåder i filtre (fx fra en URL uden æ)
_SEVERITY_ALIASES = {"kraever_tekniker": TECHNICIAN, "kræver tekniker": TECHNICIAN}

CSV_COLUMNS = (
    "id", "tid", "vaerelse", "etage", "kategori", "alvorlighed", "haendelse", "aarsag",
    "resultat", "kilde", "regel", "status", "forsoegt", "forslag", "loest_tid", "loest_af",
)


def temp(value: float) -> str:
    """19.4 → '19,4 °C' (dansk decimalkomma i logbeskederne)."""
    return f"{value:.1f}".replace(".", ",") + " °C"


@dataclass
class Event:
    id: int
    tid: str                  # Simuleret tid, fx "08-12 06:10"
    vaerelse: str             # Værelsesnummer eller "-" for hele hotellet
    etage: Optional[int]
    kategori: str
    alvorlighed: str
    haendelse: str            # Hvad der skete (hel sætning)
    aarsag: str = ""          # Beslutning/årsag: hvorfor
    resultat: str = ""        # Hvad der kom ud af det
    kilde: str = "system"
    regel: str = ""           # Fx "R4" for agentens regler
    # Kun for kræver_tekniker-sager:
    status: Optional[str] = None      # "åben" eller "løst"
    forsoegt: str = ""                # Hvad systemet allerede har forsøgt
    forslag: str = ""                 # Konkret forslag til teknikeren
    loest_tid: Optional[str] = None
    loest_af: Optional[str] = None
    loest_note: Optional[str] = None
    noegle: Optional[str] = None      # Bruges til at undgå dobbelte åbne sager
    reel_tid: str = field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    sim_tid: Optional[datetime] = None  # Til fra/til-filtre (sendes som ISO-tekst)

    def as_dict(self) -> dict:
        data = asdict(self)
        data.pop("noegle", None)
        data["sim_tid"] = self.sim_tid.isoformat(timespec="minutes") if self.sim_tid else None
        return data

    def text(self) -> str:
        """Hele beskeden på én linje (til Python-loggeren og fritekstsøgning)."""
        parts = [self.haendelse]
        if self.aarsag:
            parts.append(f"Årsag: {self.aarsag}")
        if self.resultat:
            parts.append(f"Resultat: {self.resultat}")
        if self.forsoegt:
            parts.append(f"Forsøgt: {self.forsoegt}")
        if self.forslag:
            parts.append(f"Forslag: {self.forslag}")
        return " | ".join(parts)


class EventLog:
    """Trådsikker, begrænset hændelseslog med filtrering, sager og CSV-eksport."""

    def __init__(self, max_events: int = MAX_EVENTS):
        self.max_events = max_events
        self._lock = threading.RLock()
        self.reset()

    def reset(self) -> None:
        with self._lock:
            self.events: Deque[Event] = deque(maxlen=self.max_events)
            self.open_cases: Dict[int, Event] = {}
            self.next_id = 1
            self.total_logged = 0

    # --- Skriv ----------------------------------------------------------------------

    def add(self, kategori: str, alvorlighed: str, haendelse: str, aarsag: str = "",
            resultat: str = "", kilde: str = "system", vaerelse: str = WHOLE_HOTEL,
            etage: Optional[int] = None, regel: str = "", sim_time: Optional[datetime] = None,
            forsoegt: str = "", forslag: str = "", noegle: Optional[str] = None) -> Event:
        """Tilføj én hændelse og skriv den også til Python-loggeren.

        Er alvorligheden kræver_tekniker, oprettes en åben sag. Findes der allerede en
        åben sag med samme nøgle på værelset, genbruges den (ingen dobbelte sager).
        """
        if kategori not in CATEGORIES:
            raise ValueError(f"Ukendt kategori: {kategori}")
        if alvorlighed not in SEVERITIES:
            raise ValueError(f"Ukendt alvorlighed: {alvorlighed}")
        with self._lock:
            if alvorlighed == TECHNICIAN and noegle:
                existing = self.find_open(vaerelse, noegle)
                if existing:
                    return existing
            event = Event(
                id=self.next_id,
                tid=sim_time.strftime("%d-%m %H:%M") if sim_time else "",
                vaerelse=vaerelse,
                etage=etage,
                kategori=kategori,
                alvorlighed=alvorlighed,
                haendelse=haendelse,
                aarsag=aarsag,
                resultat=resultat,
                kilde=kilde,
                regel=regel,
                status="åben" if alvorlighed == TECHNICIAN else None,
                forsoegt=forsoegt,
                forslag=forslag,
                noegle=noegle,
                sim_tid=sim_time,
            )
            self.next_id += 1
            self.total_logged += 1
            self.events.append(event)
            if alvorlighed == TECHNICIAN:
                self.open_cases[event.id] = event
        logger.log(
            _LOG_LEVELS[alvorlighed], "%s/%s [%s] værelse %s: %s",
            kategori.upper(), alvorlighed, kilde, vaerelse, event.text(),
        )
        return event

    def find_open(self, vaerelse: str, noegle: str) -> Optional[Event]:
        with self._lock:
            return next(
                (e for e in self.open_cases.values() if e.vaerelse == vaerelse and e.noegle == noegle),
                None,
            )

    def resolve(self, event_id: int, af: str, sim_time: Optional[datetime] = None,
                note: str = "") -> Event:
        """Markér en åben sag som løst. Rejser KeyError, hvis sagen ikke findes/er åben."""
        with self._lock:
            event = self.open_cases.pop(event_id)
            event.status = "løst"
            event.loest_tid = sim_time.strftime("%d-%m %H:%M") if sim_time else ""
            event.loest_af = af
            event.loest_note = note or None
            return event

    def open_for_room(self, vaerelse: str) -> List[Event]:
        with self._lock:
            return [e for e in self.open_cases.values() if e.vaerelse == vaerelse]

    def get(self, event_id: int) -> Optional[Event]:
        with self._lock:
            if event_id in self.open_cases:
                return self.open_cases[event_id]
            return next((e for e in self.events if e.id == event_id), None)

    # --- Læs og filtrér --------------------------------------------------------------

    @staticmethod
    def _split(value: Optional[str]) -> Optional[set]:
        """'a,b' → {'a','b'}. Tom eller None → None (intet filter)."""
        if not value:
            return None
        items = {v.strip() for v in str(value).split(",") if v.strip()}
        return items or None

    def query(self, kategori: Optional[str] = None, alvorlighed: Optional[str] = None,
              vaerelse: Optional[str] = None, etage: Optional[int] = None,
              kun_aabne: bool = False, fra: Optional[datetime] = None,
              til: Optional[datetime] = None, soeg: Optional[str] = None) -> List[Event]:
        """Alle hændelser, der matcher filtrene, nyeste først.

        kategori og alvorlighed må være kommaseparerede lister ("advarsel,kræver_tekniker").
        kun_aabne giver kun åbne kræver_tekniker-sager.
        """
        kategorier = self._split(kategori)
        alvorligheder = self._split(alvorlighed)
        if alvorligheder:
            alvorligheder = {_SEVERITY_ALIASES.get(a, a) for a in alvorligheder}
        rooms = self._split(vaerelse)
        needle = (soeg or "").strip().lower()
        with self._lock:
            source: Iterable[Event] = (
                sorted(self.open_cases.values(), key=lambda e: e.id) if kun_aabne else list(self.events)
            )
        result = []
        for e in reversed(list(source)):
            if kategorier and e.kategori not in kategorier:
                continue
            if alvorligheder and e.alvorlighed not in alvorligheder:
                continue
            if rooms and e.vaerelse not in rooms:
                continue
            if etage is not None and e.etage != etage:
                continue
            if fra and (e.sim_tid is None or e.sim_tid < fra):
                continue
            if til and (e.sim_tid is None or e.sim_tid > til):
                continue
            if needle and needle not in f"{e.vaerelse} {e.kilde} {e.regel} {e.text()}".lower():
                continue
            result.append(e)
        return result

    @staticmethod
    def counts(events: Iterable[Event], attribute: str = "kategori") -> Dict[str, int]:
        keys = CATEGORIES if attribute == "kategori" else SEVERITIES
        counts = {k: 0 for k in keys}
        for e in events:
            counts[getattr(e, attribute)] = counts.get(getattr(e, attribute), 0) + 1
        return counts

    def latest(self, limit: int = 20) -> List[dict]:
        with self._lock:
            items = list(self.events)[-limit:]
        return [e.as_dict() for e in reversed(items)]

    def open_cases_list(self, limit: Optional[int] = None) -> List[dict]:
        with self._lock:
            items = sorted(self.open_cases.values(), key=lambda e: e.id, reverse=True)
        return [e.as_dict() for e in items[:limit]]

    @property
    def open_count(self) -> int:
        return len(self.open_cases)

    def __len__(self) -> int:
        return len(self.events)

    # --- Eksport ---------------------------------------------------------------------

    @staticmethod
    def to_csv(events: Iterable[Event]) -> str:
        """CSV med semikolon som skilletegn (åbner pænt i dansk Excel)."""
        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=";")
        writer.writerow(CSV_COLUMNS)
        for e in events:
            data = e.as_dict()
            writer.writerow(["" if data.get(c) is None else data.get(c) for c in CSV_COLUMNS])
        return buffer.getvalue()
