"""REST API og web-dashboard (FastAPI).

Start:      python3 start.py      (eller: uvicorn app.main:app --reload)
Dashboard:  http://127.0.0.1:8000
Swagger:    http://127.0.0.1:8000/docs
"""

import asyncio
import subprocess
import sys
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import List, Literal, Optional

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import anomaly, service
from app.events import CATEGORIES, SEVERITIES, EventLog
from app.hotel import ROOM_SCENARIOS, SEASONS, WEATHER_SCENARIOS, hotel, load_room_numbers
from app.logging_config import get_logger
from app.notifier import notifier
from app.room_settings import FIELD_LABELS, K_FIELDS, RoomSettingsUpdate, limits as settings_limits
from pydantic import ValidationError
from app.ml_model import model as regression_model
from app.tree_model import tree_model
from app.schemas import AnomalyResult, RecommendationResponse, TemperatureInput

logger = get_logger()
ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"


async def simulation_loop() -> None:
    """Kører simuleringen i baggrunden, når den er startet fra dashboardet."""
    while True:
        if hotel.running:
            hotel.step()
            await asyncio.sleep(1 / hotel.speed)
        else:
            await asyncio.sleep(0.2)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(simulation_loop())
    yield
    task.cancel()


app = FastAPI(
    title="Hotel-temperaturstyring (prototype)",
    description="Prototype: regelbaseret styring, anomalidetektion og en simpel "
    "ML-model på fiktive data. Den fysiske styring er simuleret.",
    version="0.2.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def dashboard() -> FileResponse:
    # no-cache: browseren henter altid den nyeste side, og ?v= i script-links sørger for,
    # at den ikke blander ny HTML med en gammel app.js fra cachen.
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


# --- Oprindelige endpoints ------------------------------------------------------

@app.get("/health")
def health() -> dict:
    """Tjek at API'en kører."""
    return {"status": "ok"}


@app.post("/temperature/recommendation", response_model=RecommendationResponse)
def temperature_recommendation(data: TemperatureInput) -> RecommendationResponse:
    """Returnér anbefalet temperatur, handling, forklaring og simuleret regulering."""
    return service.recommend(data)


@app.post("/temperature/anomaly", response_model=AnomalyResult)
def temperature_anomaly(data: TemperatureInput) -> AnomalyResult:
    """Kontrollér om temperaturdata indeholder en anomali."""
    return anomaly.detect(
        data.room_temperature, data.recent_room_temperatures,
        data.hvac_active_minutes, data.hvac_mode,
        data.hvac_running, data.oscillation_window,
    )


# --- Simulering (bruges af dashboardet) -------------------------------------------

class SimulationSettings(BaseModel):
    speed: float = Field(2.0, ge=0.5, le=10, description="Ticks pr. sekund (1 tick = 10 min)")


class ResetRequest(BaseModel):
    season: Literal["vinter", "sommer"] = "vinter"


class ModelRequest(BaseModel):
    decision_model: Literal["rules", "decision_tree"]


class ScenarioRequest(BaseModel):
    scenario: str


class OccupancyRequest(BaseModel):
    occupied: bool


@app.get("/api/state")
def state() -> dict:
    """Hele hotellets tilstand: værelser, alarmer, vejr og mail-status."""
    snapshot = hotel.snapshot()
    snapshot["email"] = notifier.status()
    return snapshot


@app.get("/api/scenarios")
def scenarios() -> dict:
    return {
        "room": {k: v[1] for k, v in ROOM_SCENARIOS.items()},
        "weather": {k: v[2] for k, v in WEATHER_SCENARIOS.items()},
        "seasons": list(SEASONS),
    }


@app.post("/api/simulation/start")
def start(settings: SimulationSettings = SimulationSettings()) -> dict:
    hotel.set_running(True, settings.speed)
    return {"running": True}


@app.post("/api/simulation/stop")
def stop() -> dict:
    hotel.set_running(False)
    return {"running": False}


@app.post("/api/simulation/step")
def step() -> dict:
    """Kør ét tick (10 simulerede minutter)."""
    hotel.step()
    return {"sim_time": hotel.snapshot()["sim_time"]}


@app.post("/api/simulation/reset")
def reset(request: ResetRequest = ResetRequest()) -> dict:
    """Start forfra med nye fiktive data. Værelseslisten læses igen fra data/rooms.json."""
    with hotel.lock:
        hotel.reset(load_room_numbers(), request.season)
    return {"rooms": len(hotel.rooms), "season": hotel.season}


@app.get("/api/rooms/{number}")
def room_detail(number: str) -> dict:
    """Ét værelse med temperaturhistorik for de seneste 12 simulerede timer."""
    if number not in hotel.rooms:
        raise HTTPException(404, f"Værelse {number} findes ikke")
    return hotel.room_detail(number)


@app.post("/api/simulation/model")
def choose_model(request: ModelRequest) -> dict:
    """Vælg om regler eller beslutningstræ bestemmer handlingerne i simuleringen."""
    hotel.set_decision_model(request.decision_model)
    return {"decision_model": request.decision_model}


# --- Agent og vinduer ------------------------------------------------------------

class WindowRequest(BaseModel):
    open: bool


class SensorRequest(BaseModel):
    fault: bool


class AgentSettings(BaseModel):
    resume_delay_minutes: Optional[int] = Field(
        None, ge=10, le=240, description="Ventetid efter lukket vindue, før styringen genoptages"
    )
    random_windows: Optional[bool] = Field(None, description="Tilfældige vindueshændelser fra gæster")


def _room_or_404(number: str):
    if number not in hotel.rooms:
        raise HTTPException(404, f"Værelse {number} findes ikke")
    return hotel.rooms[number]


@app.post("/api/agent/start")
def agent_start() -> dict:
    """Start agentens automatiske overvågning."""
    with hotel.lock:
        hotel.agent.start(hotel)
        return hotel.agent.status()


@app.post("/api/agent/stop")
def agent_stop() -> dict:
    """Stop agentens overvågning (agentens egne pauser ophæves)."""
    with hotel.lock:
        hotel.agent.stop(hotel)
        return hotel.agent.status()


@app.post("/api/agent/settings")
def agent_settings(settings: AgentSettings) -> dict:
    with hotel.lock:
        if settings.resume_delay_minutes is not None:
            hotel.agent.resume_delay_minutes = settings.resume_delay_minutes
        if settings.random_windows is not None:
            hotel.random_windows = settings.random_windows
        return {**hotel.agent.status(), "random_windows": hotel.random_windows}


@app.get("/api/agent/events")
def agent_events(room: Optional[str] = None, limit: int = 200) -> list:
    """Agentens hændelseslog (nyeste først), evt. for ét værelse."""
    with hotel.lock:
        return hotel.agent.events_for(room, limit=min(limit, 1000))


# --- Fælles hændelseslog --------------------------------------------------------------

SEVERITY_ALIASES = {"kraever_tekniker": "kræver_tekniker"}


class ResolveRequest(BaseModel):
    af: str = Field("Tekniker", min_length=1, max_length=60, description="Hvem håndterede sagen")
    note: str = Field("", max_length=300, description="Evt. note fra teknikeren")


def _parse_sim_time(value: Optional[str], name: str) -> Optional[datetime]:
    """Simuleret tid som ISO ("2026-12-08T06:00") eller som i dashboardet ("08-12-2026 06:00")."""
    if not value:
        return None
    for parse in (datetime.fromisoformat, lambda v: datetime.strptime(v, "%d-%m-%Y %H:%M")):
        try:
            return parse(value.strip())
        except ValueError:
            continue
    raise HTTPException(422, f"Ugyldig tid i '{name}': {value}. Brug fx 2026-12-08T06:00.")


def _check_values(value: Optional[str], allowed, name: str) -> None:
    if not value:
        return
    for item in (v.strip() for v in value.split(",") if v.strip()):
        if SEVERITY_ALIASES.get(item, item) not in allowed:
            raise HTTPException(422, f"Ukendt {name}: {item}. Tilladt: {', '.join(allowed)}")


def _filtered_events(kategori, alvorlighed, vaerelse, etage, kun_aabne, fra, til, soeg) -> List:
    _check_values(kategori, CATEGORIES, "kategori")
    _check_values(alvorlighed, SEVERITIES, "alvorlighed")
    with hotel.lock:
        return hotel.events.query(
            kategori=kategori, alvorlighed=alvorlighed, vaerelse=vaerelse, etage=etage,
            kun_aabne=kun_aabne, fra=_parse_sim_time(fra, "fra"), til=_parse_sim_time(til, "til"),
            soeg=soeg,
        )


EVENT_FILTER_DOCS = {
    "kategori": "Én eller flere (kommasepareret): " + ", ".join(CATEGORIES),
    "alvorlighed": "Én eller flere (kommasepareret): " + ", ".join(SEVERITIES),
    "vaerelse": "Værelsesnummer (eller flere, kommasepareret). '-' = hele hotellet",
    "kun_aabne": "Kun åbne kræver_tekniker-sager",
    "fra": "Simuleret tid fra og med, fx 2026-12-08T06:00",
    "til": "Simuleret tid til og med, fx 2026-12-08T18:00",
    "soeg": "Fritekst (søger i besked, årsag, resultat, forslag, kilde og regel)",
}


@app.get("/api/events")
def events(
    kategori: Optional[str] = Query(None, description=EVENT_FILTER_DOCS["kategori"]),
    alvorlighed: Optional[str] = Query(None, description=EVENT_FILTER_DOCS["alvorlighed"]),
    vaerelse: Optional[str] = Query(None, description=EVENT_FILTER_DOCS["vaerelse"]),
    etage: Optional[int] = Query(None, ge=0, le=99),
    kun_aabne: bool = Query(False, description=EVENT_FILTER_DOCS["kun_aabne"]),
    fra: Optional[str] = Query(None, description=EVENT_FILTER_DOCS["fra"]),
    til: Optional[str] = Query(None, description=EVENT_FILTER_DOCS["til"]),
    soeg: Optional[str] = Query(None, max_length=100, description=EVENT_FILTER_DOCS["soeg"]),
    limit: int = Query(200, ge=1, le=5000),
) -> dict:
    """Den fælles hændelseslog, nyeste først, med filtre.

    `pr_kategori` tæller de hændelser, der matcher alle filtre UNDTAGEN kategori, så
    dashboardet kan vise, hvor mange der er i hver kategori.
    """
    matches = _filtered_events(kategori, alvorlighed, vaerelse, etage, kun_aabne, fra, til, soeg)
    without_category = _filtered_events(None, alvorlighed, vaerelse, etage, kun_aabne, fra, til, soeg) \
        if kategori else matches
    return {
        "antal": len(matches),
        "vist": min(limit, len(matches)),
        "pr_kategori": EventLog.counts(without_category, "kategori"),
        "pr_alvorlighed": EventLog.counts(matches, "alvorlighed"),
        "aabne_sager": hotel.events.open_count,
        "haendelser": [e.as_dict() for e in matches[:limit]],
    }


@app.get("/api/events.csv")
def events_csv(
    kategori: Optional[str] = Query(None, description=EVENT_FILTER_DOCS["kategori"]),
    alvorlighed: Optional[str] = Query(None, description=EVENT_FILTER_DOCS["alvorlighed"]),
    vaerelse: Optional[str] = Query(None, description=EVENT_FILTER_DOCS["vaerelse"]),
    etage: Optional[int] = Query(None, ge=0, le=99),
    kun_aabne: bool = Query(False, description=EVENT_FILTER_DOCS["kun_aabne"]),
    fra: Optional[str] = Query(None, description=EVENT_FILTER_DOCS["fra"]),
    til: Optional[str] = Query(None, description=EVENT_FILTER_DOCS["til"]),
    soeg: Optional[str] = Query(None, max_length=100, description=EVENT_FILTER_DOCS["soeg"]),
    limit: int = Query(5000, ge=1, le=5000),
) -> Response:
    """De filtrerede hændelser som CSV (semikolon-separeret, UTF-8 med BOM til Excel)."""
    matches = _filtered_events(kategori, alvorlighed, vaerelse, etage, kun_aabne, fra, til, soeg)
    body = "\ufeff" + EventLog.to_csv(matches[:limit])
    return Response(
        content=body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="haendelseslog.csv"'},
    )


@app.post("/api/events/{event_id}/resolve")
def resolve_event(event_id: int, request: ResolveRequest = ResolveRequest()) -> dict:
    """"Markér som håndteret": luk en åben kræver_tekniker-sag. Løsningen logges også."""
    try:
        case = hotel.resolve_case(event_id, request.af, request.note)
    except KeyError:
        existing = hotel.events.get(event_id)
        if existing is None:
            raise HTTPException(404, f"Hændelse {event_id} findes ikke")
        raise HTTPException(409, f"Hændelse {event_id} er ikke en åben kræver_tekniker-sag")
    return case.as_dict()


@app.post("/api/rooms/{number}/window")
def room_window(number: str, request: WindowRequest) -> dict:
    """Simulér at vinduet åbnes eller lukkes. Agenten reagerer selv i næste skridt."""
    _room_or_404(number)
    hotel.set_window(number, request.open)
    return {"room": number, "window": "open" if request.open else "closed"}


@app.post("/api/rooms/{number}/window-sensor")
def room_window_sensor(number: str, request: SensorRequest) -> dict:
    """Simulér fejl på vinduessensoren (eller at den repareres)."""
    _room_or_404(number)
    hotel.set_window_sensor_fault(number, request.fault)
    return {"room": number, "sensor_fault": request.fault}


# --- Systemcenter -----------------------------------------------------------------



def _danish_errors(exc: ValidationError) -> list:
    messages = []
    for err in exc.errors():
        field = FIELD_LABELS.get(str(err["loc"][0]), str(err["loc"][0])) if err["loc"] else ""
        msg = err["msg"].replace("Value error, ", "")
        unit = "K" if err["loc"] and str(err["loc"][0]) in K_FIELDS else "°C"
        if err["type"] == "greater_than_equal":
            msg = f"{field} skal være mindst {err['ctx']['ge']:g} {unit}."
        elif err["type"] == "less_than_equal":
            msg = f"{field} må højst være {err['ctx']['le']:g} {unit}."
        elif field and not msg.startswith(field):
            msg = f"{field}: {msg}"
        messages.append(msg)
    return messages


@app.get("/api/rooms/{number}/settings")
def room_settings(number: str) -> dict:
    """Systemcenterets indstillinger for et værelse plus tilladte grænser og trin."""
    room = _room_or_404(number)
    return {"room": number, "settings": room.settings.model_dump(), "limits": settings_limits()}


@app.post("/api/rooms/{number}/settings")
def update_room_settings(number: str, update: RoomSettingsUpdate) -> dict:
    """Ændr et eller flere felter. Hele kombinationen valideres, før noget gemmes.

    Ændringen påvirker KUN simuleringen – der sendes intet til et rigtigt anlæg.
    """
    _room_or_404(number)
    try:
        saved = hotel.update_settings(number, update)
    except ValidationError as exc:
        raise HTTPException(422, {"message": "Indstillingerne blev ikke gemt.", "errors": _danish_errors(exc)})
    return {"room": number, "settings": saved.model_dump(), "message": "Indstillinger gemt (simuleret)."}


@app.get("/api/models")
def models_info() -> dict:
    """Information om de to ML-modeller, til forklaring i dashboardet."""
    return {
        "linear_regression": {
            "purpose": "Forudsiger den anbefalede temperatur (et tal).",
            "r2_on_training_data": round(regression_model.r2, 3),
            "features": ["Rumtemperatur", "Udetemperatur", "Gns. vejrudsigt", "Klokken (sin)", "Klokken (cos)"],
            "coefficients": [round(float(c), 3) for c in regression_model.model.coef_],
        },
        "decision_tree": {
            "purpose": "Vælger handlingen: heat, cool, maintain eller off (en kategori).",
            "accuracy_on_training_data": round(tree_model.accuracy, 3),
            "depth": int(tree_model.model.get_depth()),
            "leaves": int(tree_model.model.get_n_leaves()),
            "feature_importances": tree_model.importances(),
            "tree_text": tree_model.as_text(),
        },
    }


@app.post("/api/rooms/{number}/scenario")
def room_scenario(number: str, request: ScenarioRequest) -> dict:
    if number not in hotel.rooms:
        raise HTTPException(404, f"Værelse {number} findes ikke")
    if request.scenario not in ROOM_SCENARIOS:
        raise HTTPException(422, f"Ukendt scenarie: {request.scenario}")
    hotel.start_room_scenario(number, request.scenario)
    return {"room": number, "scenario": request.scenario}


@app.post("/api/rooms/{number}/scenario/stop")
def stop_room_scenario(number: str) -> dict:
    """Stop et scenarie før tid, fx luk vinduet igen."""
    if number not in hotel.rooms:
        raise HTTPException(404, f"Værelse {number} findes ikke")
    hotel.stop_room_scenario(number)
    return {"room": number, "scenario": None}


@app.post("/api/rooms/{number}/occupancy")
def room_occupancy(number: str, request: OccupancyRequest) -> dict:
    if number not in hotel.rooms:
        raise HTTPException(404, f"Værelse {number} findes ikke")
    hotel.set_occupied(number, request.occupied)
    return {"room": number, "occupied": request.occupied}


@app.post("/api/weather")
def weather(request: ScenarioRequest) -> dict:
    if request.scenario not in WEATHER_SCENARIOS:
        raise HTTPException(422, f"Ukendt vejr-scenarie: {request.scenario}")
    hotel.start_weather(request.scenario)
    return {"weather": request.scenario}


@app.post("/api/alerts/{alert_id}/acknowledge")
def acknowledge(alert_id: int, af: str = Query("Tekniker", min_length=1, max_length=60)) -> dict:
    """Kvittér for en alarm. Når alle et værelses alarmer er kvitteret, genoptages styringen,
    og værelsets åbne kræver_tekniker-sager markeres som løst."""
    try:
        alert = hotel.acknowledge(alert_id, af)
    except StopIteration:
        raise HTTPException(404, f"Alarm {alert_id} findes ikke")
    return alert.__dict__


@app.get("/api/email/status")
def email_status() -> dict:
    """Er mail sat op, hvem modtager alarmer, og hvor mange er sendt?"""
    return notifier.status()


@app.post("/api/email/test")
def email_test() -> dict:
    """Send en testmail for at tjekke opsætningen i .env."""
    try:
        notifier.send_test()
    except Exception as exc:  # noqa: BLE001 - vis fejlen i dashboardet
        raise HTTPException(400, f"Testmail kunne ikke sendes: {exc}")
    return {"sent": True, "recipients": notifier.settings.recipients}


@app.post("/api/tests/run")
def run_tests() -> dict:
    """Kør projektets automatiske tests (pytest) og returnér resultatet."""
    logger.info("TESTS startet fra dashboardet")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-v", "-p", "no:cacheprovider", "tests"],
        cwd=ROOT, capture_output=True, text=True, timeout=300,
    )
    output = proc.stdout + proc.stderr
    summary = output.strip().splitlines()[-1] if output.strip() else ""
    return {"passed": proc.returncode == 0, "summary": summary, "output": output[-6000:]}
