# Hotel Climate API – AI-baseret temperaturstyring af hotelværelser

## Overblik

Hotel Climate API er en MVP til automatisk temperaturstyring af hotelværelser. Løsningen er en
REST API bygget med **Python og FastAPI** med et web-dashboard, der simulerer et hotel med 404
værelser. Systemet kombinerer tre adskilte komponenter:

1. **Regelbaseret styring** – vælger `heat`, `cool` eller `maintain` med en tolerance på ±1 °C.
2. **Anomalidetektion** – finder meget kolde/varme værelser, sensorfejl, pludselige spring,
   manglende reaktion og svingninger. Ved tvivl returneres `manual_review`.
3. **Machine Learning** – lineær regression anbefaler en temperatur, og et beslutningstræ vælger
   en handling. Begge er trænet på syntetiske data.

Oven på de tre dele kører en **regelbaseret agent** (R1–R8), der bl.a. slukker A/C ved åbent vindue
og opretter sager til en tekniker. Løsningen er struktureret efter udvalgte principper fra
**Domain-Driven Design** og har en **DevSecOps**-pipeline i GitHub Actions.

> **Prototype.** Alle data er fiktive, ML-modellerne er ikke produktionsklare, og den fysiske
> styring af anlægget er simuleret. Systemet udfører aldrig selv risikable handlinger.

![Dashboard](docs/dashboard.png)

## Indhold

