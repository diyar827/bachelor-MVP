"""Input- og outputmodeller for API'en (valideres automatisk af Pydantic)."""

from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app import config

Action = Literal["heat", "cool", "maintain", "off", "manual_review"]
DecisionModel = Literal["rules", "decision_tree"]


class TemperatureInput(BaseModel):
    """Data for ét hotelværelse på et givent tidspunkt."""

    # allow_inf_nan=False afviser NaN/uendelig som ugyldige målinger
    model_config = ConfigDict(allow_inf_nan=False)

    room_temperature: float = Field(
        ..., ge=-50, le=100, description="Aktuel rumtemperatur (°C)", examples=[26.5]
    )
    outdoor_temperature: float = Field(
        ..., ge=-60, le=60, description="Aktuel udetemperatur (°C)", examples=[24.0]
    )
    forecast_temperatures: Optional[List[float]] = Field(
        None,
        max_length=48,
        description="Forventet udetemperatur for de kommende timer (°C). Valgfri.",
        examples=[[25.0, 27.0, 28.0]],
    )
    hour: int = Field(..., ge=0, le=23, description="Tidspunkt på dagen (time 0-23)", examples=[14])
    occupied: bool = Field(True, description="Er værelset optaget?")
    target_temperature: float = Field(
        config.DEFAULT_TARGET_TEMPERATURE,
        ge=config.MIN_SETPOINT,
        le=config.MAX_SETPOINT,
        description="Ønsket komforttemperatur (°C)",
    )
    recent_room_temperatures: List[float] = Field(
        default_factory=list,
        max_length=100,
        description="Seneste rummålinger, ældste først (bruges til anomalidetektion).",
        examples=[[26.3, 26.4, 26.5]],
    )
    hvac_active_minutes: int = Field(
        0, ge=0, le=24 * 60, description="Minutter varme/køling har været aktiv i træk"
    )
    hvac_mode: Optional[Literal["heat", "cool"]] = Field(
        None, description="Hvad anlægget aktuelt gør (heat/cool), hvis det er aktivt"
    )
    hvac_running: bool = Field(
        False,
        description="Har anlægget kørt (ikke slukket eller sat på pause) i hele perioden for "
        "svingningsdetektionen? Svingninger ('oscillation') tjekkes kun, når det er sandt.",
    )
    oscillation_window: Optional[List[float]] = Field(
        None,
        max_length=100,
        description="Målinger fra den seneste time, mens anlægget kørte (ældste først). "
        "Bruges til svingningsdetektion. Udelades den, bruges recent_room_temperatures.",
        examples=[[22.1, 23.9, 22.0, 23.8, 22.1]],
    )
    window_open: bool = Field(False, description="Er vinduet åbent? (vindues-sensor)")
    tolerance: Optional[float] = Field(
        None, ge=0.1, le=5.0,
        description="Hysterese i °C: hvor langt fra setpunktet før der skiftes handling "
        "(standard ±1 °C)",
    )
    decision_model: DecisionModel = Field(
        "rules",
        description="Hvilken model der bestemmer handlingen: 'rules' (regelbaseret) "
        "eller 'decision_tree' (beslutningstræ)",
    )


class AnomalyResult(BaseModel):
    anomaly_detected: bool
    anomaly_types: List[str]
    severity: Literal["none", "warning", "critical"]
    suggested_action: Action
    alerts: List[str]


class Simulation(BaseModel):
    """Simuleret, gradvis regulering – ingen fysisk styring i MVP'en."""

    next_setpoint: float
    steps: List[float]


class ModelOutputs(BaseModel):
    """Hvad hver model foreslår, så de kan sammenlignes."""

    linear_regression_temperature: float
    linear_regression_confidence: float
    rules_action: Action
    decision_tree_action: Action
    decision_tree_confidence: float
    decision_tree_path: List[str]
    decision_model: DecisionModel


class RecommendationResponse(BaseModel):
    current_room_temperature: float
    recommended_temperature: float
    action: Action
    adjustment: float
    anomaly_detected: bool
    anomaly_types: List[str]
    alerts: List[str]
    confidence: float
    explanation: str
    simulation: Simulation
    model_note: str
    models: Optional[ModelOutputs] = None
