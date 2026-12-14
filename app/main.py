"""REST API og web-dashboard (FastAPI).

Start:      python3 start.py      (eller: uvicorn app.main:app --reload)
Dashboard:  http://127.0.0.1:8000
Swagger:    http://127.0.0.1:8000/docs
"""

import asyncio
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import anomaly, service
from app.hotel import ROOM_SCENARIOS, SEASONS, WEATHER_SCENARIOS, hotel, load_room_numbers
from app.logging_config import get_logger
from app.notifier import notifier
from app.room_settings import RoomSettingsUpdate, limits as settings_limits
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
    return FileResponse(STATIC / "index.html")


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
    hotel.speed = settings.speed
    hotel.running = True
    logger.info("SIMULERING startet (%.1f ticks/s)", hotel.speed)
    return {"running": True}


@app.post("/api/simulation/stop")
def stop() -> dict:
    hotel.running = False
    logger.info("SIMULERING sat på pause")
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
    random_guests: Optional[bool] = Field(
        None, description="Tilfældige check-ins, check-outs og justeringer af termostaten"
    )


class ThermostatRequest(BaseModel):
    setpoint: float = Field(
        ..., ge=10, le=30,
        description="Gæstens ønskede temperatur (°C). Standard 20 °C ±3 °C, i trin på 0,5 °C.",
        examples=[22.5],
    )


def _room_or_404(number: str):
    if number not in hotel.rooms:
        raise HTTPException(404, f"Værelse {number} findes ikke")
    return hotel.rooms[number]


@app.post("/api/agent/start")
def agent_start() -> dict:
    """Start agentens automatiske overvågning."""
    with hotel.lock:
        hotel.agent.start()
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
        if settings.random_guests is not None:
            hotel.random_guests = settings.random_guests
        return {**hotel.agent.status(), "random_windows": hotel.random_windows,
                "random_guests": hotel.random_guests}


@app.get("/api/agent/events")
def agent_events(room: Optional[str] = None, limit: int = 200) -> list:
    """Agentens hændelseslog (nyeste først), evt. for ét værelse."""
    with hotel.lock:
        return hotel.agent.events_for(room, limit=min(limit, 1000))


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

FIELD_LABELS = {
    "desired_setpoint": "Ønsket setpunkt", "heating_setpoint": "Varmesetpunkt",
    "cooling_setpoint": "Kølesetpunkt", "comfort_min": "Komfort min", "comfort_max": "Komfort max",
    "standby_heating_setpoint": "Standby varme", "standby_cooling_setpoint": "Standby køl",
    "hysteresis": "Hysterese", "fan_speed": "Fan speed", "ventilation": "Ventilation",
    "setpoint_offset": "Setpunktsstiller", "setpoint_offset_range": "Setpunktsstillerens område",
    "bathroom_setpoint": "Badeværelse setpunkt", "bathroom_standby_setpoint": "Badeværelse standby",
    "bathroom_hysteresis": "Badeværelse hysterese",
}
K_FIELDS = {"setpoint_offset", "setpoint_offset_range"}  # Angives i K (kelvin), ikke °C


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


# --- Gæster: check-in, check-out og termostat ----------------------------------------

@app.post("/api/rooms/{number}/check-in")
def room_check_in(number: str) -> dict:
    """Ny gæst: værelset bliver Optaget med standardtemperaturen (20 °C)."""
    _room_or_404(number)
    hotel.check_in(number)
    return hotel.guest_info(hotel.rooms[number]) | {"room": number}


@app.post("/api/rooms/{number}/check-out")
def room_check_out(number: str) -> dict:
    """Check-out: gæstens valg nulstilles, og værelset går i Klargøring mod 20 °C."""
    _room_or_404(number)
    hotel.check_out(number)
    return hotel.guest_info(hotel.rooms[number]) | {"room": number}


@app.post("/api/rooms/{number}/thermostat")
def room_thermostat(number: str, request: ThermostatRequest) -> dict:
    """Gæstens termostat i værelsespanelet: 17–23 °C (20 °C ±3 °C). Kun når værelset er optaget."""
    _room_or_404(number)
    try:
        hotel.set_guest_setpoint(number, request.setpoint)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return hotel.guest_info(hotel.rooms[number]) | {"room": number}


@app.get("/api/technician/cases")
def technician_cases() -> list:
    """Åbne sager "Kræver tekniker" (nyeste først)."""
    with hotel.lock:
        return [a.__dict__ for a in reversed(hotel.alerts)
                if a.type == "technician_required" and not a.acknowledged]


@app.post("/api/rooms/{number}/technician/resolve")
def resolve_technician(number: str) -> dict:
    """Teknikeren afslutter sagen: værelsets åbne alarmer kvitteres, og styringen genoptages."""
    _room_or_404(number)
    count = hotel.resolve_technician(number)
    return {"room": number, "acknowledged": count, "locked": hotel.rooms[number].locked}


@app.post("/api/weather")
def weather(request: ScenarioRequest) -> dict:
    if request.scenario not in WEATHER_SCENARIOS:
        raise HTTPException(422, f"Ukendt vejr-scenarie: {request.scenario}")
    hotel.start_weather(request.scenario)
    return {"weather": request.scenario}


@app.post("/api/alerts/{alert_id}/acknowledge")
def acknowledge(alert_id: int) -> dict:
    """Kvittér for en alarm. Når alle et værelses alarmer er kvitteret, genoptages styringen."""
    try:
        alert = hotel.acknowledge(alert_id)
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
