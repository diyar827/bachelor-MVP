// Systemcenter for ét værelse: højrekliksmenu + modal med faner.
// Holdt adskilt fra dashboardets øvrige visning (app.js). Bruger de samme API-endpoints.
// ALT ER SIMULERET: ændringer påvirker kun simuleringen, ikke et rigtigt anlæg.

(() => {
  const menu = document.getElementById("scMenu");
  const modal = document.getElementById("scModal");

  const TABS = [
    ["status", "Status"],
    ["climate", "Temperatur og klima"],
    ["fan", "Ventilation og fan"],
    ["comfort", "Komfort og standby"],
    ["log", "Alarmer og log"],
  ];
  const MODE = {
    heating: ["Varme", "heat"],
    cooling: ["Køling", "cool"],
    standby: ["Standby", "standby"],
    off: ["Slukket", "off"],
  };
  const WINDOW = { open: "Åbent", closed: "Lukket", fault: "Sensorfejl" };
  const FAN = [["auto", "Auto"], ["low", "Lav"], ["medium", "Medium"], ["high", "Høj"]];
  const VENT = [["auto", "Auto"], ["on", "Tændt"], ["off", "Slukket"]];
  const ANOMALY = {
    very_cold: "Meget koldt", very_hot: "Meget varmt", sensor_out_of_range: "Urealistisk måling",
    sudden_change: "Pludseligt spring", no_response: "Ingen reaktion",
    window_sensor_fault: "Vinduessensor fejl",
  };

  let roomNumber = null;
  let room = null;        // Seneste data fra /api/rooms/{n}
  let saved = null;       // Gemte indstillinger
  let draft = null;       // Indstillinger, mens brugeren redigerer
  let limits = null;
  let tab = "status";
  let timer = null;
  let message = null;     // { kind: "ok" | "error", text, errors }

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
  const deg = (v) => `${Number(v).toFixed(1)} °C`;
  const enc = encodeURIComponent;

  async function call(path, body) {
    const opts = body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    };
    const res = await fetch(path, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw Object.assign(new Error(res.status), { data });
    return data;
  }

  // --- Højrekliksmenu -------------------------------------------------------------

  function showMenu(number, x, y) {
    const r = (window.dashboardState?.rooms || []).find((x) => x.number === number);
    const windowOpen = r && r.window === "open";
    menu.innerHTML = `
      <div class="sc-menu-title">Værelse ${esc(number)}</div>
      <button role="menuitem" data-sc-action="open">⚙ Åbn systemcenter</button>
      <button role="menuitem" data-sc-action="select">Vis detaljer i sidepanelet</button>
      <button role="menuitem" data-sc-action="window">${windowOpen ? "Luk vinduet (simulér)" : "Åbn vinduet (simulér)"}</button>`;
    menu.dataset.room = number;
    menu.classList.remove("hidden");
    const w = menu.offsetWidth, h = menu.offsetHeight;
    menu.style.left = `${Math.min(x, window.innerWidth - w - 8)}px`;
    menu.style.top = `${Math.min(y, window.innerHeight - h - 8)}px`;
    menu.querySelector("button").focus();
  }

  function hideMenu() {
    menu.classList.add("hidden");
  }

  document.addEventListener("contextmenu", (e) => {
    const tile = e.target.closest("#floors [data-room]");
    if (!tile) return;
    e.preventDefault(); // Ingen browser-standardmenu
    showMenu(tile.dataset.room, e.clientX, e.clientY);
  });

  menu.addEventListener("click", async (e) => {
    const item = e.target.closest("[data-sc-action]");
    if (!item) return;
    const number = menu.dataset.room;
    hideMenu();
    if (item.dataset.scAction === "open") open(number);
    if (item.dataset.scAction === "select") window.dashboard?.select(number);
    if (item.dataset.scAction === "window") {
      const r = (window.dashboardState?.rooms || []).find((x) => x.number === number);
      await call(`/api/rooms/${enc(number)}/window`, { open: !(r && r.window === "open") });
      window.dashboard?.refresh();
    }
  });

  menu.addEventListener("keydown", (e) => {
    const items = [...menu.querySelectorAll("button")];
    const i = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); items[(i + 1) % items.length].focus(); }
    if (e.key === "ArrowUp") { e.preventDefault(); items[(i - 1 + items.length) % items.length].focus(); }
    if (e.key === "Escape") { hideMenu(); }
  });

  document.addEventListener("click", (e) => {
    if (!menu.contains(e.target)) hideMenu();
    const opener = e.target.closest("[data-open-system-center]");
    if (opener) open(opener.dataset.openSystemCenter);
  });

  // Tastatur på et værelse: S åbner systemcenteret, menu-tasten / Shift+F10 åbner menuen
  document.addEventListener("keydown", (e) => {
    const tile = e.target.closest && e.target.closest("#floors [data-room]");
    if (tile && (e.key === "s" || e.key === "S")) {
      e.preventDefault();
      open(tile.dataset.room);
    } else if (tile && (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10"))) {
      e.preventDefault();
      const rect = tile.getBoundingClientRect();
      showMenu(tile.dataset.room, rect.left + 10, rect.bottom);
    } else if (e.key === "Escape" && !modal.classList.contains("hidden")) {
      close();
    }
  });

  // --- Modal ----------------------------------------------------------------------

  async function open(number) {
    roomNumber = number;
    tab = "status";
    message = null;
    const info = await call(`/api/rooms/${enc(number)}/settings`);
    limits = info.limits;
    saved = info.settings;
    draft = { ...saved };
    await load();
    modal.classList.remove("hidden");
    document.body.classList.add("sc-open");
    clearInterval(timer);
    timer = setInterval(load, 1000);
    modal.querySelector(".sc-close")?.focus();
  }

  function close() {
    clearInterval(timer);
    modal.classList.add("hidden");
    document.body.classList.remove("sc-open");
    roomNumber = null;
  }

  async function load() {
    if (!roomNumber) return;
    try {
      room = await call(`/api/rooms/${enc(roomNumber)}`);
      // Tegn ikke om, mens brugeren skriver i et felt (så teksten ikke forsvinder)
      const a = document.activeElement;
      if (a && a.tagName === "INPUT" && modal.contains(a) && !modal.classList.contains("hidden")) return;
      render();
    } catch (err) {
      console.error(err);
    }
  }

  function dirty() {
    return JSON.stringify(draft) !== JSON.stringify(saved);
  }

  function render() {
    // Bevar fokus og markering i formularen, når vi tegner igen
    const active = document.activeElement;
    const activeId = active && modal.contains(active) ? active.id : null;
    const scrollTop = modal.querySelector(".sc-body")?.scrollTop || 0;

    const alarms = room.active_alerts || [];
    const [modeLabel, modeClass] = MODE[room.climate_mode] || MODE.off;
    modal.innerHTML = `
      <div class="sc-box">
        <header class="sc-head">
          <div>
            <h2 id="scTitle">Systemcenter · Værelse ${esc(room.number)}</h2>
            <p class="sc-sub">Etage ${esc(room.floor)} · ${room.occupied ? "Optaget (booket)" : "Ledigt"} ·
              vinduer mod ${esc(room.orientation)} <span class="sc-sim">Simuleret – ikke forbundet til et rigtigt anlæg</span></p>
          </div>
          <button class="sc-close" aria-label="Luk systemcenter">✕</button>
        </header>
        <div class="sc-strip">
          <div class="sc-big"><span>Rumtemperatur</span><strong>${deg(room.temperature)}</strong>
            <em class="comfort-${room.comfort}">${room.comfort === "inside" ? "I komfortområdet" : room.comfort === "under" ? "Under komfortområdet" : "Over komfortområdet"}</em></div>
          <div class="sc-pill mode-${modeClass}"><span>Klima</span><strong>${modeLabel}</strong></div>
          <div class="sc-pill win-${room.window}"><span>Vindue</span><strong>${WINDOW[room.window]}</strong></div>
          <div class="sc-pill ${alarms.length ? "alarm" : ""}"><span>Aktive alarmer</span><strong>${alarms.length}</strong></div>
          ${room.locked ? '<div class="sc-pill alarm"><span>Tilstand</span><strong>Manuel kontrol</strong></div>' : ""}
          ${room.agent_state !== "normal" ? '<div class="sc-pill paused"><span>Agent</span><strong>A/C på pause</strong></div>' : ""}
        </div>
        <nav class="sc-tabs" role="tablist">
          ${TABS.map(([id, label]) => `<button role="tab" id="sc-tab-${id}" aria-selected="${tab === id}" data-tab="${id}">${label}${id === "log" && alarms.length ? ` <b class="sc-badge">${alarms.length}</b>` : ""}</button>`).join("")}
        </nav>
        <div class="sc-body">${renderTab()}</div>
        <footer class="sc-foot">
          <div class="sc-msg ${message ? message.kind : ""}">${renderMessage()}</div>
          <div class="sc-actions">
            <button id="scReset" ${dirty() ? "" : "disabled"}>Fortryd</button>
            <button id="scSave" class="primary" ${dirty() ? "" : "disabled"}>Gem ændringer</button>
          </div>
        </footer>
      </div>`;
    bind();
    if (activeId && document.getElementById(activeId)) document.getElementById(activeId).focus();
    const body = modal.querySelector(".sc-body");
    if (body) body.scrollTop = scrollTop;
  }

  function renderMessage() {
    if (message && message.kind === "error") {
      return `<b>${esc(message.text)}</b><ul>${(message.errors || []).map((e) => `<li>${esc(e)}</li>`).join("")}</ul>`;
    }
    if (dirty()) return "Du har ændringer, der ikke er gemt.";
    if (message && message.kind === "ok") return `✓ ${esc(message.text)}`;
    return "Ændringer påvirker kun simuleringen.";
  }

  function renderTab() {
    if (tab === "status") return statusTab();
    if (tab === "climate") return climateTab();
    if (tab === "fan") return fanTab();
    if (tab === "comfort") return comfortTab();
    return logTab();
  }

  // --- Faner ----------------------------------------------------------------------

  function statusTab() {
    const d = room.devices;
    const last = room.agent_last;
    const alarms = room.active_alerts || [];
    return `
      ${alarms.length ? `<div class="sc-alarms">${alarms.map(alarmHtml).join("")}</div>` : ""}
      <div class="sc-grid">
        ${tile("Beregnet setpunkt", deg(room.recommended), "Fra ML-modellen, holdt inden for komfortområdet")}
        ${tile("Ønsket setpunkt", deg(saved.desired_setpoint), "Det, værelset er indstillet til")}
        ${tile("Vindue", WINDOW[room.window], room.window === "fault" ? "Sensoren melder ingen gyldig værdi" : "Fra vinduessensoren")}
        ${tile("A/C (køling)", d.cooling, saved.cooling_enabled ? `Køler over ${deg(saved.cooling_setpoint)}` : "Slået fra")}
        ${tile("Varme", d.heating, saved.heating_enabled ? `Varmer under ${deg(saved.heating_setpoint)}` : "Slået fra")}
        ${tile("Ventilation", d.ventilation, `Fan: ${esc(d.fan)}`)}
      </div>
      <h3>Seneste automatiske handling (agent)</h3>
      ${last ? `<div class="sc-agent ${esc(last.level)}">
          <p><b>${esc(last.event)}</b> · ${esc(last.time)} <span class="rule">${esc(last.rule)}</span></p>
          <p>${esc(last.decision)}</p><p class="muted">→ ${esc(last.result)}</p></div>`
        : '<p class="muted">Agenten har ikke handlet på dette værelse endnu.</p>'}
      <h3>Simulér vindue</h3>
      <div class="sc-row">
        <button data-sim="window">${room.window === "open" ? "Luk vinduet" : "Åbn vinduet"}</button>
        <button data-sim="sensor">${room.window === "fault" ? "Reparér vinduessensor" : "Simulér sensorfejl"}</button>
      </div>
      <p class="sc-help">Agenten reagerer selv i næste simuleringsskridt. Åbnes vinduet, mens A/C'en kører,
        sættes A/C på pause. Når vinduet lukkes, genoptages styringen efter
        ${window.dashboardState?.agent?.resume_delay_minutes ?? 30} min (kan ændres i topmenuen).</p>
      <h3>Temperaturskala</h3>
      ${scale(saved)}`;
  }

  function climateTab() {
    return `
      <p class="sc-help">Varme og køling styres automatisk. Her bestemmer du grænserne. Ændringer gemmes først, når du trykker <b>Gem ændringer</b>.</p>
      ${numberField("desired_setpoint", "Ønsket setpunkt", "setpoint", "Den temperatur værelset skal have. Skal ligge i komfortområdet.")}
      <div class="sc-group">
        ${toggle("heating_enabled", "Varme", "Tændt", "Slukket")}
        ${numberField("heating_setpoint", "Varmesetpunkt", "setpoint", "Kommer temperaturen under dette minus hysteresen, varmes der altid.", !draft.heating_enabled)}
      </div>
      <div class="sc-group">
        ${toggle("cooling_enabled", "Køling / A/C", "Tændt", "Slukket")}
        ${numberField("cooling_setpoint", "Kølesetpunkt", "setpoint", "Kommer temperaturen over dette plus hysteresen, køles der altid.", !draft.cooling_enabled)}
      </div>
      ${numberField("hysteresis", "Hysterese", "hysteresis", "Hvor langt temperaturen skal væk fra setpunktet, før anlægget skifter mellem varme, køling og at holde temperaturen. Større værdi = færre skift.")}
      ${scale(draft, true)}`;
  }

  function fanTab() {
    return `
      <h3>Fan speed</h3>
      <p class="sc-help">Hvor hurtigt ventilatoren blæser, når der varmes eller køles. Højere trin ændrer temperaturen hurtigere, men larmer og bruger mere strøm. <b>Auto</b> vælger selv ud fra, hvor langt der er til setpunktet.</p>
      ${segmented("fan_speed", FAN)}
      <p class="sc-now">I brug lige nu: <b>${esc(room.devices.fan)}</b></p>
      <h3>Ventilation (frisk luft)</h3>
      <p class="sc-help"><b>Auto</b> kører kun, når værelset er optaget. Ventilationen sættes på pause ved åbent vindue (agent) og ved manuel kontrol.</p>
      ${segmented("ventilation", VENT)}
      <p class="sc-now">Status lige nu: <b>${esc(room.devices.ventilation)}</b></p>`;
  }

  function comfortTab() {
    return `
      <h3>Komfortområde</h3>
      <p class="sc-help">Temperaturer i dette interval regnes som komfortable. Det beregnede setpunkt fra ML-modellen holdes altid her.</p>
      <div class="sc-two">
        ${numberField("comfort_min", "Komfort min", "setpoint", "Nederste komfortgrænse.")}
        ${numberField("comfort_max", "Komfort max", "setpoint", "Øverste komfortgrænse.")}
      </div>
      <h3>Standby (ledigt værelse)</h3>
      ${toggle("standby_enabled", "Standby når værelset er ledigt", "Aktiv", "Fra")}
      <p class="sc-help">I standby hviler anlægget og sparer strøm. Der varmes eller køles kun, hvis temperaturen kommer uden for standbygrænserne.</p>
      <div class="sc-two">
        ${numberField("standby_heating_setpoint", "Standby varme (laveste)", "standby_heating", "Varm op, hvis det bliver koldere end dette.", !draft.standby_enabled)}
        ${numberField("standby_cooling_setpoint", "Standby køl (højeste)", "standby_cooling", "Køl ned, hvis det bliver varmere end dette.", !draft.standby_enabled)}
      </div>
      ${scale(draft, true)}`;
  }

  function logTab() {
    const alarms = room.active_alerts || [];
    const events = room.agent_events || [];
    return `
      <h3>Aktive alarmer</h3>
      ${alarms.length ? alarms.map(alarmHtml).join("") : '<p class="muted">Ingen aktive alarmer.</p>'}
      <h3>Agentens hændelser for værelset</h3>
      ${events.length ? events.map((e) => `
        <div class="sc-event ${esc(e.level)}">
          <p><b>${esc(e.event)}</b> · ${esc(e.time)} <span class="rule">${esc(e.rule)}</span></p>
          <p>${esc(e.decision)}</p><p class="muted">→ ${esc(e.result)}</p>
        </div>`).join("") : '<p class="muted">Ingen hændelser endnu.</p>'}
      <h3>Seneste forklaring fra styringen</h3>
      <p class="sc-explain">${esc(room.explanation || "–")}</p>`;
  }

  // --- Små byggeklodser -------------------------------------------------------------

  function tile(label, value, hint) {
    return `<div class="sc-tile"><span>${label}</span><strong>${esc(value)}</strong><em>${esc(hint)}</em></div>`;
  }

  function alarmHtml(a) {
    return `<div class="sc-alarm ${esc(a.severity)}">
      <div><b>${esc(ANOMALY[a.type] || a.type)}</b> · ${esc(a.time)}<p>${esc(a.message)}</p></div>
      <button data-ack="${a.id}">Kvittér</button></div>`;
  }

  function numberField(key, label, limitKey, help, disabled = false) {
    const l = limits[limitKey];
    return `
      <div class="sc-field ${disabled ? "disabled" : ""}">
        <label for="sc-${key}">${label}</label>
        <div class="sc-stepper">
          <button type="button" data-step="${key}" data-dir="-1" aria-label="${label} ned" ${disabled ? "disabled" : ""}>−</button>
          <input id="sc-${key}" type="number" data-key="${key}" value="${draft[key]}"
                 min="${l.min}" max="${l.max}" step="${l.step}" ${disabled ? "disabled" : ""}>
          <span class="unit">°C</span>
          <button type="button" data-step="${key}" data-dir="1" aria-label="${label} op" ${disabled ? "disabled" : ""}>+</button>
        </div>
        <small>${help} (${l.min}–${l.max} °C, trin ${l.step})</small>
      </div>`;
  }

  function toggle(key, label, on, off) {
    return `
      <div class="sc-toggle">
        <span>${label}</span>
        <button type="button" id="sc-${key}" role="switch" aria-checked="${!!draft[key]}" data-toggle="${key}"
                class="${draft[key] ? "on" : ""}">${draft[key] ? on : off}</button>
      </div>`;
  }

  function segmented(key, options) {
    return `<div class="sc-seg" role="radiogroup">
      ${options.map(([value, label]) => `<button type="button" role="radio" id="sc-${key}-${value}"
        aria-checked="${draft[key] === value}" data-seg="${key}" data-value="${value}"
        class="${draft[key] === value ? "on" : ""}">${label}</button>`).join("")}
    </div>`;
  }

  // Temperaturskala: forholdet mellem standby, varmegrænse, komfortområde og kølegrænse
  function scale(s, preview = false) {
    const lo = 12, hi = 32, W = 640, H = 120, pad = 24;
    const x = (t) => pad + ((Math.min(hi, Math.max(lo, t)) - lo) / (hi - lo)) * (W - 2 * pad);
    const band = (a, b, cls) => `<rect class="${cls}" x="${x(a)}" y="44" width="${Math.max(0, x(b) - x(a))}" height="18" />`;
    // anchor: "end" = tekst til venstre for stregen, "start" = til højre (undgår overlap)
    const mark = (t, label, cls, row, anchor = "middle") => {
      const y = row === 0 ? 38 : 82;
      const tx = anchor === "end" ? x(t) - 3 : anchor === "start" ? x(t) + 3 : x(t);
      return `<line class="m ${cls}" x1="${x(t)}" x2="${x(t)}" y1="42" y2="66" />
        <text class="t ${cls}" x="${tx}" y="${y}" text-anchor="${anchor}">${label} ${t.toFixed(1)}°</text>`;
    };
    const ticks = [];
    for (let t = lo; t <= hi; t += 2) {
      ticks.push(`<text class="tick" x="${x(t)}" y="${H - 6}" text-anchor="middle">${t}°</text>`);
    }
    const now = room.temperature;
    return `
      <figure class="sc-scale">
        <svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Temperaturskala">
          ${band(lo, s.standby_heating_setpoint, "b-sheat")}
          ${band(s.standby_heating_setpoint, s.heating_setpoint, "b-heat")}
          ${band(s.heating_setpoint, s.comfort_min, "b-mid")}
          ${band(s.comfort_min, s.comfort_max, "b-comfort")}
          ${band(s.comfort_max, s.cooling_setpoint, "b-mid")}
          ${band(s.cooling_setpoint, s.standby_cooling_setpoint, "b-cool")}
          ${band(s.standby_cooling_setpoint, hi, "b-scool")}
          <rect class="b-hyst" x="${x(s.heating_setpoint - s.hysteresis)}" y="62" width="${x(s.heating_setpoint) - x(s.heating_setpoint - s.hysteresis)}" height="4" />
          <rect class="b-hyst" x="${x(s.cooling_setpoint)}" y="62" width="${x(s.cooling_setpoint + s.hysteresis) - x(s.cooling_setpoint)}" height="4" />
          ${mark(s.standby_heating_setpoint, "Standby", "standby", 1)}
          ${mark(s.heating_setpoint, "Varme", "heat", 0, "end")}
          ${mark(s.desired_setpoint, "Ønsket", "desired", 1)}
          ${mark(s.cooling_setpoint, "Køl", "cool", 0, "start")}
          ${mark(s.standby_cooling_setpoint, "Standby", "standby", 1)}
          <polygon class="now" points="${x(now) - 6},18 ${x(now) + 6},18 ${x(now)},30" />
          <text class="t now" x="${x(now)}" y="13" text-anchor="middle">Nu ${now.toFixed(1)}°</text>
          ${ticks.join("")}
        </svg>
        <figcaption>
          <span><i class="k b-heat"></i>Varme-zone</span><span><i class="k b-comfort"></i>Komfortområde</span>
          <span><i class="k b-cool"></i>Køle-zone</span><span><i class="k b-sheat"></i>Standby-grænser</span>
          <span><i class="k b-hyst"></i>Hysterese</span>
          ${preview && dirty() ? "<b>Viser dine ikke-gemte ændringer</b>" : ""}
        </figcaption>
      </figure>`;
  }

  // --- Hændelser i modalen -----------------------------------------------------------

  function setDraft(key, value) {
    draft[key] = value;
    message = null;
    render();
  }

  function bind() {
    modal.querySelector(".sc-close").onclick = close;
    modal.querySelectorAll("[data-tab]").forEach((b) => (b.onclick = () => { tab = b.dataset.tab; render(); }));
    modal.querySelectorAll("[data-toggle]").forEach((b) => (b.onclick = () => setDraft(b.dataset.toggle, !draft[b.dataset.toggle])));
    modal.querySelectorAll("[data-seg]").forEach((b) => (b.onclick = () => setDraft(b.dataset.seg, b.dataset.value)));
    modal.querySelectorAll("input[data-key]").forEach((input) => {
      input.onchange = () => {
        const v = parseFloat(input.value.replace(",", "."));
        if (!Number.isNaN(v)) setDraft(input.dataset.key, v);
      };
    });
    modal.querySelectorAll("[data-step]").forEach((b) => (b.onclick = () => {
      const input = document.getElementById(`sc-${b.dataset.step}`);
      const step = parseFloat(input.step);
      const v = Math.round((draft[b.dataset.step] + step * Number(b.dataset.dir)) * 10) / 10;
      setDraft(b.dataset.step, Math.min(parseFloat(input.max), Math.max(parseFloat(input.min), v)));
    }));
    modal.querySelectorAll("[data-sim]").forEach((b) => (b.onclick = async () => {
      const path = `/api/rooms/${enc(roomNumber)}`;
      if (b.dataset.sim === "window") await call(`${path}/window`, { open: room.window !== "open" });
      else await call(`${path}/window-sensor`, { fault: room.window !== "fault" });
      await load();
      window.dashboard?.refresh();
    }));
    modal.querySelectorAll("[data-ack]").forEach((b) => (b.onclick = async () => {
      await call(`/api/alerts/${b.dataset.ack}/acknowledge`, {});
      await load();
      window.dashboard?.refresh();
    }));
    const reset = document.getElementById("scReset");
    if (reset) reset.onclick = () => { draft = { ...saved }; message = null; render(); };
    const save = document.getElementById("scSave");
    if (save) save.onclick = saveSettings;
  }

  async function saveSettings() {
    try {
      const result = await call(`/api/rooms/${enc(roomNumber)}/settings`, draft);
      saved = result.settings;
      draft = { ...saved };
      message = { kind: "ok", text: result.message };
    } catch (err) {
      const detail = err.data?.detail;
      message = {
        kind: "error",
        text: detail?.message || "Indstillingerne blev ikke gemt.",
        errors: detail?.errors || (Array.isArray(detail) ? detail.map((d) => d.msg) : []),
      };
    }
    await load();
    window.dashboard?.refresh();
  }

  modal.addEventListener("click", (e) => {
    if (e.target === modal) close(); // Klik uden for boksen lukker
  });

  window.SystemCenter = { open, close };
})();
