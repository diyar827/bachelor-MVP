# Bachelor MVP – AI-baseret temperaturstyring af et hotelværelse

Et lille **proof of concept**, der viser idéen bag automatisk temperaturstyring på et
hotelværelse. Det er ikke en rigtig prototype: data er syntetiske, ML-modellen er en
simpel demonstration, og den fysiske styring er **simuleret**.

## Hvad systemet gør

For ét værelse tager systemet imod rumtemperatur, udetemperatur, vejrudsigt, tidspunkt,
belægning og ønsket komforttemperatur og returnerer:

- en **anbefalet temperatur**
- en **handling**: `heat`, `cool`, `maintain` eller `manual_review`
- en **forklaring** på beslutningen
- information om **anomalier** og advarsler
- en **simuleret, gradvis regulering** (maks. 2 °C pr. step)

## Projektstruktur

```
app/
  config.py          Alle grænser og konstanter (tolerance, sikkerhedsgrænse, anomali-grænser)
  schemas.py         Input/output-modeller med validering (Pydantic)
  control.py         Del 1: Regelbaseret styring (tolerance ±1 °C, vejrudsigt)
  anomaly.py         Del 2: Anomalidetektion (meget koldt/varmt, sensorfejl, spring, ingen reaktion)
  ml_model.py        Del 3: ML-prototype (lineær regression på syntetiske data)
  simulator.py       Simuleret gradvis regulering
  service.py         Samler de tre dele til én anbefaling
  logging_config.py  Logning af anbefalinger, anomalier og handlinger
  main.py            FastAPI-endpoints
tests/               pytest-tests
```

## Flow

1. **Anomalidetektion** køres først. Ved mistanke om sensorfejl eller defekt anlæg
   returneres `manual_review`, og setpointet ændres ikke (ingen risikable automatiske handlinger).
2. **ML-modellen** foreslår en anbefalet temperatur: komforttemperaturen ± højst 1,5 °C
   (fx lidt køligere om natten, og lidt lavere hvis det bliver varmere udenfor).
3. **Den regelbaserede styring** vælger `heat`, `cool` eller `maintain` ud fra den anbefalede
   temperatur, tolerancen og vejrudsigten.
4. Ændringen **begrænses til 2 °C pr. step**, og reguleringen simuleres gradvist.

## Antagelser

- Komforttemperatur er 22 °C, med en tolerance på ±1 °C (±2 °C hvis værelset er tomt).
- En ændring på mere end 2 °C pr. step betragtes som usikker.
- Systemet foreslår setpoints mellem 16 og 26 °C.
- Indendørs målinger under 5 °C eller over 45 °C antages at være sensorfejl.
- Under 17 °C er "meget koldt", over 27 °C er "meget varmt".
- Et spring på mere end 3 °C mellem to målinger antages at være en sensorfejl.
- Hvis anlægget har kørt i 30 min, og temperaturen har ændret sig mindre end 0,2 °C,
  er der mistanke om fejl.
- En ændring i udetemperaturen på mindst 3 °C i vejrudsigten regnes som "markant".
- Vejrudsigten er valgfri. Mangler den, bruges kun aktuel udetemperatur, og confidence sænkes.

> **ML-modellen er en prototype og ikke en produktionsklar AI-model.** Den trænes ved opstart
> på 500 syntetiske datapunkter, fordi der ikke findes rigtige historiske data.

## Installation

Kræver Python 3.9 eller nyere. På Mac hedder kommandoen typisk `python3`.

```bash
python3 -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Kørsel

```bash
uvicorn app.main:app --reload
```

- Swagger-dokumentation: http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/health

## Test

```bash
pytest
```

Testene dækker normalt, meget varmt og meget koldt værelse, ekstreme/ugyldige målinger,
manglende data, varmere og koldere vejr, statuskoder for alle endpoints og at ingen
ændring overskrider sikkerhedsgrænsen.

## Eksempler på API-kald

### Anbefaling (varmt værelse)

```bash
curl -X POST http://127.0.0.1:8000/temperature/recommendation \
  -H "Content-Type: application/json" \
  -d '{"room_temperature": 26.5, "outdoor_temperature": 24.0,
       "forecast_temperatures": [25.0, 27.0, 28.0], "hour": 14}'
```

Svar:

```json
{
  "current_room_temperature": 26.5,
  "recommended_temperature": 21.7,
  "action": "cool",
  "adjustment": -2.0,
  "anomaly_detected": false,
  "anomaly_types": [],
  "alerts": [],
  "confidence": 0.89,
  "explanation": "Værelset er 4.8 °C over den anbefalede temperatur.",
  "simulation": {"next_setpoint": 24.5, "steps": [26.5, 24.5, 22.5, 21.7]},
  "model_note": "ML-komponenten er en prototype trænet på syntetiske data og er ikke en produktionsklar AI-model."
}
```

### Anbefaling (urealistisk måling)

```bash
curl -X POST http://127.0.0.1:8000/temperature/recommendation \
  -H "Content-Type: application/json" \
  -d '{"room_temperature": 60.0, "outdoor_temperature": 5.0, "hour": 8}'
```

Svaret har `"action": "manual_review"`, `"adjustment": 0.0` og en advarsel om at kontrollere sensoren.

### Anomali-tjek (pludseligt spring)

```bash
curl -X POST http://127.0.0.1:8000/temperature/anomaly \
  -H "Content-Type: application/json" \
  -d '{"room_temperature": 30.0, "outdoor_temperature": 10.0, "hour": 9,
       "recent_room_temperatures": [22.0, 22.1]}'
```

Svar:

```json
{
  "anomaly_detected": true,
  "anomaly_types": ["sudden_change"],
  "severity": "critical",
  "suggested_action": "manual_review",
  "alerts": ["Pludselig temperaturændring på 7.9 °C mellem to målinger – mulig sensorfejl."]
}
```

### Ugyldigt input

Mangler `room_temperature`, eller er værdien ikke et tal (eller uden for -50 til 100 °C),
svarer API'en med statuskode **422** og en beskrivelse af fejlen.

## Inputfelter

| Felt | Type | Påkrævet | Beskrivelse |
|---|---|---|---|
| `room_temperature` | tal | ja | Aktuel rumtemperatur (°C) |
| `outdoor_temperature` | tal | ja | Aktuel udetemperatur (°C) |
| `hour` | heltal 0-23 | ja | Tidspunkt på dagen |
| `forecast_temperatures` | liste af tal | nej | Forventet udetemperatur de kommende timer |
| `occupied` | bool | nej (true) | Er værelset optaget? |
| `target_temperature` | tal 16-26 | nej (22) | Ønsket komforttemperatur |
| `recent_room_temperatures` | liste af tal | nej | Seneste målinger, ældste først |
| `hvac_active_minutes` | heltal | nej (0) | Hvor længe varme/køling har kørt |
