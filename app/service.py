"""Samler de tre dele til én anbefaling.

Rækkefølge:
1. Anomalidetektion – ved sensorfejl stoppes der, og handlingen er manual_review.
2. Lineær regression foreslår en anbefalet temperatur (komforttemperatur ± lille korrektion).
3. Handlingen (heat/cool/maintain/off) vælges af enten den regelbaserede styring eller
   beslutningstræet, alt efter `decision_model`. Begge modellers forslag returneres altid,
   så de kan sammenlignes.
4. Ændringen begrænses af sikkerhedsgrænsen, og reguleringen simuleres gradvist.

Automatikkens grænse: den anbefalede temperatur holdes ALTID inden for
config.AUTO_MIN_SETPOINT–config.AUTO_MAX_SETPOINT (17–23 °C), også når ønsket temperatur
(fx 20 °C + gæstens valg) og ML-modellens korrektion lægges sammen. Kun teknikeren kan gå
uden for grænsen via systemcenteret (se app/room_settings.py).
"""

from app import anomaly, control
from app.domain.value_objects import Setpoint
from app.tree_model import tree_model
from app.infrastructure.log import get_logger
from app.ml_model import MODEL_NOTE, model
from app.schemas import ModelOutputs, RecommendationResponse, TemperatureInput
from app.simulator import simulate

logger = get_logger()


def clamp_to_automation_limits(value: float) -> float:
    """Hold et mål inden for automatikkens grænse (17–23 °C)."""
    return Setpoint.within_automation_limits(value).celsius


def recommend(data: TemperatureInput, log: bool = True) -> RecommendationResponse:
    room = data.room_temperature
    anomaly_result = anomaly.detect(
        room, data.recent_room_temperatures, data.hvac_active_minutes, data.hvac_mode,
        data.hvac_running, data.oscillation_window,
    )

    # Sikker handling ved mistanke om sensor-/anlægsfejl: rør ikke ved noget.
    if anomaly_result.suggested_action == "manual_review":
        response = RecommendationResponse(
            current_room_temperature=room,
            recommended_temperature=clamp_to_automation_limits(data.target_temperature),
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

    recommended, lr_confidence = model.recommend(
        room, data.outdoor_temperature, data.forecast_temperatures, data.hour,
        data.target_temperature,
    )
    recommended = clamp_to_automation_limits(recommended)

    rules = control.decide(
        room, recommended, data.outdoor_temperature, data.forecast_temperatures,
        data.occupied, data.window_open, data.tolerance,
    )
    tree_action, tree_confidence, tree_path = tree_model.predict(
        tree_model.features(
            room, recommended, data.outdoor_temperature, data.forecast_temperatures,
            data.hour, data.occupied, data.window_open,
        )
    )

    if data.decision_model == "decision_tree":
        action = tree_action
        # Træet siger kun retningen; størrelsen kommer fra den anbefalede temperatur.
        # Mindst 0,5 °C, så retningen altid passer med handlingen (fx forkøling).
        if action == "heat":
            adjustment = control.clamp_adjustment(max(recommended - room, 0.5))
        elif action == "cool":
            adjustment = control.clamp_adjustment(min(recommended - room, -0.5))
        else:
            adjustment = 0.0
        explanation = (
            f"Beslutningstræet valgte '{action}' ({tree_confidence:.0%} sikker): "
            + " → ".join(tree_path) + "."
        )
        confidence = round(lr_confidence * tree_confidence, 2)
    else:
        action, adjustment, explanation = rules.action, rules.adjustment, rules.reason
        confidence = lr_confidence

    models = ModelOutputs(
        linear_regression_temperature=recommended,
        linear_regression_confidence=lr_confidence,
        rules_action=rules.action,
        decision_tree_action=tree_action,
        decision_tree_confidence=tree_confidence,
        decision_tree_path=tree_path,
        decision_model=data.decision_model,
    )

    if not data.forecast_temperatures:
        explanation += " Der var ingen vejrudsigt, så kun aktuel udetemperatur er brugt."
    if anomaly_result.anomaly_detected:
        explanation += " " + " ".join(anomaly_result.alerts)

    target_for_simulation = recommended if action in ("heat", "cool") else room
    response = RecommendationResponse(
        current_room_temperature=room,
        recommended_temperature=recommended,
        action=action,
        adjustment=adjustment,
        anomaly_detected=anomaly_result.anomaly_detected,
        anomaly_types=anomaly_result.anomaly_types,
        alerts=anomaly_result.alerts,
        confidence=confidence,
        explanation=explanation,
        simulation=simulate(room, target_for_simulation),
        model_note=MODEL_NOTE,
        models=models,
    )
    if log:
        logger.info(
            "ANBEFALING room=%s recommended=%s action=%s adjustment=%s confidence=%s",
            room, recommended, action, adjustment, confidence,
        )
    return response
