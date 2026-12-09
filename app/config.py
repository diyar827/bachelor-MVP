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

# Systemcenter: tilladte intervaller og trin for værelsesindstillinger (°C).
# Ret her for at give mere eller mindre spillerum.
SETTINGS_LIMITS = {
    "setpoint": (16.0, 28.0, 0.5),          # ønsket, varme- og kølesetpunkt, komfortgrænser
    "standby_heating": (12.0, 20.0, 0.5),   # laveste temperatur i standby
    "standby_cooling": (24.0, 32.0, 0.5),   # højeste temperatur i standby
    "hysteresis": (0.2, 3.0, 0.1),          # skiftemargin mellem varme/køl/hold
    "setpoint_offset": (-5.0, 5.0, 0.5),    # setpunktsstiller (gæstens justering) i K
    "setpoint_offset_range": (0.0, 5.0, 0.5),  # hvor meget setpunktsstilleren må flytte (± K)
    "bathroom_setpoint": (18.0, 28.0, 0.5),  # badeværelsets komfortsetpunkt (gulvvarme)
    "bathroom_standby": (14.0, 24.0, 0.5),   # badeværelsets setpunkt i standby
}
MIN_DEADBAND = 1.0                 # Mindste afstand mellem varme- og kølesetpunkt