- [Tech Stack](#tech-stack)
- [Funktioner](#funktioner)
- [Arkitektur](#arkitektur)
- [Projektstruktur](#projektstruktur)
- [Kom i gang lokalt](#kom-i-gang-lokalt)
- [API-dokumentation](#api-dokumentation)
- [Eksempler på API-kald](#eksempler-på-api-kald)
- [Beslutningsflow og agentens regler](#beslutningsflow-og-agentens-regler)
- [Machine Learning](#machine-learning)
- [Antagelser og grænseværdier](#antagelser-og-grænseværdier)
- [Test](#test)
- [Sikkerhed og CI/CD](#sikkerhed-og-cicd)
- [Demo](#demo)
- [Begrænsninger og videre arbejde](#begrænsninger-og-videre-arbejde)

## Tech Stack

| Teknologi | Formål |
|---|---|
| Python 3.9+ | Programmeringssprog |
| FastAPI | REST API framework |
| Uvicorn | ASGI-webserver |
| Pydantic | Validering af input og output |
| Swagger UI / OpenAPI | API-dokumentation på `/docs` |
| scikit-learn | Machine Learning (Linear Regression + Decision Tree) |
| NumPy | Syntetiske data og beregninger |
| HTML, CSS, JavaScript | Dashboard og systemcenter (uden build-trin) |
| SMTP (smtplib) | Mail ved nye alarmer (valgfrit) |
| pytest + httpx | Automatiske tests (unit, API og integration) |
| Playwright | Browsertest af systemcenteret (valgfrit) |
| ruff | Kodekvalitet (linting) |
| Bandit + pip-audit | Statisk sikkerhedsanalyse og sårbarhedsscan af afhængigheder |
| GitHub Actions | CI-pipeline |
| Dependabot | Automatiske opdateringer af afhængigheder |
| Docker | Containerisering (valgfrit) |

## Funktioner

| Område | Beskrivelse |
|---|---|
| Normal styring | Sammenligner rum- og ønsket temperatur, tager højde for udetemperatur og vejrudsigt, og begrænser ændringen til 2 °C pr. step |
| Anomalier | Meget koldt (< 16 °C), meget varmt (> 27 °C), urealistisk måling, pludseligt spring, ingen reaktion, svingninger. Opretter alarm og foreslår en sikker handling |
| ML-anbefaling | Anbefalet temperatur ud fra rum- og udetemperatur, vejrudsigt og tidspunkt |
| Simuleret regulering | Gradvis regulering mod målet, maks. ét step ad gangen |
| Agent | Sluk A/C ved åbent vindue, genoptag efter lukning, håndter svingninger med simuleret genstart |
| Gæster | Tilstandene Optaget, Klargøring og Standby. Gæstens termostat 17–23 °C |
| Kræver tekniker | Sag med årsag, forsøgte handlinger og forslag, når automatikken ikke kan løse problemet |
| Systemcenter | Indstillinger og værelsesskema pr. værelse (højreklik på et værelse) |
| Alarmer | Vises i dashboardet og kan sendes på mail |
| Logning | Driftslog af anbefalinger, anomalier og handlinger samt audit-log i JSON |

## Arkitektur

```
Browser (dashboard)  ─┐
Swagger UI (/docs)   ─┼─>  FastAPI (app/main.py)
curl / klienter      ─┘          │
                                 ▼
                 Applikationslag: service.py, hotel.py, agent.py
                                 │
        ┌──────────────┬─────────┴──────┬────────────────┐
        ▼              ▼                ▼                ▼
   control.py     anomaly.py     ml_model.py      room_settings.py
   (regler)       (anomalier)    tree_model.py    (systemcenter)
                                 │
                                 ▼
                    Domæne (app/domain): Room, Alert, value objects, events
                                 │  domæne-events
                                 ▼
             Infrastruktur (app/infrastructure): mail, log, audit, sikkerhed
```

### Domain-Driven Design

| Princip | Implementering |
|---|---|
| Bounded contexts | Styring, anomalier, ML, agent, værelsesindstillinger og notifikation i hver sit modul |
| Ubiquitous language | `heat`/`cool`/`maintain`/`off`/`manual_review`, Optaget/Klargøring/Standby og R1–R8 bruges ens i kode, API og dashboard |
| Entiteter | `Room` og `Alert` i `app/domain/` |
| Value objects | `Temperature`, `Setpoint`, `RoomNumber` i `app/domain/value_objects.py` |
| Domæne-events | `AlertRaised`, `TechnicianCaseOpened`, `AlertAcknowledged`. Mail og audit-log lytter på dem |
| Repository | `RoomRepository` (domæne) implementeret af `InMemoryRoomRepository` (infrastruktur) |
| Lagdeling | Domænet importerer aldrig FastAPI, SMTP eller infrastruktur. Kontrolleres af `tests/test_architecture.py` |

## Projektstruktur

```
app/
  main.py              FastAPI: endpoints og dashboard
  config.py            Alle grænser og konstanter
  schemas.py           Input/output-modeller (Pydantic)
  control.py           Del 1: regelbaseret styring
  anomaly.py           Del 2: anomalidetektion
  ml_model.py          Del 3: lineær regression (anbefalet temperatur)
  tree_model.py        Del 3: beslutningstræ (handling)
  service.py           Samler de tre dele til én anbefaling
  simulator.py         Simuleret gradvis regulering
  hotel.py             Simulering af hotellet: værelser, vejr, scenarier og alarmer
  agent.py             Agentens regler R1–R8
  room_settings.py     Systemcenterets indstillinger og validering
  domain/              Domænelag: entiteter, value objects, events, repository
  infrastructure/      Mail, log, audit-log, sikkerhed og repository
static/                Dashboard og systemcenter (HTML, CSS, JavaScript)
data/rooms.json        Hotellets værelsesnumre
tests/                 pytest-tests
docs/                  Skærmbilleder
.github/               CI-workflow og Dependabot
start.py               Starter prototypen med én kommando
requirements.txt       Afhængigheder til lokal kørsel
requirements-lock.txt  Låste versioner til CI og Docker
requirements-dev.txt   Udviklingsværktøjer (ruff, Bandit, pip-audit)
pyproject.toml         Opsætning af pytest, ruff og Bandit
Dockerfile             Valgfri container
.env.example           Skabelon til konfiguration
```

## Kom i gang lokalt

### Forudsætninger

- Python 3.9 eller nyere
- Git
- Docker (valgfrit)

### Installation og start (anbefalet)

```bash
git clone https://github.com/diyar827/bachelor-mvp.git
cd bachelor-mvp
python3 start.py
```

`start.py` opretter et virtuelt miljø (`.venv`), installerer afhængighederne, opretter `.env` med en
tilfældig API-nøgle og åbner dashboardet på http://127.0.0.1:8000. Stop med **Ctrl + C**.
På Windows bruges `python start.py`.

### Manuel installation

```bash
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

| Adresse | Indhold |
|---|---|
| http://127.0.0.1:8000 | Dashboard |
| http://127.0.0.1:8000/docs | Swagger UI |
| http://127.0.0.1:8000/health | Health check |

### Konfiguration

Konfigurationen ligger i `.env` (oprettes ud fra `.env.example` og er i `.gitignore`).
Alle felter er valgfrie. Uden mailopsætning vises alarmer kun i dashboardet.

| Variabel | Formål |
|---|---|
| `API_KEY` | Nøgle til endpoints, der ændrer noget (header `X-API-Key`). Udfyldes af `start.py` |
| `SMTP_HOST`, `SMTP_PORT` | Mailserver, fx `smtp.gmail.com` og `587` (port 465 med SSL virker også) |
| `SMTP_USER`, `SMTP_PASSWORD` | Afsenderkonto og app-adgangskode (mellemrum fjernes automatisk) |
| `ALERT_EMAIL_FROM`, `ALERT_EMAIL_TO` | Afsender og modtagere (komma-separeret) |
| `ALERT_EMAIL_MAX_PER_MINUTE` | Maks. antal mails pr. minut (standard 10) |

Mailopsætningen testes med **Send testmail** i dashboardet. `.env` læses kun ved opstart.

**Gmail (anbefalet):** slå 2-trinsbekræftelse til og lav en app-adgangskode på
<https://myaccount.google.com/apppasswords>. Skolemails hos Microsoft 365 (`smtp.office365.com`)
tillader ofte ikke SMTP-login fra programmer, men kan sagtens være modtager. Fejler testmailen,
viser dashboardet årsagen og et råd (login afvist, SMTP-login slået fra eller ingen forbindelse).

### Docker (valgfrit)

```bash
docker build -t hotel-temp .
docker run -p 8000:8000 -e API_KEY=<lang-tilfældig-nøgle> hotel-temp
```

Containeren kører som ikke-root-bruger og nægter at starte uden `API_KEY`.

## API-dokumentation

Interaktiv dokumentation findes i Swagger UI på `/docs`. Endpoints markeret med 🔒 kræver headeren
`X-API-Key` (tryk **Authorize** i Swagger).

### Kerne-endpoints

| Metode | Endpoint | Beskrivelse |
|---|---|---|
| POST | `/temperature/recommendation` | Anbefalet temperatur, handling, forklaring og simuleret regulering |
| POST | `/temperature/anomaly` | Kontrollerer, om temperaturdata indeholder en anomali |
| GET | `/health` | Kontrollerer, om API'en kører |
| GET | `/docs` | Swagger-dokumentation |

### Simulering

| Metode | Endpoint | Beskrivelse |
|---|---|---|
| GET | `/api/state` | Tid, vejr, alle værelser og alarmer |
| GET | `/api/scenarios` | Tilgængelige scenarier |
| POST 🔒 | `/api/simulation/start` · `stop` · `step` · `reset` | Styr simuleringen |
| POST 🔒 | `/api/simulation/model` | Vælg regler eller beslutningstræ |
| POST 🔒 | `/api/weather` | Start hedebølge eller kuldeperiode |

### Værelser

| Metode | Endpoint | Beskrivelse |
|---|---|---|
| GET | `/api/rooms/{nummer}` | Ét værelse med temperaturhistorik |
| GET | `/api/rooms/{nummer}/settings` | Værelsets indstillinger og grænser |
| POST 🔒 | `/api/rooms/{nummer}/settings` | Gem indstillinger (valideres, 422 ved fejl) |
| POST 🔒 | `/api/rooms/{nummer}/scenario` · `scenario/stop` | Start eller stop et scenarie |
| POST 🔒 | `/api/rooms/{nummer}/window` | Åbn/luk vinduet: `{"open": true}` |
| POST 🔒 | `/api/rooms/{nummer}/window-sensor` | Simulér sensorfejl: `{"fault": true}` |
| POST 🔒 | `/api/rooms/{nummer}/occupancy` | Sæt optaget/ledigt |
| POST 🔒 | `/api/rooms/{nummer}/check-in` · `check-out` | Check-in og check-out |
| POST 🔒 | `/api/rooms/{nummer}/thermostat` | Gæstens termostat: `{"setpoint": 22.5}` |

### Agent, tekniker og alarmer

| Metode | Endpoint | Beskrivelse |
|---|---|---|
| POST 🔒 | `/api/agent/start` · `stop` | Start eller stop agenten |
| POST 🔒 | `/api/agent/settings` | Ventetid, tilfældige vinduer og gæster |
| GET | `/api/agent/events?room=104` | Agentens hændelseslog |
| GET | `/api/technician/cases` | Åbne sager "Kræver tekniker" |
| POST 🔒 | `/api/rooms/{nummer}/technician/resolve` | Afslut sag og genoptag styringen |
| POST 🔒 | `/api/alerts/{id}/acknowledge` | Kvittér for en alarm |

### System

| Metode | Endpoint | Beskrivelse |
|---|---|---|
| GET | `/api/models` | Info om ML-modellerne og beslutningstræet |
| GET | `/api/email/status` | Status for mailopsætning |
| POST 🔒 | `/api/email/test` | Send en testmail |
| POST 🔒 | `/api/tests/run` | Kør de automatiske tests |

### Inputfelter (`/temperature/*`)

| Felt | Type | Påkrævet | Beskrivelse |
|---|---|---|---|
| `room_temperature` | tal (-50 til 100) | ja | Aktuel rumtemperatur (°C) |
| `outdoor_temperature` | tal | ja | Aktuel udetemperatur (°C) |
| `hour` | heltal 0–23 | ja | Tidspunkt på dagen |
| `forecast_temperatures` | liste af tal | nej | Forventet udetemperatur de kommende timer |
| `occupied` | bool | nej (true) | Er værelset optaget? |
| `target_temperature` | tal 16–26 | nej (20) | Ønsket komforttemperatur |
| `recent_room_temperatures` | liste af tal | nej | Seneste målinger, ældste først |
| `hvac_active_minutes` | heltal | nej (0) | Hvor længe anlægget har kørt |
| `hvac_mode` | `heat`/`cool` | nej | Anlæggets aktuelle tilstand |
| `window_open` | bool | nej (false) | Er vinduet åbent? |
| `decision_model` | `rules`/`decision_tree` | nej (`rules`) | Model, der vælger handlingen |

Manglende eller ugyldige værdier (fx tekst, NaN eller uden for grænserne) giver statuskode **422**.

## Eksempler på API-kald

### Anbefaling – varmt værelse

```bash
curl -X POST http://127.0.0.1:8000/temperature/recommendation \
  -H "Content-Type: application/json" \
  -d '{"room_temperature": 26.5, "outdoor_temperature": 24.0,
       "forecast_temperatures": [25.0, 27.0, 28.0], "hour": 14}'
```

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

### Anbefaling – urealistisk måling

```bash
curl -X POST http://127.0.0.1:8000/temperature/recommendation \
  -H "Content-Type: application/json" \
  -d '{"room_temperature": 60.0, "outdoor_temperature": 5.0, "hour": 8}'
```

Svaret indeholder `"action": "manual_review"`, `"adjustment": 0.0` og en advarsel om at kontrollere sensoren.

### Anomali-tjek – pludseligt spring

```bash
curl -X POST http://127.0.0.1:8000/temperature/anomaly \
  -H "Content-Type: application/json" \
  -d '{"room_temperature": 30.0, "outdoor_temperature": 10.0, "hour": 9,
       "recent_room_temperatures": [22.0, 22.1]}'
```

```json
{
  "anomaly_detected": true,
  "anomaly_types": ["sudden_change"],
  "severity": "critical",
  "suggested_action": "manual_review",
  "alerts": ["Pludselig temperaturændring på 7.9 °C mellem to målinger – mulig sensorfejl."]
}
```

### Beskyttet endpoint

```bash
curl -X POST http://127.0.0.1:8000/api/simulation/stop -H "X-API-Key: <nøglen fra .env>"
```

## Beslutningsflow og agentens regler

### Flow pr. værelse

1. **Agenten** kontrollerer vinduer, svingninger og grænser og kan sætte A/C på pause.
2. **Anomalidetektion** kører før styringen. Ved mistanke om fejl returneres `manual_review`,
   og setpointet ændres ikke.
3. **ML-modellen** anbefaler en temperatur: målet ± højst 1,5 °C, altid inden for 17–23 °C.
4. **Den regelbaserede styring** (eller beslutningstræet) vælger handlingen ud fra anbefalingen,
   tolerancen og vejrudsigten.
5. **Ændringen begrænses** til 2 °C pr. step, og reguleringen simuleres gradvist.

Prioritet: sikkerhed (anomalier, manuel kontrol) → drift (agent) → komfort (ML og regler).

### Agentens regler

| Regel | Situation | Handling |
|---|---|---|
| R1 | Vindue åbent, A/C tændt, gyldig sensor | Sluk A/C |
| R2 | Vindue åbent, A/C allerede slukket | Ingen handling |
| R3 | Vindue lukket efter pause | Vent (standard 30 min), hent ny anbefaling og genoptag |
| R4 | Ugyldig vinduessensor | Advarsel og manuel kontrol |
| R5 | Vinduet åbnes igen under ventetiden | A/C forbliver slukket, ventetiden starter forfra |
| R6 | Aktiv alarm eller manuel kontrol | Ingen ny pause, alarmen overskrives ikke |
| R7 | Temperaturen svinger, mens anlægget kører | Hæv hysteresen (+0,5 °C) i 30 min → simuleret genstart (10 min) → verificér i 30 min → ellers manuel kontrol og kritisk alarm. Maks. én genstart pr. 6 timer |
| R8 | Værelset kan ikke holdes inden for 17–23 °C, eller et problem ender i manuel kontrol | Sag "Kræver tekniker" med årsag, forsøg og forslag, samt én mail |

## Machine Learning

| | Lineær regression | Beslutningstræ |
|---|---|---|
| Fil | `app/ml_model.py` | `app/tree_model.py` |
| Forudsiger | Anbefalet temperatur (tal) | Handling: `heat`, `cool`, `maintain`, `off` |
| Input | Rumtemperatur, udetemperatur, vejrudsigt, tidspunkt | Temperaturforskel, udetemperatur, ændring i vejrudsigt, tidspunkt, belægning, vindue |
| Træningsdata | 500 syntetiske datapunkter | Syntetiske historiske beslutninger |
| Styrke | Glidende, præcis værdi | Forklarbar beslutningssti |

Modellerne trænes ved opstart, fordi der ikke findes rigtige historiske data. I dashboardet vælges
mellem regler og beslutningstræ under **Styring**, og energiforbruget kan sammenlignes.

> **ML-modellerne er prototyper og ikke produktionsklare AI-modeller.**

## Antagelser og grænseværdier

Alle grænser står i `app/config.py`.

| Parameter | Værdi |
|---|---|
| Standardtemperatur | 20 °C |
| Tolerance | ±1 °C (±2 °C for tomt værelse) |
| Automatikkens grænse | 17–23 °C (kun teknikeren kan gå uden for) |
| Gæstens justering | ±3 °C |
| Klargøring efter check-out | Maks. 0,5 °C i timen mod 20 °C |
| Sikkerhedsgrænse pr. step | 2 °C |
| Meget koldt / meget varmt | < 16 °C / > 27 °C |
| Sensorfejl | < 5 °C eller > 45 °C indendørs |
| Pludseligt spring | > 3 °C mellem to målinger |
| Ingen reaktion | < 0,2 °C ændring efter 30 min aktiv styring |
| Markant vejrændring | ≥ 3 °C i vejrudsigten |
| Svingninger | ≥ 3 retningsskift og ≥ 1,5 °C udsving inden for 1 time |
| Kræver tekniker | > 0,5 °C uden for 17–23 °C i 60 min med < 1 °C/t bedring |

- Vejrudsigten er valgfri. Mangler den, bruges kun aktuel udetemperatur, og confidence sænkes.
- Værelserne har en fiktiv, fast profil (etage, sol, isolering) ud fra værelsesnummeret.
- Simuleringen bruger simpel fysik: varmetab, solindstråling og anlæggets effekt (maks. 0,4 °C pr. 10 min).
- Ét simuleringsskridt svarer til 10 minutter.

## Test

```bash
pytest
```

Testene kan også køres fra dashboardet med **✓ Kør tests**. Der er over 190 tests.

| Krav | Test |
|---|---|
| 1. Normal temperatur | `test_api.py::test_normal_room`, `test_control.py::test_normal_room_maintains` |
| 2. Meget varmt værelse | `test_api.py::test_very_hot_room`, `test_anomaly.py::test_very_hot_room` |
| 3. Meget koldt værelse | `test_api.py::test_very_cold_room`, `test_anomaly.py::test_very_cold_room` |
| 4. Ekstrem/ugyldig måling | `test_api.py::test_extreme_measurement_gives_manual_review`, `test_invalid_measurement_rejected` |
| 5. Manglende inputdata | `test_api.py::test_missing_room_temperature`, `test_missing_forecast_is_handled` |
| 6. Varmere vejr | `test_api.py::test_warmer_weather_ahead`, `test_control.py::test_warmer_weather_ahead_*` |
| 7. Koldere vejr | `test_api.py::test_colder_weather_ahead`, `test_control.py::test_colder_weather_ahead_*` |
| 8. Statuskoder for endpoints | `test_api.py::test_health`, `test_docs_available`, `test_simulation_endpoints` m.fl. |
| 9. Sikkerhedsgrænse | `test_api.py::test_adjustments_within_safety_limit`, `test_control.py::test_adjustment_never_exceeds_safety_limit` |

| Testfil | Dækker |
|---|---|
| `test_control.py` | Regelbaseret styring |
| `test_anomaly.py` | Anomalidetektion og svingninger |
| `test_ml.py`, `test_tree.py` | ML-modellerne |
| `test_api.py` | Endpoints, validering og statuskoder |
| `test_hotel.py` | Hotel-simuleringen, scenarier og alarmer |
| `test_agent.py` | Agentens regler R1–R7 |
| `test_guests.py` | Gæster, tilstande, 17–23 °C-grænsen og R8 |
| `test_system_center.py`, `test_context_menu.py` | Systemcenter og højrekliksmenu (browsertest springes over uden Playwright) |
| `test_notifier.py` | Mail ved alarmer |
| `test_domain.py`, `test_architecture.py` | Domænelag og lagdeling (DDD) |
| `test_security.py` | API-nøgle, sikkerheds-headere og audit-log |

## Sikkerhed og CI/CD

### CI-pipeline

`.github/workflows/ci.yml` kører ved hvert push til `main` og ved hver pull request:

| Job | Værktøj |
|---|---|
| Tests | pytest |
| Kodekvalitet | ruff |
| Sikkerhed | Bandit (statisk analyse) og pip-audit (sårbare afhængigheder) |

Dependabot opretter automatisk pull requests med opdateringer. Tjekkene kan køres lokalt:

```bash
pip install -r requirements-dev.txt
pytest
ruff check app tests start.py
bandit -c pyproject.toml -r app start.py
pip-audit -r requirements-lock.txt
```

### Sikkerhedstiltag

| Tiltag | Implementering |
|---|---|
| Inputvalidering | Pydantic og value objects. Ugyldigt input giver 422 |
| Adgangskontrol | Ændrende endpoints kræver `X-API-Key`, sammenlignet i konstant tid |
| Hemmeligheder | Kun i `.env`, som ikke versionsstyres. Nøglen logges aldrig |
| Logning og audit | Driftslog og audit-log (`logs/audit.jsonl`) af alarmer, sager og ændrende kald |
| Sikkerheds-headere | `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Cross-Origin-Opener-Policy` |
| Mindste rettigheder | Server på 127.0.0.1, CI med læseadgang, container som ikke-root |
| Safe by design | Ved mistanke om fejl låses værelset (`manual_review`), og der oprettes en sag |

## Demo

1. Kør `python3 start.py` og tryk **▶ Start simulering**.
2. Klik på et værelse og tryk **Åbn vinduet**. Agenten slukker A/C (R1). Luk vinduet, og styringen genoptages (R3).
3. Vælg scenariet **Sensorfejl**. Værelset går i manuel kontrol, og en sag **Kræver tekniker** oprettes (R8).
4. Vælg **Temperaturen svinger** og følg agentens afhjælpning og simulerede genstart (R7).
5. Skift **Styring** til *Beslutningstræ (ML)* og se træets beslutningssti for et værelse.
6. Højreklik på et værelse og åbn **systemcenteret**.

![Systemcenter](docs/system-center.png)

## Begrænsninger og videre arbejde

- Data og anlæg er simuleret. Næste skridt er integration med rigtige sensorer og et CTS-anlæg.
- Tilstanden ligger i hukommelsen. En database (fx PostgreSQL) er nødvendig til historiske data.
- ML-modellerne er trænet på syntetiske data og skal gentrænes på rigtige driftsdata.
- Der er ingen brugerlogin med roller, HTTPS eller central logopsamling.
