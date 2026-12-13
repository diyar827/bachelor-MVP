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
  *tilfældige vinduer* til/fra. Banneret øverst viser agentens seneste handling.
- **Højreklik på et værelse** – åbn **systemcenteret** (se nedenfor).
- **Klik på et værelse** – se graf for de seneste 12 timer, vindues-, A/C- og agentstatus, agentens
  seneste handling med forklaring, og knapperne **Åbn/Luk vinduet** og **Simulér sensorfejl (vindue)**.
  Du kan også starte scenarierne *Sensorfejl*, *Anlæg virker ikke*, *Varme sidder fast på fuld*,
  *Temperaturen svinger* og *Temperaturen svinger (genstart hjælper ikke)*.
- **Kræver tekniker** (rødt felt øverst) – alt, systemet ikke selv kan løse, med årsag, hvad der er
  forsøgt, og et konkret forslag. Klik for at se værelset. Se [Hændelseslog](#hændelseslog-og-kræver-tekniker).
- **Hændelseslog** – én fælles log for hele prototypen, med filtre, antal pr. kategori og CSV-eksport.
- **Alarmer** – nye anomalier dukker op her. Et værelse i "manuel kontrol" får slukket anlægget,
  indtil du trykker **Kvittér** på dets alarmer. Systemet gør aldrig selv noget risikabelt.
- **✓ Kør tests** – kører alle automatiske tests og viser resultatet.

### Forslag til demo

1. Tryk **Start simulering**. Værelserne holder sig omkring deres komforttemperatur.
2. Klik på et værelse og tryk **Åbn vinduet**. I næste skridt slukker agenten selv A/C (lilla felt),
   og hændelsen står i hændelsesloggen. Tryk **Luk vinduet**: agenten venter 30 min (simuleret)
   og genoptager så styringen med en ny anbefaling.
3. Vælg **Sensorfejl** på et andet værelse. Målingen springer 9 °C, og værelset går straks i
   manuel kontrol.
4. Tryk **Kvittér** på alarmerne, og værelset overgår til automatisk styring igen.
5. Start en **Hedebølge** i sommer-tilstand og se værelserne begynde at køle.
6. Skift **Styring** til *Beslutningstræ (ML)*, klik på et værelse og se træets beslutningssti.
7. Lad simuleringen køre med *Tilfældige vinduer* slået til, og vælg filteret *Agenthandlinger*.
8. Vælg **Temperaturen svinger** på et værelse. Temperaturen pendler op og ned, mens anlægget kører.
   Efter ca. 30 min (simuleret) opdager agenten svingningerne og følger regel R7: først hæver den
   hysteresen midlertidigt (*afhjælper*), og når det ikke hjælper, genstarter den anlægget
   (10 min slukket) og verificerer bagefter, at svingningerne er væk ("genstart virkede"). Vælg
   derefter **Temperaturen svinger (genstart hjælper ikke)** på et andet værelse: her ender
   forløbet i manuel kontrol med den kritiske alarm *"Svingninger fortsætter efter genstart –
   kontakt tekniker"*. Følg trinene i agentens hændelseslog (regel R7). **Genstarten er
   simuleret** og er ikke forbundet til et rigtigt anlæg.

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
| Ønsket temperatur, varme- og køle-setpoint, komfort min/maks | 16–28 °C | 0,5 °C |
| Standby varme | 12–20 °C | 0,5 °C |
| Standby køling | 24–32 °C | 0,5 °C |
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

- ML-anbefalingen holdes inden for komfortområdet. Hysteresen bruges som tolerance.
- Setpunktsstilleren lægges oven i, men aldrig forbi varme- og kølesetpunktet.
- Gulvvarmen i badeværelset tænder under setpunkt − hysterese/2 og slukker over
  setpunkt + hysterese/2. Badeværelset påvirkes også af værelsets temperatur.
- Kommer temperaturen under varme-setpoint minus hysterese, varmes der. Over køle-setpoint plus
  hysterese køles der.
- Et **ledigt** værelse med standby slået til holdes kun mellem standby-temperaturerne.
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

## Hændelseslog og "Kræver tekniker"

Alt, hvad der sker i prototypen, skrives til én fælles hændelseslog (`app/events.py`). Hver
hændelse er skrevet i hele sætninger med **hvad** der skete, **årsag** og **resultat**, fx:

> Værelse 312 varmes op: 19,4 °C er under anbefalet 21,5 °C (regelbaseret styring).

Hver hændelse har: id, simuleret tid, værelse (`-` = hele hotellet), etage, kategori, alvorlighed,
hændelse, årsag, resultat, kilde og evt. regel. Python-loggeren skriver stadig, men ud fra den
samme hændelse. Loggen holder de nyeste 5.000 hændelser i hukommelsen.

| Kategori | Hvad logges |
|---|---|
| `styring` | Start af opvarmning/nedkøling, hold og sluk, **kun når handlingen skifter** (med rumtemperatur, anbefalet temperatur og model) |
| `agent` | Reglerne R1–R7 med regel og verificeret resultat |
| `alarm` | Alarm oprettet (type og alvorlighed) og kvitteret (af hvem og hvornår) |
| `tekniker` | En sag er løst (kvittering eller "Markér som håndteret") |
| `vindue` / `sensor` | Vindue åbnet/lukket (tilfældigt eller manuelt), vinduessensor i fejl/repareret |
| `scenarie` / `vejr` | Start, slut og manuelt stop |
| `indstillinger` | Ændringer i systemcenteret: hvilke felter, fra og til (også agentens midlertidige hysterese) |
| `mail` | Mail sendt, fejlet eller sprunget over |
| `system` | Nulstilling, modelskift, simulering startet/pauset, agent startet/stoppet |

**Alvorlighed:** `info`, `handling`, `advarsel` og `kræver_tekniker`.
**Kilde:** regelbaseret styring, beslutningstræ, agent (regel Rx), tekniker, simulering eller system.

### Kræver tekniker

Alvorligheden `kræver_tekniker` bruges, når systemet **ikke** selv kan løse problemet:

- værelset går i manuel kontrol (`manual_review`, fx sensorfejl eller ingen reaktion),
- vinduessensoren er ugyldig (R4),
- en agenthandling kunne ikke verificeres (resultat "FEJL: …"),
- agenten giver op (R7: svingningerne fortsætter efter genstart eller under cooldown).

Hver sag har en årsag, hvad systemet allerede har forsøgt, et konkret forslag (fx *"Kontrollér
vinduessensoren i værelse 214"*) og status **åben/løst**. Samme problem på samme værelse giver kun
én åben sag. Sagen løses, når teknikeren kvitterer for alle værelsets alarmer, eller med knappen
**Markér som håndteret**. Løsningen logges som en `tekniker`-hændelse. "Markér som håndteret" ændrer
ikke værelsets tilstand: en manuel kontrol ophæves stadig kun ved at kvittere for alarmerne.

### Filtre

I dashboardet kan du filtrere på kategori, alvorlighed, etage, værelsesnummer og fritekst, og vælge
**Kun åbne sager**. Hurtigknapperne er *Alle*, *Kun fejl og advarsler*, *Kun kræver tekniker*,
*Kun styring* og *Kun agent*. Antal pr. kategori vises som knapper (klik for at filtrere). Filtrene
huskes, når siden opdaterer (også ved genindlæsning). Værelsespanelet viser hele værelsets historik
fra den fælles log med de samme filtre. **Download CSV** henter de filtrerede hændelser.

### Afprøv det

1. Start dashboardet og tryk **Ét skridt** et par gange.
2. Klik på et værelse, og vælg **Simulér sensorfejl (vindue)** (eller scenariet *Sensorfejl*).
3. Tryk **Ét skridt**. Sagen dukker op under **Kræver tekniker** med forslag til teknikeren.
4. Tryk **Kvittér** på værelsets alarm (eller **Markér som håndteret**). Sagen forsvinder, og
   løsningen ses i hændelsesloggen under kategorien *Tekniker*.
5. Vælg **Kun styring** for at se varme/køl-skiftene, eller søg fx på `R4`.

Et døgn med normal drift (404 værelser, tilfældige vinduer, vinter) giver omkring 1.900 hændelser,
dvs. under 5 pr. værelse. Testen i `tests/test_events.py` sikrer, at det holder sig under 10.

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

**Opsætning:**

1. Kør `python3 start.py` én gang. Så opretter den filen `.env` i projektmappen.
2. Åbn `.env` i VS Code og udfyld felterne, fx:

```
SMTP_HOST=smtp.office365.com
SMTP_PORT=587
SMTP_USER=din-afsender@stud.ek.dk
SMTP_PASSWORD=din-adgangskode
ALERT_EMAIL_FROM=din-afsender@stud.ek.dk
ALERT_EMAIL_TO=modtager@stud.ek.dk
```

3. Gem filen, stop prototypen (Ctrl + C) og start den igen med `python3 start.py`.
4. Tryk **Send testmail** i alarmpanelet for at tjekke, at det virker.

`.env` indeholder din adgangskode og bliver **aldrig** lagt på GitHub (den står i `.gitignore`).

**Hvis testmailen fejler:** Skolemails ligger typisk hos Microsoft 365. Mange skoler har slået
afsendelse med almindelig adgangskode (SMTP AUTH) fra, og Microsoft slår det som standard fra
fra slutningen af 2026. Kræver kontoen to-faktor-login, skal man bruge en *app-adgangskode*.
Virker det ikke, kan man bruge en anden mailkonto som afsender, fx Gmail med en app-adgangskode
(`SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`).

## Værelser og fiktive data

Værelsesnumrene står i `data/rooms.json`. Hvert værelse får en fiktiv, men fast profil ud fra
sit nummer: etage, verdenshjørne (sol), isolering, komforttemperatur (21–23 °C), start-temperatur
og om det er optaget. Samme nummer giver altid samme data.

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
  hotel.py           Simulering af hele hotellet: fiktive værelser, vinduer, fysik, scenarier, alarmer
  room_settings.py   Systemcenterets indstillinger: validering og hvordan de bruges i styringen
  agent.py           Agenten: overvåger vinduer og sætter A/C på pause (faste regler, simuleret)
  events.py          Den fælles hændelseslog: kategorier, alvorlighed, sager, filtre og CSV
  notifier.py        Sender mail ved nye alarmer (opsætning i .env)
  logging_config.py  Logning af anbefalinger, anomalier og handlinger
  main.py            FastAPI: API-endpoints og dashboard
static/              Dashboardet (HTML, CSS, JavaScript – ingen build-trin)
  system-center.js   Systemcenteret og højrekliksmenuen (adskilt fra app.js)
  system-center.css  Systemcenterets layout (fylder hele skærmen på små skærme)
data/rooms.json      Hotellets værelsesnumre
start.py             Starter det hele med én kommando
tests/               pytest-tests
```

## Flow

0. **Agenten** (i simuleringen) kører først og kan sætte A/C på pause, hvis vinduet er åbent.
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
`tests/test_system_center.py` tester validering af indstillingerne, visning af værelsets tilstand,
API'et, agentens reaktion, når vinduet åbnes under køling, værelsesskemaet (ventiler, spjæld,
badeværelse og gulvvarme) og at et roligt døgn ikke giver falske alarmer. `tests/test_context_menu.py` tjekker
højrekliksmenuen og åbner systemcenteret i en rigtig browser (springes over, hvis Playwright og
Chrome/Chromium ikke er installeret). `tests/test_events.py` tester den fælles hændelseslog: at hver
kategori logges, at et skift varme→køl logges én gang, kræver tekniker-sager ved manual_review, R4 og
fejlede handlinger og at de løses ved kvittering, alle filtre på `/api/events` (enkeltvis og
kombineret), CSV-eksporten og at 24 timers normal drift giver et rimeligt antal hændelser.

## Dashboard-API

| Metode | Endpoint | Beskrivelse |
|---|---|---|
| GET | `/api/state` | Overblik: tid, vejr, alle værelser og alarmer, de 20 nyeste hændelser og åbne tekniker-sager |
| GET | `/api/events` | Den fælles hændelseslog. Filtre: `kategori`, `alvorlighed` (begge kommasepareret), `vaerelse`, `etage`, `kun_aabne`, `fra`/`til` (simuleret tid, fx `2026-12-08T06:00`), `soeg`, `limit` |
| GET | `/api/events.csv` | De samme filtre som CSV (semikolon, åbner i Excel) |
| POST | `/api/events/{id}/resolve` | "Markér som håndteret": `{"af": "Kim", "note": "Sensor skiftet"}` |
| GET | `/api/rooms/{nummer}` | Ét værelse med temperaturhistorik |
| POST | `/api/simulation/start` / `stop` / `step` / `reset` | Styr simuleringen |
| POST | `/api/rooms/{nummer}/scenario` | Start et scenarie på et værelse |
| POST | `/api/rooms/{nummer}/scenario/stop` | Stop et scenarie før tid |
| GET | `/api/rooms/{nummer}/settings` | Værelsets indstillinger og de tilladte grænser |
| POST | `/api/rooms/{nummer}/settings` | Gem indstillinger (kun de felter du sender). Ugyldige værdier giver 422 med danske fejl |
| POST | `/api/rooms/{nummer}/window` | Åbn/luk vinduet: `{"open": true}` |
| POST | `/api/rooms/{nummer}/window-sensor` | Simulér fejl på vinduessensoren: `{"fault": true}` |
| POST | `/api/agent/start` / `stop` | Start eller stop agenten |
| POST | `/api/agent/settings` | `{"resume_delay_minutes": 30, "random_windows": true}` |
| GET | `/api/agent/events?room=104` | Agentens egen liste (bevaret; samme hændelser findes i `/api/events?kategori=agent`) |
| POST | `/api/rooms/{nummer}/occupancy` | Sæt værelset optaget/ledigt |
| POST | `/api/simulation/model` | Vælg regler eller beslutningstræ |
| GET | `/api/models` | Info om modellerne og hele beslutningstræet |
| POST | `/api/weather` | Start hedebølge eller kuldeperiode |
| POST | `/api/alerts/{id}/acknowledge?af=Kim` | Kvittér for en alarm (løser værelsets sager, når alle alarmer er kvitteret) |
| GET | `/api/email/status` | Er mail sat op, og hvor mange er sendt |
| POST | `/api/email/test` | Send en testmail |
| POST | `/api/tests/run` | Kør de automatiske tests |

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
