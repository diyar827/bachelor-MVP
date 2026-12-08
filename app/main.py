"""REST API (FastAPI). Start med: uvicorn app.main:app --reload

Swagger-dokumentation: http://127.0.0.1:8000/docs
"""

from fastapi import FastAPI

from app import anomaly, service
from app.logging_config import get_logger
from app.schemas import AnomalyResult, RecommendationResponse, TemperatureInput

logger = get_logger()

app = FastAPI(
    title="Hotel-temperaturstyring (MVP)",
    description="Proof of concept: regelbaseret styring, anomalidetektion og en "
    "simpel ML-prototype. Den fysiske styring er simuleret.",
    version="0.1.0",
)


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
        data.room_temperature, data.recent_room_temperatures, data.hvac_active_minutes
    )
