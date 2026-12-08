"""Samler de tre dele til én anbefaling.

Rækkefølge:
1. Anomalidetektion – ved sensorfejl stoppes der, og handlingen er manual_review.
2. ML-modellen foreslår en anbefalet temperatur (komforttemperatur ± lille korrektion).
3. Den regelbaserede styring beslutter heat/cool/maintain ud fra den anbefalede temperatur.
4. Ændringen begrænses af sikkerhedsgrænsen, og reguleringen simuleres gradvist.
"""

from app import anomaly, config, control
from app.logging_config import get_logger
from app.ml_model import MODEL_NOTE, model
from app.schemas import RecommendationResponse, TemperatureInput
from app.simulator import simulate

logger = get_logger()


def recommend(data: TemperatureInput, log: bool = True) -> RecommendationResponse:
    room = data.room_temperature
    anomaly_result = anomaly.detect(
        room, data.recent_room_temperatures, data.hvac_active_minutes, data.hvac_mode
    )

    # Sikker handling ved mistanke om sensor-/anlægsfejl: rør ikke ved noget.
    if anomaly_result.suggested_action == "manual_review":
        response = RecommendationResponse(
            current_room_temperature=room,
            recommended_temperature=data.target_temperature,
            action="manual_review",
            adjustment=0.0,
            anomaly_detected=True,
            anomaly_types=anomaly_result.anomaly_types,
            alerts=anomaly_result.alerts,
            confidence=0.0,
            explanation="Data ser upålidelige ud. Der foretages ingen automatisk regulering; "
            "personalet bør kontrollere værelset. " + " ".join(anomaly_result.alerts),
            simulation=simulate(room, room),
            model_note=MODEL_NOTE,
        )
        if log:
            logger.warning("HANDLING manual_review room=%s", room)
        return response

    recommended, confidence = model.recommend(
        room, data.outdoor_temperature, data.forecast_temperatures, data.hour,
        data.target_temperature,
    )
    recommended = max(config.MIN_SETPOINT, min(config.MAX_SETPOINT, recommended))

    decision = control.decide(
        room, recommended, data.outdoor_temperature, data.forecast_temperatures, data.occupied
    )

    explanation = decision.reason
    if not data.forecast_temperatures:
        explanation += " Der var ingen vejrudsigt, så kun aktuel udetemperatur er brugt."
    if anomaly_result.anomaly_detected:
        explanation += " " + " ".join(anomaly_result.alerts)

    target_for_simulation = room if decision.action == "maintain" else recommended
    response = RecommendationResponse(
        current_room_temperature=room,
        recommended_temperature=recommended,
        action=decision.action,
        adjustment=decision.adjustment,
        anomaly_detected=anomaly_result.anomaly_detected,
        anomaly_types=anomaly_result.anomaly_types,
        alerts=anomaly_result.alerts,
        confidence=confidence,
        explanation=explanation,
        simulation=simulate(room, target_for_simulation),
        model_note=MODEL_NOTE,
    )
    if log:
        logger.info(
            "ANBEFALING room=%s recommended=%s action=%s adjustment=%s confidence=%s",
            room, recommended, decision.action, decision.adjustment, confidence,
        )
    return response
