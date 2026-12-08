"""Simulering af gradvis regulering (der styres ikke fysisk i MVP'en)."""

from typing import List

from app import config
from app.schemas import Simulation


def simulate(room: float, target: float, max_steps: int = 10) -> Simulation:
    """Simulér hvordan temperaturen bevæger sig mod target, maks. ét step ad gangen.

    Hvert step ændrer temperaturen højst MAX_ADJUSTMENT_PER_STEP °C.
    """
    limit = config.MAX_ADJUSTMENT_PER_STEP
    steps: List[float] = [round(room, 1)]
    current = room
    for _ in range(max_steps):
        if abs(target - current) < 0.05:
            break
        change = max(-limit, min(limit, target - current))
        current = round(current + change, 1)
        steps.append(current)
    next_setpoint = steps[1] if len(steps) > 1 else steps[0]
    return Simulation(next_setpoint=next_setpoint, steps=steps)
