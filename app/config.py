"""Samlede konstanter for MVP'en, så alle grænser står ét sted."""

DEFAULT_TARGET_TEMPERATURE = 22.0  # Ønsket komforttemperatur (°C)
TOLERANCE = 1.0                    # ±1 °C: inden for dette gøres intet
UNOCCUPIED_TOLERANCE = 2.0         # Tomt værelse: bredere bånd, spar energi

MAX_ADJUSTMENT_PER_STEP = 2.0      # Sikkerhedsgrænse: maks. ændring pr. regulering (°C)
MIN_SETPOINT = 16.0                # Laveste setpoint systemet må foreslå
MAX_SETPOINT = 26.0                # Højeste setpoint systemet må foreslå

FORECAST_TREND_THRESHOLD = 3.0     # Ændring i udetemperatur (°C), der regnes som "markant"

# Anomali-grænser
VERY_COLD = 17.0                   # Under dette: meget koldt værelse
VERY_HOT = 27.0                    # Over dette: meget varmt værelse
SENSOR_MIN = 5.0                   # Under dette indendørs: sandsynlig sensorfejl
SENSOR_MAX = 45.0                  # Over dette indendørs: sandsynlig sensorfejl
MAX_JUMP = 3.0                     # Maks. realistisk ændring mellem to målinger (°C)
STUCK_MINUTES = 30                 # Aktiv styring i så mange minutter ...
STUCK_RANGE = 0.2                  # ... uden at temperaturen flytter sig mere end dette
