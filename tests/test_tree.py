"""Tests af beslutningstræet og samspillet mellem modellerne."""

from app import config
from app.control import decide
from app.hotel import Hotel
from app.schemas import TemperatureInput
from app.service import recommend
from app.tree_model import expert_label, generate_synthetic_data, tree_model


def features(room=22.0, recommended=22.0, outdoor=10.0, forecast=None, hour=14,
             occupied=True, window_open=False):
    return tree_model.features(room, recommended, outdoor, forecast or [outdoor],
                               hour, occupied, window_open)


def test_tree_learns_well_on_training_data():
    assert tree_model.accuracy > 0.9


def test_open_window_turns_hvac_off():
    action, confidence, path = tree_model.predict(features(room=18.0, window_open=True))
    assert action == "off"
    assert any("Vindue åbent: ja" in step for step in path)


def test_tree_heats_cold_room_and_cools_hot_room():
    assert tree_model.predict(features(room=19.0))[0] == "heat"
    assert tree_model.predict(features(room=25.0))[0] == "cool"
    assert tree_model.predict(features(room=22.2))[0] == "maintain"


def test_tree_saves_energy_in_empty_room_at_night():
    assert tree_model.predict(features(room=21.5, hour=3, occupied=False))[0] == "off"


def test_window_is_most_important_after_temperature():
    importances = tree_model.importances()
    ranked = sorted(importances, key=importances.get, reverse=True)
    assert ranked[:2] == ["Temperaturforskel", "Vindue åbent"]


def test_synthetic_labels():
    X, y = generate_synthetic_data(n=100)
    assert X.shape == (100, 6)
    assert set(y) <= {"heat", "cool", "maintain", "off"}
    assert expert_label(0.0, 0.0, 12, True, window=True) == "off"


def test_rules_also_turn_off_for_open_window():
    d = decide(room=15.0, target=22.0, outdoor=0.0, window_open=True)
    assert d.action == "off" and d.adjustment == 0.0


def test_service_returns_both_models():
    data = TemperatureInput(room_temperature=25.0, outdoor_temperature=10.0, hour=14,
                            decision_model="decision_tree")
    result = recommend(data, log=False)
    assert result.models.decision_tree_action == "cool"
    assert result.models.rules_action == "cool"
    assert result.action == "cool"
    assert abs(result.adjustment) <= config.MAX_ADJUSTMENT_PER_STEP
    assert result.models.decision_tree_path


def test_agent_rule_has_priority_over_ml_in_simulation():
    """I simuleringen ejes vinduesreglen af agenten: uden agent ser ML-modellen ikke vinduet."""
    def run(agent_enabled):
        h = Hotel(["101"], season="vinter")
        h.set_decision_model("decision_tree")
        h.agent.enabled = agent_enabled
        h.set_window("101", True)
        for _ in range(2):
            h.step()
        return h.rooms["101"]

    with_agent, without_agent = run(True), run(False)
    assert with_agent.ac_status == "paused"
    assert without_agent.ac_status == "on"
    assert with_agent.energy_kwh < without_agent.energy_kwh
