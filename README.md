# Bachelor MVP – AI-baseret temperaturstyring af et hotel

En **prototype** med web-dashboard, der viser idéen bag automatisk temperaturstyring på
hotelværelser. Alle data er **fiktive**, ML-modellen er en simpel demonstration, og den
fysiske styring er **simuleret**.

## Kom i gang (én kommando)

Kræver Python 3.9 eller nyere (findes allerede på en Mac).

1. Åbn mappen i VS Code.
2. Åbn terminalen i VS Code: menuen **Terminal → New Terminal**.
3. Skriv denne kommando og tryk Enter:

```bash
python3 start.py
```

Første gang installeres de nødvendige pakker automatisk (tager et minuts tid).
Derefter åbner dashboardet sig selv i browseren på http://127.0.0.1:8000.

**Stop** prototypen ved at klikke i terminalen og trykke **Ctrl + C**.
(På Windows hedder kommandoen `python start.py`.)

Docker er **ikke** nødvendig. `start.py` er stadig den måde, prototypen køres på.
Første gang laver `start.py` også en tilfældig API-nøgle i `.env`; dashboardet bruger den
automatisk, så du skal ikke gøre noget (se [Sikkerhed og DevSecOps](#sikkerhed-og-devsecops)).

## Dashboardet

![Dashboard-oversigt: værelser pr. etage, detaljer og alarmer](docs/dashboard.png)

- **▶ Start simulering** – tiden går (1 skridt = 10 simulerede minutter). **Ét skridt** kører kun ét.
- **Hastighed** – hvor hurtigt simuleringen kører.
- **Årstid + Nulstil** – start forfra med vinter- eller sommervejr.
- **Vejr** – start en hedebølge eller kuldeperiode for hele hotellet.
- **Værelser pr. etage** – alle 404 værelser (001–027, 101–154, …, 701–753). Farven viser status:
  gul = advarsel, rød = manuel kontrol. En prik viser, om værelset varmer (orange) eller køler (blå).
  Grå numre er ledige værelser.
  Lilla felt = A/C sat på pause af agenten. En lille blå firkant = vinduet er åbent
  (rød/stribet = vinduessensoren fejler).
- **Filter** – vælg én etage, og vis fx kun *åbne vinduer*, *aktive alarmer* eller *agenthandlinger*.
- **Agent** – start/stop agenten, vælg hvor længe den venter, før styringen genoptages, og slå
  *tilfældige vinduer* og *tilfældige gæster* til/fra. Banneret viser agentens seneste handling.
- **Kræver tekniker** – åbne sager (regel R8) står øverst med årsag, hvad automatikken har
  forsøgt, og et forslag. **Afslut sag** kvitterer værelsets alarmer og genoptager styringen.
- **Gæstens termostat** – i værelsespanelet til højre: tilstand (Optaget, Klargøring, Standby),
  termostat med − og + (17–23 °C) og **Check-in/Check-out**. Gule felter er værelser i klargøring.
- **Højreklik på et værelse** – åbn **systemcenteret** (se nedenfor).
- **Klik på et værelse** – se graf for de seneste 12 timer, vindues-, A/C- og agentstatus, agentens
  seneste handling med forklaring, og knapperne **Åbn/Luk vinduet** og **Simulér sensorfejl (vindue)**.
  Du kan også starte scenarierne *Sensorfejl*, *Anlæg virker ikke*, *Varme sidder fast på fuld*,
  *Temperaturen svinger* og *Temperaturen svinger (genstart hjælper ikke)*.
- **Agentens hændelseslog** – tidspunkt, værelse, hændelse, beslutning, resultat og regel.
- **Alarmer** – nye anomalier dukker op her. Et værelse i "manuel kontrol" får slukket anlægget,
  indtil du trykker **Kvittér** på dets alarmer. Systemet gør aldrig selv noget risikabelt.
- **✓ Kør tests** – kører alle automatiske tests og viser resultatet.

### Forslag til demo

1. Tryk **Start simulering**. Værelserne holder sig omkring standardtemperaturen på 20 °C.
2. Klik på et værelse og tryk **Åbn vinduet**. I næste skridt slukker agenten selv A/C (lilla felt),
   og hændelsen står i hændelsesloggen. Tryk **Luk vinduet**: agenten venter 30 min (simuleret)
   og genoptager så styringen med en ny anbefaling.
3. Vælg **Sensorfejl** på et andet værelse. Målingen springer 9 °C, og værelset går straks i
   manuel kontrol.
4. Tryk **Kvittér** på alarmerne, og værelset overgår til automatisk styring igen.
5. Start en **Hedebølge** i sommer-tilstand og se værelserne begynde at køle.
6. Skift **Styring** til *Beslutningstræ (ML)*, klik på et værelse og se træets beslutningssti.
7. Lad simuleringen køre med *Tilfældige vinduer* slået til, og vælg filteret *Agenthandlinger*.
8. Klik på et optaget værelse og skru termostaten op til 23 °C med **+**. Den anbefalede
   temperatur følger med (højst 23 °C). Tryk **Check-out**: gæstens valg nulstilles, feltet
   bliver gult (Klargøring), og målet falder 0,5 °C i timen mod 20 °C (ca. 6 timer fra 23 °C).
9. Vælg **Sensorfejl** eller **Anlæg virker ikke** på et værelse. Øverst dukker en sag
    *Kræver tekniker* op, og hændelsesloggen viser regel R8. Tryk **Afslut sag**.
10. Vælg **Temperaturen svinger** på et værelse. Temperaturen pendler op og ned, mens anlægget kører.
   Efter ca. 30 min (simuleret) opdager agenten svingningerne og følger regel R7: først hæver den
   hysteresen midlertidigt (*afhjælper*), og når det ikke hjælper, genstarter den anlægget
   (10 min slukket) og verificerer bagefter, at svingningerne er væk ("genstart virkede"). Vælg
   derefter **Temperaturen svinger (genstart hjælper ikke)** på et andet værelse: her ender
   forløbet i manuel kontrol med den kritiske alarm *"Svingninger fortsætter efter genstart –
   kontakt tekniker"*. Følg trinene i agentens hændelseslog (regel R7). **Genstarten er
   simuleret** og er ikke forbundet til et rigtigt anlæg.

## Gæster, standardtemperatur og "Kræver tekniker"

**Standardtemperatur:** Alle værelser har 20 °C som standard (`desired_setpoint`). Starttemperaturen
varierer stadig lidt (±1,5 °C), og resten af profilen (sol, isolering, etage, belægning) trækkes
præcis som før.

**Tre tilstande** (`occupancy_state`):

| Tilstand | Hvornår | Mål |
|---|---|---|
| **Optaget** | Gæsten er tjekket ind | 20 °C + gæstens valg (±3 °C, dvs. 17–23 °C) fra termostaten i værelsespanelet |
| **Klargøring** | Lige efter check-out | Gæstens valg nulstilles, og målet flyttes højst 0,5 °C i timen mod 20 °C |
| **Standby** | Tomt, udtjekket værelse | 20 °C (erstatter det tidligere bånd på 18–26,5 °C) |

Gæstens valg virker fuldt ud. Det lægges til standardtemperaturen, før ML-modellen får målet, så det
ikke længere låses til ±1,5 °C af varme- og kølesetpunktet.

**Automatikkens grænse 17–23 °C:** Agent, ML-model, beslutningstræ og regler sætter aldrig et mål
uden for 17–23 °C, heller ikke når gæstens valg og ML-modellens korrektion (±1,5 °C) lægges sammen.
Grænsen håndhæves i `service.recommend` (gælder også REST-API'et) og i `apply_settings` (komfortområdet
er som standard 17–23 °C). **Kun teknikeren** kan gå uden for grænsen i systemcenteret ved at udvide
komfortområdet og sætte ønsket setpunkt fx til 25 °C. Så bruges teknikerens setpunkt direkte.

**Kræver tekniker (regel R8):** Agenten stopper automatikken på værelset (manuel kontrol), opretter en
kritisk alarm *Kræver tekniker*, logger det i hændelsesloggen og sender én mail, når

- værelset ligger mere end 0,5 °C uden for 17–23 °C i 60 min, mens anlægget varmer eller køler, og
  temperaturen nærmer sig grænsen med mindre end 1 °C i timen (så et værelse, der hurtigt varmes op
  efter et åbent vindue, ikke giver en sag), eller
- en anden situation ender i manuel kontrol: sensorfejl, pludseligt spring, ingen reaktion fra
  anlægget, ugyldig vinduessensor (R4) eller svingninger efter genstart (R7).

Hver sag viser **årsag**, **hvad automatikken har forsøgt** og et **forslag til teknikeren**. Den
udløsende alarm (fx *Pludseligt spring*) vises stadig, men sender ikke en ekstra mail. Der er højst
én åben sag pr. værelse. Et døgn med alle 404 værelser, tilfældige vinduer og gæster gav 0 falske
sager både vinter og sommer.

**Tilfældige gæster** (kan slås til og fra ligesom tilfældige vinduer): check-out kl. 7–12,
check-in kl. 14–22 (kun på værelser i standby) og justeringer af termostaten kl. 7–23. De bruger
deres egen tilfældighedsgenerator, så de øvrige tilfældigheder er uændrede. Alle grænser og
sandsynligheder står i `app/config.py` og øverst i `app/hotel.py`.

## Systemcenter for hvert værelse

![Systemcenteret for et værelse: værelsesskema med ventilation, ventiler, vindue, badeværelse og klimamode-grafer](docs/system-center.png)

Systemcenteret samler alt om ét værelse og lader dig ændre værelsets indstillinger.
**Alt er simuleret:** ændringer påvirker kun simuleringens tilstand, og der er ingen
forbindelse til et rigtigt A/C- eller CTS-anlæg.

### Sådan åbner du det

- **Højreklik** på et værelse og vælg **⚙ Åbn systemcenter**. Browserens egen menu vises ikke.
  Menuen kan også vise detaljer og åbne/lukke vinduet.
- **Klik** på et værelse og tryk **⚙ Åbn systemcenter** i sidepanelet.
- **Tastatur:** Tab til et værelse og tryk **S** (systemcenter), **Shift+F10** (menuen) eller
  **Enter** (detaljer). **Esc** lukker.

### Fanerne

| Fane | Indhold |
|---|---|
| **Status** | Et **værelsesskema** (se nedenfor), status for varme, A/C og ventilation, beregnet og ønsket setpunkt og agentens seneste handling med tid og forklaring. Knapper til at simulere vindue og sensorfejl. |
| **Temperatur og klima** | Varme til/fra og varme-setpoint, køling/A/C til/fra og køle-setpoint, ønsket temperatur, hysterese, setpunktsstiller og temperaturskalaen. |
| **Ventilation og fan** | Fan speed (auto, lav, mellem, høj) og ventilation (auto, til, fra). |
| **Komfort og standby** | Komfortområde (min/maks), standby til/fra, standby-temperaturer og badeværelset (gulvvarme til/fra, setpunkt, standby-setpunkt og hysterese). |
| **Alarmer og hændelseslog** | Aktive alarmer (med Kvittér) og agentens hændelseslog for værelset. |

### Værelsesskemaet (Status-fanen)

Skemaet er inspireret af et CTS-billede, men alle tal kommer fra simuleringen:

- **Indblæsning og udsugning** med spjæld (Åben/Lukket). Spjældene er åbne, når ventilationen kører.
- **Ventilator** med trin (0–3), procent og om den står på Auto eller Manuel.
- **Køle- og varmeventil** i procent. Jo mere anlægget køler eller varmer, jo mere åbner ventilen.
- **Værelset:** setpunktsstiller (gæstens justering i K), kalkuleret setpunkt, aktuel temperatur
  og hvor meget setpunktsstilleren må justere (±K).
- **Vinduet:** lukket, åbent eller sensorfejl.
- **Badeværelset:** eget kalkuleret setpunkt, aktuel temperatur, hysterese og gulvvarme
  (Indkoblet/Udkoblet).
- **Klimamode-grafer** for værelset og badeværelset. Røde linjer er varmegrænser, blå linjer
  kølegrænser. De inderste linjer er komfort, de yderste standby, og de linjer, der bruges lige nu,
  er fremhævet. Den stiplede linje er det kalkulerede setpunkt, og "Nu" er den aktuelle temperatur.
- **Bundlinjen** viser rum nr., booking status og værelsesstatus (Komfort, Standby,
  Pause eller Manuel kontrol).

Skalaen viser standby-området, varmegrænsen, komfortområdet, kølegrænsen, hysteresen og den
aktuelle temperatur ("Nu"). Den opdateres, mens du ændrer værdierne. Tryk **Gem ændringer** for at
gemme, eller **Fortryd** for at gå tilbage. Du får en tydelig besked, om ændringen blev gemt.

### Indstillinger og grænser

Alle værdier valideres på serveren, før de gemmes. Grænserne står i `app/config.py`
(`SETTINGS_LIMITS`) og kan ændres der.

| Indstilling | Område | Trin |
|---|---|---|
| Ønsket temperatur, varme- og køle-setpoint, komfort min/maks (standard 20 / 17 / 23 / 17–23 °C) | 16–28 °C | 0,5 °C |
| Standby varme, nødgrænse (standard 16 °C) | 12–20 °C | 0,5 °C |
| Standby køling, nødgrænse (standard 24 °C) | 24–32 °C | 0,5 °C |
| Hysterese (værelse og badeværelse) | 0,2–3 °C | 0,1 °C |
| Setpunktsstiller | ± det tilladte område, højst ±5 K | 0,5 K |
| Setpunktsstillerens område | 0–5 K | 0,5 K |
| Badeværelse setpunkt | 18–28 °C | 0,5 °C |
| Badeværelse standby | 14–24 °C | 0,5 °C |

Desuden skal komfort min være under komfort maks, den ønskede temperatur ligge i komfortområdet,
varme-setpointet ligge på eller under komfort min og køle-setpointet på eller over komfort maks.
Der skal være mindst 1 °C mellem varme og køling, og standby-grænserne skal ligge uden for dem.
Badeværelsets standby-setpunkt skal være lavere end dets setpunkt, og setpunktsstilleren må ikke
gå ud over det tilladte område. Ugyldige værdier giver en dansk fejlbesked, og intet gemmes.

### Sådan bruger simuleringen indstillingerne

- ML-anbefalingen holdes inden for komfortområdet (standard 17–23 °C). Hysteresen bruges som tolerance.
- Setpunktsstilleren er gæstens valg fra termostaten. Den lægges til ønsket setpunkt, før ML-modellen
  får målet, og nulstilles ved check-out.
- Gulvvarmen i badeværelset tænder under setpunkt − hysterese/2 og slukker over
  setpunkt + hysterese/2. Badeværelset påvirkes også af værelsets temperatur.
- Kommer temperaturen under varme-setpoint minus hysterese, varmes der. Over køle-setpoint plus
  hysterese køles der.
- Et **ledigt** værelse med standby slået til sigter efter ønsket setpunkt (20 °C). Uden for
  standby-nødgrænserne (16/24 °C) varmes eller køles der altid.
- Er varme eller køling slået fra, bruges den ikke.
- Fan speed påvirker, hvor hurtigt værelset varmes eller køles. Ventilation bruger lidt strøm og
  trækker temperaturen svagt mod udetemperaturen.
- **Agentens pause og manuel kontrol (alarmer) går altid forud for indstillingerne.**

### Afprøv vindue-agenten med køling

1. Vælg **Sommer** og tryk **Nulstil**, start evt. en **Hedebølge**.
2. Åbn systemcenteret for et optaget værelse, der køler (blå prik).
3. Tryk **Åbn vinduet (simulér)** på fanen Status og tryk **Ét skridt**. Agenten skriver fx
   *"A/C sat på pause, fordi vinduet er åbent (A/C'en kølede, og sensoren er gyldig)"*.
4. Tryk **Luk vinduet**. Styringen genoptages efter den forsinkelse, der er valgt under Agent.
5. Tryk **Simulér sensorfejl (vindue)**: du får en advarsel, og agenten gør ikke noget automatisk.

## Agenten: sluk A/C ved åbent vindue

> **Dette er en simulation.** Agenten, vinduerne, sensorerne og A/C-anlæggene er fiktive.
> Prototypen er **ikke** forbundet til et rigtigt A/C-, HVAC- eller CTS-anlæg og sender ingen
> kommandoer ud af programmet.

Agenten (`app/agent.py`) er en selvstændig komponent, der kører **automatisk** i hvert
simuleringsskridt (10 min), så længe den er startet. Brugeren skal ikke trykke på noget for at
udløse den. For hvert værelse gør den det samme:

1. **Observér** – læs vinduessensoren og værelsets A/C-status.
2. **Opdag** – er vinduet blevet åbnet eller lukket, eller melder sensoren fejl?
3. **Validér** – er sensorværdien gyldig? Er der en aktiv alarm eller manuel kontrol?
4. **Regler** – anvend faste regler (se nedenfor). Der bruges ingen ML eller LLM til beslutningen.
5. **Handl** – send en *simuleret* kommando: sæt A/C på pause eller genoptag styringen.
6. **Verificér** – læs tilstanden igen og tjek, at kommandoen virkede.
7. **Log** – gem tidspunkt, værelse, hændelse, beslutning, resultat og regel i hændelsesloggen.
8. **Vis** – dashboardet viser status, seneste handling og alarmer.

### Regler

| Regel | Situation | Agentens handling |
|---|---|---|
| R1 | Vindue åbent, A/C tændt, sensor gyldig | Sluk A/C. Status `paused_window_open`. Log og vis i dashboardet. |
| R2 | Vindue åbent, A/C allerede slukket | Ingen handling (ingen unødige kommandoer). |
| R3 | Vindue lukket efter en pause | Vent den valgte tid (standard 30 min), hent en ny temperaturanbefaling, og genoptag styringen. |
| R4 | Vinduessensoren mangler eller melder en ugyldig værdi | Ingen automatisk handling. Opret en advarsel og markér værelset til manuel kontrol. |
| R5 | Vinduet åbnes igen, mens agenten venter | A/C forbliver slukket, og ventetiden starter forfra (hysterese). A/C tænder og slukker ikke ved hver lille hændelse. |
| R6 | Aktiv alarm eller manuel kontrol på værelset | Agenten sætter ikke selv en pause i gang og overskriver aldrig alarmen. Den må godt ophæve sin egen pause, når vinduet lukkes. |
| R7 | Temperaturen svinger (`oscillation`), mens anlægget kører | Afhjælp først, genstart derefter: hæv hysteresen midlertidigt (+0,5 °C) og observér 30 min. Stoppet → sæt hysteresen tilbage ("løst uden genstart"). Ellers genstart anlægget én gang (10 min slukket, derefter en frisk anbefaling) og verificér i 30 min. Hjælper det ikke → manuel kontrol og kritisk alarm med mail. Højst én genstart pr. værelse pr. 6 timer. Kræver gyldig vinduessensor, lukket vindue, ingen manuel kontrol og ingen andre åbne kritiske alarmer. |
| R8 | Værelset kan ikke holdes inden for 17–23 °C, eller en anden situation ender i manuel kontrol | Stop automatikken (manuel kontrol), opret alarmen *Kræver tekniker* med årsag, forsøg og forslag, log det og send én mail. Se afsnittet om gæster og "Kræver tekniker". |

**R7 er den eneste undtagelse** fra princippet om, at systemet aldrig selv gør noget risikabelt: en
afgrænset, *simuleret* genstart af ét værelses anlæg. Den er ikke forbundet til et rigtigt anlæg.
Svingninger opdages i `app/anomaly.py`, når de seneste målinger (1 time, kun mens anlægget kører)
skifter retning mindst `OSC_MIN_DIRECTION_CHANGES` gange, og udsvinget er mindst
`OSC_MIN_AMPLITUDE` °C. Sensorfejl, pludselige spring og urealistiske målinger tæller ikke som
svingninger; de går stadig til manuel kontrol. Alle grænser og tider står i `app/config.py`.

**Prioritet:** Anomalier og manuel kontrol (sikkerhed) går forud for agenten, og agenten (drift) går
forud for ML-styringen. I simuleringen ejes vinduesreglen derfor af agenten: ML-modellerne får ikke
vinduesstatus fra simuleringen. Stopper du agenten, bliver A/C ved med at køre for åbent vindue, og
det kan du se på energiforbruget. Når agenten stoppes, ophæves dens egne pauser.

### Sådan simuleres vindueshændelser

- **Manuelt:** Klik på et værelse og brug **Åbn vinduet / Luk vinduet** og
  **Simulér sensorfejl (vindue) / Reparér vinduessensor**.
- **Automatisk:** Med **Tilfældige vinduer** slået til åbner "gæster" af og til vinduet i optagne
  værelser mellem kl. 7 og 22, og vinduerne lukkes igen efter i snit ca. 1½ time.
- **Via API:** `POST /api/rooms/{nummer}/window` med `{"open": true}` og
  `POST /api/rooms/{nummer}/window-sensor` med `{"fault": true}`.

### Afprøv agenten

1. Start prototypen med `python3 start.py`.
2. Tjek, at knappen viser **● Agent kører**.
3. Klik på et værelse og tryk **Åbn vinduet**, og tryk så **Ét skridt**. Værelset bliver lilla, A/C står
   som *Pause (agent)*, og hændelsesloggen viser regel R1.
4. Tryk **Luk vinduet** og derefter **Ét skridt** tre gange. Efter 30 simulerede minutter genoptages
   styringen (R3).
5. Tryk **Simulér sensorfejl (vindue)** på et andet værelse og tag ét skridt. Værelset går i manuel
   kontrol med en advarsel (R4).
6. Tryk **Agent kører** for at stoppe agenten, og åbn et vindue. Nu sker der ingenting.

## To ML-modeller: lineær regression og beslutningstræ

Prototypen har to simple ML-modeller, der løser hver sin slags opgave:

| | Lineær regression | Beslutningstræ |
|---|---|---|
| Forudsiger | et **tal**: den anbefalede temperatur | en **kategori**: handlingen `heat`, `cool`, `maintain` eller `off` |
| Fil | `app/ml_model.py` | `app/tree_model.py` |
| Input | rumtemperatur, udetemperatur, vejrudsigt, klokken | temperaturforskel, udetemperatur, ændring i vejrudsigt, klokken, optaget, vindue åbent |
| Styrke | giver en glidende, præcis værdi | let at forklare: en række ja/nej-spørgsmål |

**Beslutningstræet** er trænet på syntetiske "historiske beslutninger" fra en driftsleder, der
sparer strøm. Det har selv lært regler som:

- **Vindue åbent → sluk varme/køling** (handlingen `off`), så der ikke bruges strøm på at
  varme eller køle for et åbent vindue.
- Ledigt værelse om natten, og ikke for koldt → sluk.

Den regelbaserede styring har også fået reglen "vindue åbent → sluk", så de to kan sammenlignes.
Det gælder, når man kalder API'et med `window_open`. I hotel-simuleringen er det agenten, der
håndterer vinduerne (se ovenfor).

**I dashboardet:**
- Vælg under **Styring**, om det er de *regelbaserede* regler eller *beslutningstræet*, der
  bestemmer handlingerne. Den lineære regression bestemmer altid måltemperaturen.
- Klik på et værelse. Under **Modellernes forslag** står, hvad hver model foreslår lige nu, og hvilke
  ja/nej-spørgsmål træet har stillet for at nå frem til sin beslutning.
- **Om modellerne** viser træets nøjagtighed, hvor meget hver oplysning betyder for det, og hele træet.
- **Energi (simuleret)** viser det samlede energiforbrug. Nulstil og kør samme forløb med hver model
  for at sammenligne.

Begge modeller er prototyper trænet på syntetiske data og er ikke produktionsklare AI-modeller.

## Alarmer på mail

Hver gang der opstår en **ny** alarm, kan prototypen sende en mail. Den samme alarm sendes
ikke igen, før den er kvitteret, og der sendes højst 10 mails pr. minut.
Uden opsætning kører alt som normalt, og alarmerne vises kun i dashboardet.

**Opsætning med Gmail (anbefalet):**

1. Slå *2-trinsbekræftelse* til på Gmail-kontoen, der skal sende mailen.
2. Lav en app-adgangskode på <https://myaccount.google.com/apppasswords> (navn fx "Hotel-prototype").
   Du får en kode på 16 bogstaver. Mellemrummene må gerne stå med.
3. Kør `python3 start.py` én gang. Så opretter den filen `.env` i projektmappen.
4. Åbn `.env` i VS Code og udfyld felterne, fx:

```
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=din.konto@gmail.com
SMTP_PASSWORD=abcd efgh ijkl mnop
ALERT_EMAIL_FROM=din.konto@gmail.com
ALERT_EMAIL_TO=modtager@stud.ek.dk
```

5. Gem filen, stop prototypen (Ctrl + C) og start den igen med `python3 start.py`.
   `.env` læses kun ved opstart.
6. Tryk **Send testmail** i alarmpanelet for at tjekke, at det virker.
7. Prøv en rigtig alarm: klik på et værelse og vælg fx **Sensorfejl**, og tryk **Ét skridt**.

`.env` indeholder din adgangskode og bliver **aldrig** lagt på GitHub (den står i `.gitignore`).
Port 465 (SSL) virker også, fx `SMTP_PORT=465`.

**Hvis testmailen fejler**, står fejlen og et råd i alarmpanelet:

- *Login afvist* – brug app-adgangskoden, ikke din normale adgangskode, og tjek `SMTP_USER`.
- *Microsoft 365 har slået SMTP-login fra* – skolemails (`smtp.office365.com`) tillader ofte ikke
  login fra programmer. Brug Gmail som afsender i stedet. Skolemailen kan sagtens være modtager.
- *Kunne ikke forbinde* – tjek `SMTP_HOST`, `SMTP_PORT` og at netværket ikke blokerer port 587.

## Værelser og fiktive data

Værelsesnumrene står i `data/rooms.json`. Hvert værelse får en fiktiv, men fast profil ud fra
sit nummer: etage, verdenshjørne (sol), isolering, start-temperatur (20 °C ±1,5 °C) og om det er
optaget. Alle værelser har standardtemperaturen 20 °C. Samme nummer giver altid samme data.

Simuleringen (`app/hotel.py`) bruger simpel fysik: varmetab til udeluften, sol gennem vinduerne
og anlæggets varme/køling (højst 0,4 °C pr. 10 min). Udetemperaturen følger et døgnforløb.

## Hvad systemet gør (pr. værelse)

For hvert værelse tager systemet imod rumtemperatur, udetemperatur, vejrudsigt, tidspunkt,
belægning og ønsket komforttemperatur og returnerer:

- en **anbefalet temperatur**
- en **handling**: `heat`, `cool`, `maintain`, `off` (slukket, fx ved åbent vindue) eller `manual_review`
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
  ml_model.py        Del 3: ML-prototype (lineær regression: anbefalet temperatur)
  tree_model.py      Del 3: ML-prototype (beslutningstræ: handling, fx sluk ved åbent vindue)
  simulator.py       Simuleret gradvis regulering
  service.py         Samler de tre dele til én anbefaling
  hotel.py           Applikationslag + simulering af hele hotellet: vinduer, fysik, scenarier, alarmer
  room_settings.py   Systemcenterets indstillinger: validering og hvordan de bruges i styringen
  agent.py           Agenten: vinduer (R1-R6), svingninger (R7) og "Kræver tekniker" (R8), simuleret
  main.py            FastAPI: API-endpoints, dashboard, API-nøgle og audit af kald
  domain/            Domænelaget (DDD): ingen web, mail eller filer
    value_objects.py   Temperature, Setpoint (17–23 °C), RoomNumber – uforanderlige
    room.py            Entiteten Room (værelse)
    alert.py           Entiteten Alert (alarm / sag) og reglen for alvorlighed
    events.py          Domæne-events (AlertRaised, TechnicianCaseOpened, AlertAcknowledged) + event-bus
    repository.py      Grænsefladen RoomRepository
  infrastructure/    Infrastrukturlaget: teknik, som domænet ikke kender
    email_notifier.py  Sender mail ved nye alarmer (opsætning i .env)
    log.py             Driftslog af anbefalinger, anomalier og handlinger
    audit.py           Audit-log i JSON (logs/audit.jsonl)
    room_repository.py Værelser i hukommelsen, indlæst fra data/rooms.json
    event_handlers.py  Forbinder domæne-events med mail og audit-log
    security.py        API-nøgle og sikkerheds-headere
static/              Dashboardet (HTML, CSS, JavaScript – ingen build-trin)
  auth.js            Sender API-nøglen med på kald, der ændrer noget
  system-center.js   Systemcenteret og højrekliksmenuen (adskilt fra app.js)
  system-center.css  Systemcenterets layout (fylder hele skærmen på små skærme)
data/rooms.json      Hotellets værelsesnumre
start.py             Starter det hele med én kommando
tests/               pytest-tests (inkl. test_domain.py, test_architecture.py, test_security.py)
.github/             CI-workflow (GitHub Actions) og Dependabot
pyproject.toml       Opsætning af pytest, ruff og Bandit
requirements.txt     Pakker til lokal kørsel (bruges af start.py)
requirements-lock.txt  Låste versioner til CI og Docker (tjekkes af pip-audit)
requirements-dev.txt   Værktøjer til CI (ruff, Bandit, pip-audit)
Dockerfile           Valgfri: pakker prototypen til en server (kører ikke som root)
```

## Arkitektur (DDD)

Prototypen følger udvalgte principper fra Domain-Driven Design. Det er en lagdelt
prototype, ikke en fuld DDD-implementering.

| Princip | Hvor i koden |
|---|---|
| **Bounded contexts** (adskilte ansvarsområder) | Styring (`control.py`), anomalier (`anomaly.py`), ML (`ml_model.py`, `tree_model.py`), agent (`agent.py`), værelsesindstillinger (`room_settings.py`), notifikation (`infrastructure/email_notifier.py`) |
| **Ubiquitous language** (fælles sprog) | heat/cool/maintain/off/manual_review, "Kræver tekniker", Optaget/Klargøring/Standby og R1–R8 bruges ens i kode, API, dashboard og README |
| **Entiteter** (har identitet) | `Room` (nummer) og `Alert` (id) i `app/domain/` |
| **Value objects** (uforanderlige, validerer sig selv) | `Temperature`, `Setpoint`, `RoomNumber` i `app/domain/value_objects.py`; `ControlDecision` i `control.py` |
| **Domæne-events** | `AlertRaised`, `TechnicianCaseOpened`, `AlertAcknowledged` i `app/domain/events.py`. Hotellet udgiver dem; mail og audit-log lytter (`infrastructure/event_handlers.py`) |
| **Repository** | Grænsefladen `RoomRepository` i domænet, implementeret af `InMemoryRoomRepository` i infrastrukturen |
| **Domæne adskilt fra infrastruktur** | `app/domain/` + domænereglerne importerer aldrig FastAPI, SMTP eller infrastruktur. `tests/test_architecture.py` fejler, hvis det sker |
| **Applikationslag** | `service.py` (én anbefaling) og `hotel.py` (koordinerer værelser, alarmer og agent) |

Lagene afhænger kun indad: `main.py` (API) → `hotel.py`/`service.py` (applikation) → domænet.
Infrastrukturen kobles på via events og repository, så fx mail kan skiftes ud uden at ændre domænet.

Kendte begrænsninger (prototype): `Room` bærer også simuleringens "rigtige" temperatur, fordi
værelserne er simulerede, og `hotel.py` indeholder både applikationslogik og simuleret fysik.
Der er ingen database: tilstanden ligger i hukommelsen.

## Sikkerhed og DevSecOps

| Praksis | Hvordan |
|---|---|
| **CI** | `.github/workflows/ci.yml` kører ved hvert push og hver PR: pytest, ruff (kodekvalitet), Bandit (statisk sikkerhedsanalyse) og pip-audit (kendte sårbarheder i afhængigheder) |
| **Automatiske tests** | Over 190 pytest-tests, inkl. sikkerhed (`test_security.py`), domæne (`test_domain.py`) og arkitektur (`test_architecture.py`) |
| **Afhængigheder** | Låste versioner i `requirements-lock.txt`; Dependabot (`.github/dependabot.yml`) laver PR'er med opdateringer og sikkerhedsrettelser |
| **Inputvalidering** | Pydantic med min/max, NaN/uendelig afvises, value objects validerer temperatur og værelsesnummer, ugyldigt input giver 422 |
| **Adgangskontrol** | Endpoints, der ændrer noget (POST under `/api/...`), kræver headeren `X-API-Key`. Nøglen sammenlignes i konstant tid. Læse-endpoints, `/health`, `/docs` og de to beregnings-endpoints er åbne |
| **Hemmeligheder** | API-nøgle og SMTP-adgangskode ligger kun i `.env`, som er i `.gitignore`. `.env.example` er tom. Nøglen skrives aldrig i logs |
| **Logning og audit** | Driftslog i konsollen + audit-log i JSON (`logs/audit.jsonl`): alarmer, tekniker-sager, kvitteringer og alle ændrende API-kald med statuskode og om nøglen var gyldig |
| **Sikkerheds-headere** | `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Cross-Origin-Opener-Policy` på alle svar |
| **Mindste rettigheder** | Serveren lytter kun på 127.0.0.1 (`start.py`); CI-workflowet må kun læse koden; Docker-containeren kører som en almindelig bruger |
| **Sikker drift (safe by design)** | Systemet udfører aldrig selv risikable handlinger: ved mistanke om fejl låses værelset (`manual_review`), og der oprettes en sag. Mails begrænses pr. minut |

**API-nøglen lokalt.** `python3 start.py` laver en tilfældig `API_KEY` i `.env`. Når dashboardet
åbnes på samme maskine (http://127.0.0.1:8000), får siden nøglen automatisk, så alt virker som før.
Åbnes det fra en anden maskine, beder dashboardet om nøglen. Nøglen gives kun til sider, der er
åbnet via 127.0.0.1/localhost, så en fremmed hjemmeside ikke kan hente den (DNS rebinding).
I Swagger (`/docs`) trykker du **Authorize** og indsætter nøglen fra `.env`. Med curl:

```bash
curl -X POST http://127.0.0.1:8000/api/simulation/stop -H "X-API-Key: <nøglen fra .env>"
```

Er `API_KEY` tom (fx ved `uvicorn` uden `start.py`), er kontrollen slået fra, og loggen skriver en
advarsel. Det er kun beregnet til lokal udvikling.

**Kør tjekkene lokalt** (som i CI):

```bash
pip install -r requirements-dev.txt
pytest
ruff check app tests start.py
bandit -c pyproject.toml -r app start.py
pip-audit -r requirements-lock.txt
```

**Docker (valgfrit).** Kun hvis prototypen skal på en server. Containeren nægter at starte uden
`API_KEY` (`REQUIRE_API_KEY=1`):

```bash
docker build -t hotel-temp .
docker run -p 8000:8000 -e API_KEY=<lang-tilfældig-nøgle> hotel-temp
```

Ikke med i prototypen: brugerlogin med roller, HTTPS (sker normalt i en reverse proxy foran),
database og central logopsamling.

## Flow

0. **Agenten** (i simuleringen) kører først og kan sætte A/C på pause, hvis vinduet er åbent.
1. **Anomalidetektion** køres først. Ved mistanke om sensorfejl eller defekt anlæg
   returneres `manual_review`, og setpointet ændres ikke (ingen risikable automatiske handlinger).
2. **ML-modellen** foreslår en anbefalet temperatur: målet (20 °C + gæstens valg) ± højst 1,5 °C
   (fx lidt køligere om natten, og lidt lavere hvis det bliver varmere udenfor). Resultatet holdes
   altid inden for 17–23 °C.
3. **Den regelbaserede styring** vælger `heat`, `cool` eller `maintain` ud fra den anbefalede
   temperatur, tolerancen og vejrudsigten.
4. Ændringen **begrænses til 2 °C pr. step**, og reguleringen simuleres gradvist.

## Antagelser

- Standardtemperaturen er 20 °C, med en tolerance på ±1 °C (±2 °C hvis værelset er tomt i API'et).
- Gæsten må justere ±3 °C (17–23 °C). Automatikken sætter aldrig mål uden for 17–23 °C; kun teknikeren
  kan gå uden for grænsen via systemcenteret.
- Efter check-out flyttes målet højst 0,5 °C i timen mod 20 °C (klargøring).
- En ændring på mere end 2 °C pr. step betragtes som usikker.
- API'et accepterer en ønsket temperatur mellem 16 og 26 °C, men anbefaler altid 17–23 °C.
- Indendørs målinger under 5 °C eller over 45 °C antages at være sensorfejl.
- Under 16 °C er "meget koldt" (under automatikkens grænse, så en gæst, der har valgt 17 °C, ikke
  giver falske alarmer), over 27 °C er "meget varmt".
- Et spring på mere end 3 °C mellem to målinger antages at være en sensorfejl.
- Hvis anlægget har kørt i 30 min, og temperaturen har ændret sig mindre end 0,2 °C,
  er der mistanke om fejl.
- En ændring i udetemperaturen på mindst 3 °C i vejrudsigten regnes som "markant".
- Vejrudsigten er valgfri. Mangler den, bruges kun aktuel udetemperatur, og confidence sænkes.

> **ML-modellen er en prototype og ikke en produktionsklar AI-model.** Den trænes ved opstart
> på 500 syntetiske datapunkter, fordi der ikke findes rigtige historiske data.

## Manuel installation (hvis du ikke vil bruge start.py)

```bash
python3 -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

- Dashboard: http://127.0.0.1:8000
- Swagger-dokumentation: http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/health

## Test

Tryk **✓ Kør tests** i dashboardet, eller kør i terminalen (med `.venv` aktiveret):

```bash
pytest
```

Testene dækker normalt, meget varmt og meget koldt værelse, ekstreme/ugyldige målinger,
manglende data, varmere og koldere vejr, statuskoder for alle endpoints og at ingen
ændring overskrider sikkerhedsgrænsen. Desuden testes hotel-simuleringen: fiktive data,
scenarier, alarmer, kvittering og værelseslisten. `tests/test_agent.py` tester agentens regler:
A/C slukkes ved åbent vindue, ingen unødig handling, genoptagelse efter forsinkelse, hysterese,
manuel kontrol ved sensorfejl, at alarmer ikke overskrives, logning og start/stop, samt R7:
løst med hysterese, løst efter genstart, eskalering til manuel kontrol, cooldown, de forudsætninger,
der forhindrer en genstart, og at 24 simulerede timer uden scenarier ikke giver falske svingningsalarmer.
`tests/test_guests.py` tester standardtemperaturen på 20 °C, gæstens termostat (±3 °C, kun når
værelset er optaget), klargøring efter check-out (højst 0,5 °C i timen, ca. 6 timer fra 23 °C),
standby mod 20 °C, at ML, regler og træ aldrig anbefaler uden for 17–23 °C (også med gæstens valg),
regel R8 (sag, mail og hændelseslog), at et værelse, der varmes hurtigt op, ikke giver en sag, at
sensorfejl giver én sag og én mail, afslutning af en sag og tilfældige gæster til/fra.
`tests/test_system_center.py` tester validering af indstillingerne, visning af værelsets tilstand,
API'et, agentens reaktion, når vinduet åbnes under køling, værelsesskemaet (ventiler, spjæld,
badeværelse og gulvvarme) og at et roligt døgn ikke giver falske alarmer. `tests/test_context_menu.py` tjekker
højrekliksmenuen og åbner systemcenteret i en rigtig browser (springes over, hvis Playwright og
Chrome/Chromium ikke er installeret).

## Dashboard-API

| Metode | Endpoint | Beskrivelse |
|---|---|---|
| GET | `/api/state` | Overblik: tid, vejr, alle værelser og alarmer |
| GET | `/api/rooms/{nummer}` | Ét værelse med temperaturhistorik |
| POST | `/api/simulation/start` / `stop` / `step` / `reset` | Styr simuleringen |
| POST | `/api/rooms/{nummer}/scenario` | Start et scenarie på et værelse |
| POST | `/api/rooms/{nummer}/scenario/stop` | Stop et scenarie før tid |
| GET | `/api/rooms/{nummer}/settings` | Værelsets indstillinger og de tilladte grænser |
| POST | `/api/rooms/{nummer}/settings` | Gem indstillinger (kun de felter du sender). Ugyldige værdier giver 422 med danske fejl |
| POST | `/api/rooms/{nummer}/window` | Åbn/luk vinduet: `{"open": true}` |
| POST | `/api/rooms/{nummer}/window-sensor` | Simulér fejl på vinduessensoren: `{"fault": true}` |
| POST | `/api/agent/start` / `stop` | Start eller stop agenten |
| POST | `/api/agent/settings` | `{"resume_delay_minutes": 30, "random_windows": true, "random_guests": true}` |
| GET | `/api/agent/events?room=104` | Agentens hændelseslog (evt. for ét værelse) |
| POST | `/api/rooms/{nummer}/occupancy` | Sæt værelset optaget/ledigt (svarer til check-in/check-out) |
| POST | `/api/rooms/{nummer}/check-in` | Ny gæst: værelset bliver Optaget med 20 °C |
| POST | `/api/rooms/{nummer}/check-out` | Check-out: gæstens valg nulstilles, og værelset går i Klargøring |
| POST | `/api/rooms/{nummer}/thermostat` | Gæstens termostat: `{"setpoint": 22.5}` (17–23 °C, trin 0,5). 422 uden for området eller i et tomt værelse |
| GET | `/api/technician/cases` | Åbne sager "Kræver tekniker" |
| POST | `/api/rooms/{nummer}/technician/resolve` | Afslut sagen: kvittér værelsets alarmer og genoptag styringen |
| POST | `/api/simulation/model` | Vælg regler eller beslutningstræ |
| GET | `/api/models` | Info om modellerne og hele beslutningstræet |
| POST | `/api/weather` | Start hedebølge eller kuldeperiode |
| POST | `/api/alerts/{id}/acknowledge` | Kvittér for en alarm |
| GET | `/api/email/status` | Er mail sat op, og hvor mange er sendt |
| POST | `/api/email/test` | Send en testmail |
| POST | `/api/tests/run` | Kør de automatiske tests |

Alle `POST`-kald i tabellen kræver headeren `X-API-Key`, når der er sat en API-nøgle
(se [Sikkerhed og DevSecOps](#sikkerhed-og-devsecops)).

## Eksempler på API-kald (enkelt værelse)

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
| `hvac_mode` | `heat`/`cool` | nej | Hvad anlægget gør lige nu |
| `window_open` | bool | nej (false) | Er vinduet åbent? |
| `decision_model` | `rules`/`decision_tree` | nej (`rules`) | Hvilken model vælger handlingen |
