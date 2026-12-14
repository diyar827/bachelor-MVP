"""Samlede konstanter for MVP'en, så alle grænser står ét sted."""

DEFAULT_TARGET_TEMPERATURE = 20.0  # Standardtemperatur for alle værelser (°C)
TOLERANCE = 1.0                    # ±1 °C: inden for dette gøres intet
UNOCCUPIED_TOLERANCE = 2.0         # Tomt værelse: bredere bånd, spar energi

MAX_ADJUSTMENT_PER_STEP = 2.0      # Sikkerhedsgrænse: maks. ændring pr. regulering (°C)
MIN_SETPOINT = 16.0                # Laveste setpoint systemet må foreslå
MAX_SETPOINT = 26.0                # Højeste setpoint systemet må foreslå

# Automatikkens grænse: agent, ML-model, beslutningstræ og regler må aldrig sætte et mål
# uden for dette interval, heller ikke når gæstens valg og ML-modellens korrektion lægges
# sammen. Kun teknikeren må gå uden for grænsen via systemcenteret.
AUTO_MIN_SETPOINT = 17.0
AUTO_MAX_SETPOINT = 23.0

# Gæster og tilstande (Optaget / Klargøring / Standby)
GUEST_OFFSET_RANGE = 3.0           # Gæsten må justere ±3 °C fra standardtemperaturen
PREP_RATE_PER_HOUR = 0.5           # Klargøring: målet flyttes højst 0,5 °C i timen mod 20 °C

# Agentens regel R8 "Kræver tekniker": værelset kan ikke holdes inden for grænsen
TECH_MARGIN = 0.5                  # Så langt uden for 17–23 °C, før det tæller (°C)
TECH_MINUTES = 60                  # ... i så mange minutter i træk, mens anlægget varmer/køler
TECH_MIN_RECOVERY_PER_HOUR = 1.0   # ... og temperaturen nærmer sig grænsen langsommere end dette

FORECAST_TREND_THRESHOLD = 3.0     # Ændring i udetemperatur (°C), der regnes som "markant"

# Anomali-grænser
VERY_COLD = 16.0                   # Under dette: meget koldt værelse (under automatikkens grænse 17 °C)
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

# Svingninger ("oscillation"): temperaturen pendler op og ned, mens anlægget kører.
# Grænserne er afprøvet mod 24 simulerede timer uden scenarier (ingen falske alarmer).
OSC_MIN_DIRECTION_CHANGES = 3      # Mindst så mange retningsskift inden for den seneste time ...
OSC_MIN_AMPLITUDE = 1.5            # ... og mindst så stor forskel på højeste og laveste måling (°C)
OSC_MIN_STEP = 0.2                 # Ændringer under dette (sensorstøj) tæller ikke som en retning
OSC_VERIFY_DIRECTION_CHANGES = 2   # Mildere krav i en kort observationsperiode (30 min = 4 målinger)

# Agentens regel R7: "afhjælp først, genstart derefter" (alt er simuleret)
RESTART_HYSTERESIS_STEP = 0.5      # Midlertidig ekstra hysterese under afhjælpningen (°C)
RESTART_OBSERVE_MINUTES = 30       # Observationstid efter afhjælpning og efter genstart
RESTART_OFF_MINUTES = 10           # Hvor længe anlægget er slukket under en genstart
RESTART_COOLDOWN_HOURS = 6         # Højst én genstart pr. værelse inden for dette tidsrum
