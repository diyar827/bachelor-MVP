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
    const [modeLabel, modeClass] = modeInfo();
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
          ${room.agent_state !== "normal" ? `<div class="sc-pill paused"><span>Agent</span><strong>${{
            restart_mitigating: "Afhjælper svingninger",
            restarting: "Genstarter (simuleret)",
            restart_verifying: "Verificerer genstart",
          }[room.agent_state] || "A/C på pause"}</strong></div>` : ""}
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

  // "standby" dækker også "hold temperaturen". I et booket værelse kaldes det komfort.
  function modeInfo() {
    if (room.climate_mode === "standby" && room.room_status === "Komfort") return ["Komfort (holder)", "standby"];
    return MODE[room.climate_mode] || MODE.off;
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
      <section class="sc-panel" aria-label="Værelsesskema">
        <div class="sc-schematic-wrap">${schematic()}</div>
        <div class="sc-charts">
          ${modeChart("Temperaturregulering værelse", roomChartData())}
          ${modeChart("Temperaturregulering badeværelse", bathChartData())}
        </div>
        <div class="sc-bar">
          <div><span>Anlæg</span><strong>Simuleret (intet CTS)</strong></div>
          <div><span>Rum nr.</span><strong>${esc(room.number)}</strong></div>
          <div><span>Booking status</span><strong>${room.occupied ? "Booket" : "Ledig"}</strong></div>
          <div><span>Værelse status</span><strong>${esc(room.room_status)}</strong></div>
        </div>
      </section>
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
        ${window.dashboardState?.agent?.resume_delay_minutes ?? 30} min (kan ændres i topmenuen).</p>`;
  }

  // --- Værelsesskema (inspireret af et CTS-billede, men alt er simuleret) --------------

  function schematic() {
    const sc = room.schematic;
    const bath = sc.bathroom;
    const ventOpen = sc.supply_damper === "Åben";
    const fanOn = sc.fan_step > 0;
    const k = (v) => `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(1)} K`;
    const damper = (x, y, label) => `
      <g class="damper ${ventOpen ? "open" : "closed"}">
        <rect x="${x}" y="${y - 13}" width="60" height="26" rx="2" />
        <line x1="${x + 6}" y1="${ventOpen ? y - 10 : y}" x2="${x + 54}" y2="${ventOpen ? y + 10 : y}" />
        <circle cx="${x + 30}" cy="${y}" r="4" />
        <text x="${x + 30}" y="${y - 20}" text-anchor="middle">${label}: ${esc(sc.supply_damper)}</text>
      </g>`;
    const valve = (x, pct, cls) => `
      <g class="valve ${cls}">
        <line class="pipe" x1="${x - 6}" y1="22" x2="${x - 6}" y2="112" />
        <line class="pipe" x1="${x + 6}" y1="22" x2="${x + 6}" y2="112" />
        <polygon points="${x - 9},50 ${x + 9},50 ${x - 9},66 ${x + 9},66" />
        <circle class="m" cx="${x + 15}" cy="58" r="7" /><text class="mt" x="${x + 15}" y="61" text-anchor="middle">M</text>
        <text class="pct" x="${x}" y="16" text-anchor="middle">${pct} %</text>
      </g>`;
    const win = room.window; // open, closed, fault
    return `
      <svg class="sc-schematic" viewBox="0 0 640 410" role="img"
           aria-label="Værelsesskema: ventilation, ventiler, vindue og badeværelse">
        <rect class="room-bg" x="0" y="0" width="640" height="410" />
        <!-- Indblæsning (øverst) og udsugning -->
        <path class="duct" d="M18 50 H392 Q404 50 404 62 V120" />
        <path class="duct" d="M330 160 V104 Q330 96 322 96 H40" />
        <polygon class="arrow" points="20,96 42,86 42,106" />
        <polygon class="arrow" points="394,206 414,206 404,224" />
        ${damper(120, 50, "Indblæsning")}
        ${damper(120, 96, "Udsugning")}
        <!-- Ventilator + køle-/varmeflade -->
        <rect class="unit" x="372" y="120" width="190" height="64" rx="3" />
        <circle class="fan ${fanOn ? "on" : ""}" cx="404" cy="152" r="22" />
        <polygon class="fan-tri" points="390,142 418,142 404,166" />
        <rect class="coil cool" x="448" y="130" width="40" height="44" /><text class="coil-t" x="468" y="146" text-anchor="middle">−</text>
        <rect class="coil heat" x="508" y="130" width="40" height="44" /><text class="coil-t" x="528" y="146" text-anchor="middle">+</text>
        ${valve(468, sc.cooling_valve, "cool")}
        ${valve(528, sc.heating_valve, "heat")}
        <path class="duct thin" d="M404 184 V204" />
        <text class="lbl" x="300" y="138" text-anchor="end">Ventilator trin: ${sc.fan_step}</text>
        <text class="lbl" x="300" y="158" text-anchor="end">${sc.fan_percent} %</text>
        <text class="lbl" x="300" y="178" text-anchor="end">${esc(sc.fan_mode)}</text>
        <text class="lbl small" x="468" y="200" text-anchor="middle">Køl</text>
        <text class="lbl small" x="528" y="200" text-anchor="middle">Varme</text>
        <!-- Værelset -->
        <text class="magenta" x="345" y="252" text-anchor="middle">Setpunktsstiller: ${k(saved.setpoint_offset)}</text>
        <text class="magenta" x="345" y="274" text-anchor="middle">Kalkuleret setpunkt: ${Number(room.recommended).toFixed(1)} °C</text>
        <text class="lbl" x="345" y="296" text-anchor="middle">Aktuel temperatur: ${Number(room.temperature).toFixed(1)} °C</text>
        <rect class="thermostat" x="326" y="310" width="38" height="44" rx="4" />
        <text class="blue" x="345" y="380" text-anchor="middle">Setpunktsstiller +/-: ${Number(saved.setpoint_offset_range).toFixed(1)} K</text>
        <!-- Vindue -->
        <g class="window ${win}">
          <rect class="frame" x="530" y="250" width="80" height="80" />
          ${win === "open"
            ? '<polygon class="pane" points="534,254 606,262 606,322 534,326" /><line class="sash" x1="570" y1="258" x2="570" y2="324" />'
            : '<rect class="pane" x="534" y="254" width="72" height="72" /><line class="sash" x1="570" y1="254" x2="570" y2="326" /><line class="sash" x1="534" y1="290" x2="606" y2="290" />'}
          <text class="lbl" x="570" y="352" text-anchor="middle">Vindue: ${WINDOW[win]}</text>
        </g>
        <!-- Badeværelse -->
        <g class="bath">
          <rect class="bath-box" x="14" y="196" width="196" height="204" />
          <rect class="bath-wall" x="196" y="196" width="14" height="204" />
          <text class="lbl u" x="104" y="220" text-anchor="middle">Badeværelse</text>
          <text class="magenta small" x="104" y="244" text-anchor="middle">Kalkuleret setpunkt: ${Number(bath.setpoint).toFixed(1)} °C</text>
          <text class="lbl small" x="104" y="264" text-anchor="middle">Aktuel temperatur: ${Number(bath.temperature).toFixed(1)} °C</text>
          <text class="blue small" x="104" y="290" text-anchor="middle">Hysterese: ${Number(bath.hysteresis).toFixed(1)} °C</text>
          <text class="lbl small" x="104" y="326" text-anchor="middle">Gulvvarme: ${esc(bath.floor_heating)}</text>
          <g class="radiator ${bath.floor_heating_on ? "on" : ""}">
            ${Array.from({ length: 8 }, (_, i) => `<rect x="${58 + i * 12}" y="340" width="8" height="46" rx="4" />`).join("")}
          </g>
        </g>
      </svg>`;
  }

  // Klimamode-graf: varme- (rød) og kølelinjer (blå) med komfort- og standbyområde
  function roomChartData() {
    const s = saved;
    const standby = s.standby_enabled && !room.occupied;
    const MODE_TXT = { heating: "Varme mode", cooling: "Køle mode", standby: "Standby mode", off: "Slukket" };
    return {
      mode: modeInfo()[0] === "Komfort (holder)" ? "Komfort mode" : MODE_TXT[room.climate_mode] || "Slukket",
      heat: [s.standby_heating_setpoint, s.heating_setpoint],
      cool: [s.cooling_setpoint, s.standby_cooling_setpoint],
      standby, setpoint: room.recommended, now: room.temperature,
    };
  }

  function bathChartData() {
    const s = saved;
    const b = room.schematic.bathroom;
    return {
      mode: b.floor_heating_on ? "Gulvvarme indkoblet" : "Gulvvarme udkoblet",
      heat: [s.bathroom_standby_setpoint, s.bathroom_setpoint],
      cool: null,
      standby: s.standby_enabled && !room.occupied, setpoint: b.setpoint, now: b.temperature,
    };
  }

  function modeChart(title, c) {
    // Faste x-positioner (som i et CTS-billede), så tallene altid kan læses
    const X = { sh: 70, h: 125, c: 235, sc: 290 };
    const base = 138;
    const pts = c.cool ? [[c.heat[0], X.sh], [c.heat[1], X.h], [c.cool[0], X.c], [c.cool[1], X.sc]]
      : [[c.heat[0], X.sh], [c.heat[1], X.h], [c.heat[1] + 3, 200]];
    const xOf = (t) => { // stykkevis lineær placering af en temperatur
      if (t <= pts[0][0]) return Math.max(20, pts[0][1] - (pts[0][0] - t) * 12);
      for (let i = 1; i < pts.length; i++) {
        if (t <= pts[i][0]) {
          const [t0, x0] = pts[i - 1], [t1, x1] = pts[i];
          return x0 + ((t - t0) / Math.max(0.1, t1 - t0)) * (x1 - x0);
        }
      }
      const [tl, xl] = pts[pts.length - 1];
      return Math.min(340, xl + (t - tl) * 12);
    };
    const line = (x, cls, active, dir) => `<line class="cl ${cls} ${active ? "active" : ""}"
      x1="${x + dir * 42}" y1="${base - 72}" x2="${x}" y2="${base}" />`;
    const v = (t) => `${Number(t).toFixed(1)} °C`;
    const comfortActive = !c.standby;
    return `
      <figure class="sc-mode">
        <figcaption>${title}</figcaption>
        <svg viewBox="0 0 360 256" role="img" aria-label="${title}">
          <defs><marker id="scA" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="8" markerHeight="8"
            orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10" fill="none" stroke="#1d2433" stroke-width="1.5" /></marker></defs>
          <text class="mode-h" x="180" y="14" text-anchor="middle">Klima mode:</text>
          <text class="mode-v" x="180" y="32" text-anchor="middle">${esc(c.mode)}</text>
          ${line(X.sh, "heat", !comfortActive, -1)}${line(X.h, "heat", comfortActive, -1)}
          ${c.cool ? line(X.c, "cool", comfortActive, 1) + line(X.sc, "cool", !comfortActive, 1) : ""}
          <line class="sp" x1="${xOf(c.setpoint)}" y1="${base - 62}" x2="${xOf(c.setpoint)}" y2="${base}" />
          <line class="base" x1="10" y1="${base}" x2="350" y2="${base}" />
          <polygon class="now" points="${xOf(c.now) - 6},${base - 12} ${xOf(c.now) + 6},${base - 12} ${xOf(c.now)},${base}" />
          <text class="now-t" x="${xOf(c.now)}" y="${base - 16}" text-anchor="middle">Nu ${Number(c.now).toFixed(1)}°</text>
          ${[X.sh, X.h].concat(c.cool ? [X.c, X.sc] : []).map((x) => `<line class="dot" x1="${x}" y1="${base}" x2="${x}" y2="${x === X.sh || x === X.sc ? base + 72 : base + 26}" />`).join("")}
          ${c.cool
            ? `<line class="arr" x1="${X.h + 4}" y1="${base + 18}" x2="${X.c - 4}" y2="${base + 18}" marker-start="url(#scA)" marker-end="url(#scA)" />
               <text class="arr-t ${comfortActive ? "active" : ""}" x="180" y="${base + 14}" text-anchor="middle">Komfort</text>
               <text class="val" x="${X.h}" y="${base + 42}" text-anchor="middle">${v(c.heat[1])}</text>
               <text class="val" x="${X.c}" y="${base + 42}" text-anchor="middle">${v(c.cool[0])}</text>
               <line class="arr" x1="${X.sh + 4}" y1="${base + 64}" x2="${X.sc - 4}" y2="${base + 64}" marker-start="url(#scA)" marker-end="url(#scA)" />
               <text class="arr-t ${comfortActive ? "" : "active"}" x="180" y="${base + 60}" text-anchor="middle">Standby</text>
               <text class="val" x="${X.sh}" y="${base + 88}" text-anchor="middle">${v(c.heat[0])}</text>
               <text class="val" x="${X.sc}" y="${base + 88}" text-anchor="middle">${v(c.cool[1])}</text>`
            : `<line class="arr" x1="${X.h + 4}" y1="${base + 18}" x2="${X.h + 50}" y2="${base + 18}" marker-start="url(#scA)" />
               <text class="arr-t ${comfortActive ? "active" : ""}" x="${X.h + 56}" y="${base + 22}">Komfort</text>
               <text class="val" x="${X.h}" y="${base + 42}" text-anchor="middle">${v(c.heat[1])}</text>
               <line class="arr" x1="${X.sh + 4}" y1="${base + 64}" x2="${X.h + 50}" y2="${base + 64}" marker-start="url(#scA)" />
               <text class="arr-t ${comfortActive ? "" : "active"}" x="${X.h + 56}" y="${base + 68}">Standby</text>
               <text class="val" x="${X.sh}" y="${base + 88}" text-anchor="middle">${v(c.heat[0])}</text>`}
          <text class="lbl-h" x="${X.sh - 20}" y="${base - 78}" text-anchor="middle">Varme</text>
          ${c.cool ? `<text class="lbl-c" x="${X.sc + 20}" y="${base - 78}" text-anchor="middle">Køl</text>` : ""}
        </svg>
      </figure>`;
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
      <div class="sc-group">
        <h3>Setpunktsstiller (gæstens justering)</h3>
        <p class="sc-help">Gæstens valg fra termostaten i værelsespanelet (standard ±3 °C fra 20 °C, dvs. 17–23 °C). Det lægges til ønsket setpunkt og holdes inden for komfortområdet. Nulstilles ved check-out.</p>
        <div class="sc-two">
          ${numberField("setpoint_offset", "Setpunktsstiller", { min: -draft.setpoint_offset_range, max: draft.setpoint_offset_range, step: limits.setpoint_offset.step }, "Aktuel justering.", false, "K")}
          ${numberField("setpoint_offset_range", "Tilladt område (±)", "setpoint_offset_range", "Hvor meget gæsten må justere.", false, "K")}
        </div>
      </div>
      <h3>Temperaturskala</h3>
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
      <p class="sc-help">Automatikkens grænse (standard 17–23 °C). Det beregnede setpunkt (ML + gæstens valg) holdes altid her. Kun teknikeren må gå uden for 17–23 °C, ved at udvide området og sætte ønsket setpunkt.</p>
      <div class="sc-two">
        ${numberField("comfort_min", "Komfort min", "setpoint", "Nederste komfortgrænse.")}
        ${numberField("comfort_max", "Komfort max", "setpoint", "Øverste komfortgrænse.")}
      </div>
      <h3>Standby (ledigt værelse)</h3>
      ${toggle("standby_enabled", "Standby når værelset er ledigt", "Aktiv", "Fra")}
      <p class="sc-help">Et tomt, udtjekket værelse sigter efter ønsket setpunkt (standard 20 °C). Standbygrænserne er ydre nødgrænser: uden for dem varmes eller køles der altid.</p>
      <div class="sc-two">
        ${numberField("standby_heating_setpoint", "Standby varme (laveste)", "standby_heating", "Nødgrænse: varm altid op under dette.", !draft.standby_enabled)}
        ${numberField("standby_cooling_setpoint", "Standby køl (højeste)", "standby_cooling", "Nødgrænse: køl altid ned over dette.", !draft.standby_enabled)}
      </div>
      ${scale(draft, true)}
      <div class="sc-group">
        ${toggle("floor_heating_enabled", "Badeværelse: gulvvarme", "Tændt", "Slukket")}
        <p class="sc-help">Badeværelset har sit eget setpunkt. Gulvvarmen tænder under setpunkt − hysterese/2 og slukker over setpunkt + hysterese/2. I standby bruges standby-setpunktet.</p>
        <div class="sc-two">
          ${numberField("bathroom_setpoint", "Setpunkt (komfort)", "bathroom_setpoint", "Badeværelsets temperatur, når værelset er booket.", !draft.floor_heating_enabled)}
          ${numberField("bathroom_standby_setpoint", "Setpunkt (standby)", "bathroom_standby", "Bruges, når værelset er ledigt.", !draft.floor_heating_enabled)}
        </div>
        ${numberField("bathroom_hysteresis", "Hysterese (badeværelse)", "hysteresis", "Større værdi = gulvvarmen tænder og slukker sjældnere.", !draft.floor_heating_enabled)}
      </div>`;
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

  function numberField(key, label, limitKey, help, disabled = false, unit = "°C") {
    const l = typeof limitKey === "string" ? limits[limitKey] : limitKey;
    return `
      <div class="sc-field ${disabled ? "disabled" : ""}">
        <label for="sc-${key}">${label}</label>
        <div class="sc-stepper">
          <button type="button" data-step="${key}" data-dir="-1" aria-label="${label} ned" ${disabled ? "disabled" : ""}>−</button>
          <input id="sc-${key}" type="number" data-key="${key}" value="${draft[key]}"
                 min="${l.min}" max="${l.max}" step="${l.step}" ${disabled ? "disabled" : ""}>
          <span class="unit">${unit}</span>
          <button type="button" data-step="${key}" data-dir="1" aria-label="${label} op" ${disabled ? "disabled" : ""}>+</button>
        </div>
        <small>${help} (${l.min}–${l.max} ${unit}, trin ${l.step})</small>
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
