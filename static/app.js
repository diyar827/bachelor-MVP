// Dashboard for hotel-temperaturstyring. Henter tilstand fra API'et hvert sekund.

const ACTION_LABEL = {
  heat: "Varmer",
  cool: "Køler",
  maintain: "Holder",
  off: "Slukket",
  manual_review: "Manuel kontrol",
};
const WINDOW_LABEL = { open: "Åbent", closed: "Lukket", fault: "Sensorfejl" };
const AC_LABEL = { on: "Tændt", off: "Slukket", paused: "Pause (agent)" };
const AGENT_STATE_LABEL = {
  normal: "Overvåger",
  paused_window_open: "A/C på pause – vindue åbent",
  waiting_to_resume: "Venter på at genoptage",
  restart_mitigating: "Svingninger – afhjælper (hysterese)",
  restarting: "Genstarter anlægget (simuleret)",
  restart_verifying: "Verificerer efter genstart",
};
const R7_STATES = ["restart_mitigating", "restarting", "restart_verifying"];
const ANOMALY_LABEL = {
  window_sensor_fault: "Vinduessensor fejl",
  very_cold: "Meget koldt",
  very_hot: "Meget varmt",
  sensor_out_of_range: "Urealistisk måling",
  sudden_change: "Pludseligt spring",
  no_response: "Ingen reaktion",
  oscillation: "Temperaturen svinger",
  oscillation_persistent: "Svingninger efter genstart",
  technician_required: "Kræver tekniker",
};
const OCCUPANCY_LABEL = { occupied: "Optaget", preparing: "Klargøring", standby: "Standby" };

let state = null;
let scenarios = { room: {}, weather: {} };
let selected = null;
let detail = null;
let detailLogOpen = false; // "Tidligere hændelser" forbliver åben mellem opdateringer
let detailLogRoom = null;

const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[c]));
const fmt = (n) => (n === null || n === undefined ? "–" : `${Number(n).toFixed(1)} °C`);

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  const res = await fetch(path, options);
  if (!res.ok) throw new Error(`${path}: ${res.status}`);
  return res.json();
}

// --- Små grafer -----------------------------------------------------------------

function chart(temps, setpoints, target) {
  const width = 340, height = 160, pad = 28;
  const all = temps.concat(setpoints, [target]);
  const min = Math.floor(Math.min(...all) - 1);
  const max = Math.ceil(Math.max(...all) + 1);
  const n = Math.max(temps.length, 2);
  const x = (i) => pad + (i / (n - 1)) * (width - pad - 6);
  const y = (v) => 6 + (1 - (v - min) / (max - min)) * (height - 26);
  const line = (vals, color, dash = "") =>
    `<polyline points="${vals.map((v, i) => `${x(i)},${y(v)}`).join(" ")}" fill="none"
      stroke="${color}" stroke-width="2" ${dash ? `stroke-dasharray="${dash}"` : ""} />`;
  let grid = "";
  const stepSize = Math.max(1, Math.round((max - min) / 4));
  for (let v = min; v <= max; v += stepSize) {
    grid += `<line x1="${pad}" x2="${width}" y1="${y(v)}" y2="${y(v)}" stroke="#eceef2" />
      <text x="${pad - 4}" y="${y(v) + 4}" font-size="10" text-anchor="end" fill="#6b7385">${v}°</text>`;
  }
  const hours = ((n - 1) * 10) / 60;
  return `<svg class="chart" viewBox="0 0 ${width} ${height}">
    ${grid}
    <line x1="${pad}" x2="${width}" y1="${y(target)}" y2="${y(target)}" stroke="#2e9d6a" stroke-dasharray="2 3" />
    ${line(setpoints, "#9aa3b5", "5 4")}
    ${line(temps, "#1d2433")}
    <text x="${pad}" y="${height - 4}" font-size="10" fill="#6b7385">-${hours.toFixed(1)} t</text>
    <text x="${width}" y="${height - 4}" font-size="10" text-anchor="end" fill="#6b7385">nu</text>
  </svg>`;
}

// --- Rendering ------------------------------------------------------------------

function renderHeader() {
  $("simTime").textContent = state.sim_time;
  $("outdoor").textContent = fmt(state.outdoor);
  $("forecast").textContent = state.forecast.map((v) => v.toFixed(0)).join(" / ") + " °C";
  const badge = $("weatherBadge");
  badge.textContent = state.weather ? `Vejr: ${state.weather}` : "";
  badge.classList.toggle("hidden", !state.weather);
  const run = $("btnRun");
  run.textContent = state.running ? "⏸ Pause" : "▶ Start simulering";
  $("season").value = state.season;
  $("decisionModel").value = state.decision_model;
}

function renderSummary() {
  const rooms = state.rooms;
  const count = (fn) => rooms.filter(fn).length;
  const openAlerts = state.alerts.filter((a) => !a.acknowledged).length;
  const avg = rooms.reduce((s, r) => s + r.temperature, 0) / rooms.length;
  $("summary").innerHTML = [
    ["Værelser", rooms.length],
    ["Gns. temperatur", fmt(avg)],
    ["Varmer", count((r) => r.action === "heat")],
    ["Køler", count((r) => r.action === "cool")],
    ["Slukket", count((r) => r.ac === "off")],
    ["Åbne vinduer", count((r) => r.window === "open")],
    ["Pause (agent)", count((r) => r.ac === "paused")],
    ["Energi (simuleret)", `${state.energy_kwh.toFixed(0)} kWh`],
    ["Manuel kontrol", count((r) => r.locked)],
    ["Kræver tekniker", openCases().length],
    ["Optaget / klargøring", `${count((r) => r.occupied)} / ${count((r) => r.occupancy_state === "preparing")}`],
    ["Åbne alarmer", openAlerts],
  ].map(([label, value]) => `<div class="stat"><span class="label">${label}</span><strong>${value}</strong></div>`).join("");
}

function renderFloorFilter() {
  const select = $("floorFilter");
  const floors = [...new Set(state.rooms.map((r) => r.floor))].sort((a, b) => a - b);
  const current = select.value;
  select.innerHTML = '<option value="all">Alle etager</option>' +
    floors.map((f) => `<option value="${f}">Etage ${f}</option>`).join("");
  select.value = floors.map(String).includes(current) ? current : "all";
}

function isActive(r) {
  return r.status !== "ok" || r.action !== "maintain" || r.scenario;
}

const VIEW_FILTERS = {
  all: () => true,
  window: (r) => r.window !== "closed",
  alarm: (r) => r.status === "warning" || r.status === "critical",
  agent: (r) => r.agent_state !== "normal" || r.agent_touched,
  active: isActive,
};

function renderRooms() {
  // Bevar tastaturfokus på det samme værelse, selv om listen tegnes igen hvert sekund
  const focused = document.activeElement && document.activeElement.closest
    ? document.activeElement.closest("#floors [data-room]") : null;
  const focusedRoom = focused ? focused.dataset.room : null;
  renderRoomTiles();
  if (focusedRoom) {
    const again = document.querySelector(`#floors [data-room="${CSS.escape(focusedRoom)}"]`);
    if (again) again.focus({ preventScroll: true });
  }
}

function renderRoomTiles() {
  const floorChoice = $("floorFilter").value;
  const view = VIEW_FILTERS[$("viewFilter").value] || VIEW_FILTERS.all;
  const floors = {};
  state.rooms
    .filter((r) => floorChoice === "all" || String(r.floor) === floorChoice)
    .filter(view)
    .forEach((r) => (floors[r.floor] = floors[r.floor] || []).push(r));
  const keys = Object.keys(floors).sort((a, b) => a - b);
  if (!keys.length) {
    $("floors").innerHTML = '<p class="muted">Ingen værelser matcher filteret.</p>';
    return;
  }
  $("floors").innerHTML = keys.map((floor) => {
    const rooms = floors[floor];
    const alarms = rooms.filter((r) => r.status !== "ok").length;
    return `
    <div class="floor">
      <h3>Etage ${esc(floor)} <span>· ${rooms.length} værelser${alarms ? ` · ${alarms} med alarm` : ""}</span></h3>
      <div class="grid">
        ${rooms.map((r) => `
          <div class="room ${r.status} ${r.occupied ? "" : "vacant"} ${r.occupancy_state === "preparing" ? "prep" : ""} ${r.number === selected ? "selected" : ""}"
               data-room="${esc(r.number)}" tabindex="0" role="button"
               aria-label="Værelse ${esc(r.number)}, ${r.temperature.toFixed(1)} grader. Enter: vælg. S: åbn systemcenter." title="${esc(r.number)}: ${r.occupancy_state ? OCCUPANCY_LABEL[r.occupancy_state] + " (mål " + fmt(r.target) + ") · " : ""}${ACTION_LABEL[r.action]} · vindue ${WINDOW_LABEL[r.window]} · A/C ${AC_LABEL[r.ac]}${r.agent_state !== "normal" ? " · agent: " + AGENT_STATE_LABEL[r.agent_state] : ""}${r.scenario ? " · " + esc(r.scenario) : ""}">
            ${r.action !== "maintain" ? `<i class="act ${r.action}"></i>` : ""}
            ${r.window !== "closed" ? `<i class="win ${r.window}"></i>` : ""}
            ${R7_STATES.includes(r.agent_state) ? `<i class="r7 ${r.agent_state}"></i>` : ""}
            <span class="num">${esc(r.number)}</span>
            <span class="temp">${r.temperature.toFixed(1)}°</span>
          </div>`).join("")}
      </div>
    </div>`;
  }).join("");
}

function renderModels(r) {
  const m = r.models;
  if (!m) return "";
  const inControl = (name) => (m.decision_model === name ? "in-control" : "");
  const tag = (name) => (m.decision_model === name ? " · styrer nu" : "");
  return `
    <div class="models">
      <p class="label">Modellernes forslag</p>
      <div class="model-row ${inControl("rules")}">
        <span class="name">Regelbaseret<small>håndskrevne regler${tag("rules")}</small></span>
        <span><span class="chip ${m.rules_action}">${ACTION_LABEL[m.rules_action]}</span></span>
      </div>
      <div class="model-row ${inControl("decision_tree")}">
        <span class="name">Beslutningstræ<small>ML, vælger handling${tag("decision_tree")}</small></span>
        <span>
          <span class="chip ${m.decision_tree_action}">${ACTION_LABEL[m.decision_tree_action]}</span>
          <span class="muted"> ${Math.round(m.decision_tree_confidence * 100)} % sikker</span>
          <ol class="path">${m.decision_tree_path.map((p) => `<li>${esc(p)}</li>`).join("")}</ol>
        </span>
      </div>
      <div class="model-row">
        <span class="name">Lineær regression<small>ML, vælger temperatur</small></span>
        <span><strong>${fmt(m.linear_regression_temperature)}</strong>
          <span class="muted"> ${Math.round(m.linear_regression_confidence * 100)} % sikker</span></span>
      </div>
    </div>`;
}

// Dashboardet tegnes forfra hvert sekund. Uden hjælp herunder springer en
// scrollbar liste tilbage til toppen ved hver opdatering. preserveScroll
// husker det første synlige element og dets placering, kører render-funktionen
// og scroller derefter, så det samme element står samme sted igen. Står
// brugeren helt øverst (nyeste hændelser), bliver listen stående øverst.
function preserveScroll(findScroller, renderFn) {
  const before = findScroller();
  let anchor = null;
  if (before && before.scrollTop > 2) {
    const top = before.getBoundingClientRect().top;
    const item = [...before.children].find((el) => el.getBoundingClientRect().bottom > top);
    if (item) anchor = { html: item.outerHTML, offset: item.getBoundingClientRect().top - top, scrollTop: before.scrollTop };
  }
  renderFn();
  const after = findScroller();
  if (!after || !anchor) return;
  const match = [...after.children].find((el) => el.outerHTML === anchor.html);
  if (match) {
    after.scrollTop += match.getBoundingClientRect().top - after.getBoundingClientRect().top - anchor.offset;
  } else {
    after.scrollTop = anchor.scrollTop;
  }
}

// Sætter kun innerHTML, når indholdet faktisk har ændret sig, og bevarer scroll.
function setHtmlKeepScroll(el, html, findScroller) {
  if (el._lastHtml === html) return;
  preserveScroll(findScroller, () => { el.innerHTML = html; });
  el._lastHtml = html;
}

function agentEventHtml(e, withRoom = true) {
  return `
    <div class="log-item ${esc(e.level)}">
      <div class="row">
        <span class="what">${withRoom ? `<span data-room="${esc(e.room)}" style="cursor:pointer">Værelse ${esc(e.room)}</span> · ` : ""}${esc(e.event)}</span>
        <span class="rule" title="Regel">${esc(e.rule)}</span>
      </div>
      <p><b>Beslutning:</b> ${esc(e.decision)}</p>
      <p><b>Resultat:</b> ${esc(e.result)}</p>
      <span class="label">${esc(e.time)}</span>
    </div>`;
}

function renderAgentSection(r) {
  const waiting = r.agent_state === "waiting_to_resume" || R7_STATES.includes(r.agent_state);
  const last = r.agent_last;
  return `
    <div class="status-grid">
      <div class="status-box ${r.window}"><span class="label">Vindue</span><strong>${WINDOW_LABEL[r.window]}</strong></div>
      <div class="status-box ${r.ac}"><span class="label">A/C</span><strong>${AC_LABEL[r.ac]}</strong></div>
      <div class="status-box ${waiting ? "waiting" : r.agent_state === "normal" ? "" : "paused"}">
        <span class="label">Agent</span><strong>${AGENT_STATE_LABEL[r.agent_state]}</strong></div>
    </div>
    ${last ? `
      <div class="agent-last ${esc(last.level)}">
        <p><span class="rule">${esc(last.rule)}</span> <b>${esc(last.event)}</b> · ${esc(last.time)}</p>
        <p>${esc(last.decision)}</p>
        <p class="muted">→ ${esc(last.result)}</p>
      </div>` : `<p class="label">Agenten har ikke handlet på dette værelse endnu.</p>`}
    ${r.agent_events && r.agent_events.length > 1 ? `
      <details${detailLogOpen ? " open" : ""}><summary class="label">Tidligere hændelser for værelset (${r.agent_events.length - 1})</summary>
        <div class="log">${r.agent_events.slice(1).map((e) => agentEventHtml(e, false)).join("")}</div>
      </details>` : ""}
    <div class="btn-row">
      <button class="small ${r.window === "open" ? "stop" : ""}" id="btnWindow">${r.window === "open" ? "Luk vinduet" : "Åbn vinduet"}</button>
      <button class="small" id="btnSensor">${r.window === "fault" ? "Reparér vinduessensor" : "Simulér sensorfejl (vindue)"}</button>
    </div>`;
}

function renderAgent() {
  const a = state.agent;
  const banner = $("agentBanner");
  const btn = $("btnAgent");
  btn.textContent = a.enabled ? "● Agent kører" : "○ Agent stoppet";
  btn.className = a.enabled ? "agent-on" : "agent-off";
  if (document.activeElement !== $("agentDelay")) $("agentDelay").value = String(a.resume_delay_minutes);
  $("randomWindows").checked = state.random_windows;
  const guests = $("randomGuests");
  guests.disabled = !("random_guests" in state);  // Ældre server uden tilfældige gæster
  guests.checked = !!state.random_guests;
  const latest = a.events.find((e) => e.level === "action") || a.events[0];
  const r7Rooms = state.rooms.filter((r) => R7_STATES.includes(r.agent_state));
  banner.className = "agent-banner" + (a.enabled ? "" : " off");
  banner.innerHTML = a.enabled
    ? `<span><b>Agent aktiv</b> · overvåger ${state.rooms.length} vinduessensorer · ${a.actions_taken} handlinger</span>
       ${r7Rooms.length ? `<span class="r7-banner">R7 svingninger: ${r7Rooms.map((r) => `værelse ${esc(r.number)} – ${AGENT_STATE_LABEL[r.agent_state]}`).join(" · ")}</span>` : ""}
       ${latest ? `<span class="latest">Seneste: ${esc(latest.time)} værelse ${esc(latest.room)} – ${esc(latest.event)}: ${esc(latest.decision)}</span>` : ""}`
    : "<span>Agenten er stoppet. Vinduer overvåges ikke, og A/C bliver ikke slukket automatisk.</span>";
  const count = $("agentCount");
  count.textContent = a.actions_taken;
  count.classList.toggle("zero", a.actions_taken === 0);
  const logBox = $("agentLog");
  setHtmlKeepScroll(logBox, a.events.length
    ? `<div class="log">${a.events.map((e) => agentEventHtml(e)).join("")}</div>`
    : '<p class="muted">Ingen hændelser endnu. Åbn et vindue på et værelse, eller slå tilfældige vinduer til.</p>',
    () => logBox.querySelector(".log"));
}

function renderDetail() {
  const r = detail;
  if (!r) return;
  const anomalies = r.anomaly_types.map((t) => ANOMALY_LABEL[t] || t).join(", ") || "Ingen";
  const oldDetails = $("detail").querySelector("details");
  detailLogOpen = detailLogRoom === r.number && !!(oldDetails && oldDetails.open);
  detailLogRoom = r.number;
  preserveScroll(() => $("detail").querySelector(".log"), () => { $("detail").innerHTML = `
    <div class="panel-head">
      <h2>Værelse ${esc(r.number)}</h2>
      <span class="chip ${r.action}">${ACTION_LABEL[r.action]}</span>
    </div>
    <button class="primary open-sc" data-open-system-center="${esc(r.number)}">⚙ Åbn systemcenter</button>
    <p class="label">Tip: højreklik på et værelse, eller vælg det med Tab og tryk S.</p>
    ${chart(r.history, r.setpoint_history, r.target)}
    <div class="legend">
      <span><i style="background:#1d2433"></i>Målt</span>
      <span><i style="background:#9aa3b5"></i>Anbefalet</span>
      <span><i style="background:#2e9d6a"></i>Komfort</span>
    </div>
    <p class="label">Etage ${esc(r.floor)} · vinduer mod ${esc(r.orientation)} · energi ${r.energy_kwh.toFixed(1)} kWh</p>
    ${renderAgentSection(r)}
    <div class="detail-grid">
      <div><span class="label">Målt temperatur</span><strong>${fmt(r.temperature)}</strong></div>
      <div><span class="label">Anbefalet</span><strong>${fmt(r.recommended)}</strong></div>
      <div><span class="label">Regulering dette skridt</span><strong>${r.adjustment > 0 ? "+" : ""}${r.adjustment.toFixed(1)} °C</strong></div>
      <div><span class="label">Model-sikkerhed</span><strong>${Math.round(r.confidence * 100)} %</strong></div>
      <div><span class="label">Mål (standard + gæst)</span><strong>${fmt(r.target)}</strong></div>
      <div><span class="label">Anomalier</span><strong>${esc(anomalies)}</strong></div>
    </div>
    <div class="explanation">${esc(r.explanation || "Ingen beslutning endnu. Start simuleringen.")}</div>
    ${renderModels(r)}
    ${r.scenario ? `
      <div class="scenario-active">
        <span>Scenarie i gang: <b>${esc(r.scenario)}</b></span>
        <button class="small stop" id="stopScenario">Stop scenariet</button>
      </div>` : ""}
    ${r.occupancy_state ? renderGuestSection(r)
      : `<label><input type="checkbox" id="occupied" ${r.occupied ? "checked" : ""}> Værelset er optaget</label>`}
    <p class="label" style="margin-top:12px">Start et scenarie på dette værelse</p>
    <div class="scenarios">
      ${Object.entries(scenarios.room).map(([key, label]) =>
        `<button class="small" data-scenario="${key}">${esc(label)}</button>`).join("")}
    </div>`; });
  if ($("stopScenario")) {
    $("stopScenario").onclick = () =>
      api(`/api/rooms/${encodeURIComponent(r.number)}/scenario/stop`, {}).then(refresh);
  }
  const roomPath = `/api/rooms/${encodeURIComponent(r.number)}`;
  $("btnWindow").onclick = () => api(`${roomPath}/window`, { open: r.window !== "open" }).then(refresh);
  $("btnSensor").onclick = () => api(`${roomPath}/window-sensor`, { fault: r.window !== "fault" }).then(refresh);
  if ($("occupied")) {
    $("occupied").onchange = (e) =>
      api(`/api/rooms/${encodeURIComponent(r.number)}/occupancy`, { occupied: e.target.checked }).then(refresh);
  }
}

// --- Gæst: tilstand, termostat og check-in/-out ---------------------------------------

function renderGuestSection(r) {
  const occ = r.occupancy_state;
  const occupied = occ === "occupied";
  const sp = Number(r.guest_setpoint ?? r.target);
  const info = {
    occupied: r.guest_offset
      ? `Gæsten har valgt ${fmt(sp)} (${r.guest_offset > 0 ? "+" : ""}${Number(r.guest_offset).toFixed(1)} °C fra ${fmt(r.standard_temperature)}).`
      : `Standardtemperatur ${fmt(r.standard_temperature)}. Gæsten kan vælge ${fmt(r.guest_min)}–${fmt(r.guest_max)}.`,
    preparing: `Gæsten er tjekket ud. Målet flyttes højst 0,5 °C i timen mod ${fmt(r.standard_temperature)} (nu ${fmt(r.target)}).`,
    standby: `Tomt værelse. Sigter efter standardtemperaturen ${fmt(r.standard_temperature)}.`,
  }[occ] || "";
  return `
    <div class="guest">
      <div class="row">
        <span class="state ${esc(occ)}">${OCCUPANCY_LABEL[occ] || esc(occ)}</span>
        <button class="small" data-guest="${occupied ? "check-out" : "check-in"}">${occupied ? "Check-out" : "Check-in"}</button>
      </div>
      <p class="label">Gæstens termostat (værelsespanel)</p>
      <div class="thermostat">
        <button data-thermostat="-0.5" ${occupied && sp > r.guest_min ? "" : "disabled"} aria-label="Sænk 0,5 grader">−</button>
        <strong>${occupied ? fmt(sp) : "–"}</strong>
        <button data-thermostat="0.5" ${occupied && sp < r.guest_max ? "" : "disabled"} aria-label="Hæv 0,5 grader">+</button>
        <span class="muted">Mål nu: <b>${fmt(r.target)}</b></span>
      </div>
      <p class="label">${esc(info)} Automatikken holder sig altid inden for ${(r.automation_limits || [17, 23]).map((v) => Number(v).toFixed(0)).join("–")} °C.</p>
    </div>`;
}

// --- Sager "Kræver tekniker" (R8) øverst ------------------------------------------------
// Bygges ud fra alarmerne i /api/state, så dashboardet ikke laver ekstra kald.

function openCases() {
  return (state.alerts || []).filter((a) => a.type === "technician_required" && !a.acknowledged);
}

function renderTechCases() {
  const box = $("techCases");
  const cases = openCases();
  box.classList.toggle("hidden", cases.length === 0);
  const html = cases.length ? `
    <h2>Kræver tekniker · ${cases.length === 1 ? "1 åben sag" : `${cases.length} åbne sager`}</h2>
    ${cases.map((c) => `
      <div class="tech-case">
        <p class="head"><span data-room="${esc(c.room)}" style="cursor:pointer">Værelse ${esc(c.room)}</span> · ${esc(c.time)}</p>
        <p><b>Årsag:</b> ${esc(c.cause || c.message)}</p>
        ${c.attempted ? `<p><b>Automatikken har forsøgt:</b> ${esc(c.attempted)}</p>` : ""}
        ${c.suggestion ? `<p><b>Forslag:</b> ${esc(c.suggestion)}</p>` : ""}
        <div class="actions">
          <button class="small" data-room="${esc(c.room)}">Vis værelse</button>
          <button class="small primary" data-resolve="${esc(c.room)}">Afslut sag</button>
        </div>
      </div>`).join("")}` : "";
  if (box._lastHtml !== html) { box.innerHTML = html; box._lastHtml = html; }
}

function renderMail() {
  const m = state.email;
  const box = $("mailStatus");
  if (!m) return;
  if (!m.configured) {
    box.className = "mail";
    box.innerHTML = "<span>Mail er ikke sat op – alarmer bliver kun vist her. Se README.</span>";
    return;
  }
  box.className = "mail " + (m.last_error ? "error" : "on");
  const info = m.last_error
    ? `Mailfejl: ${esc(m.last_error)}`
    : `Alarmer sendes til ${esc(m.recipients.join(", "))} · ${m.sent} sendt`;
  box.innerHTML = `<span>${info}</span><button class="small" id="btnTestMail">Send testmail</button>`;
  $("btnTestMail").onclick = async () => {
    const res = await fetch("/api/email/test", { method: "POST" });
    const body = await res.json();
    alertBox(res.ok ? "Testmail sendt." : body.detail);
    refresh();
  };
}

function alertBox(text) {
  $("dialogTitle").textContent = "Mail";
  $("testDialog").classList.remove("hidden");
  $("testSummary").textContent = text;
  $("testSummary").className = text.startsWith("Testmail sendt") ? "pass" : "fail";
  $("testOutput").textContent = "";
}

function renderAlerts() {
  renderMail();
  const open = state.alerts.filter((a) => !a.acknowledged).length;
  const badge = $("alertCount");
  badge.textContent = open;
  badge.classList.toggle("zero", open === 0);
  if (!state.alerts.length) {
    $("alerts").innerHTML = '<p class="muted">Ingen alarmer endnu.</p>';
    return;
  }
  preserveScroll(() => $("alerts"), () => { $("alerts").innerHTML = state.alerts.slice(0, 50).map((a) => `
    <div class="alert ${a.severity} ${a.acknowledged ? "acknowledged" : ""}">
      <div class="row">
        <strong data-room="${esc(a.room)}" style="cursor:pointer">Værelse ${esc(a.room)} · ${esc(ANOMALY_LABEL[a.type] || a.type)}</strong>
        ${a.acknowledged ? '<span class="muted">Kvitteret</span>'
          : `<button class="small" data-ack="${a.id}">Kvittér</button>`}
      </div>
      <p>${esc(a.message)}</p>
      <span class="label">${esc(a.time)}</span>
    </div>`).join(""); });
}

// Hver del tegnes for sig: fejler én del (fx hvis server og app.js er lidt ude af takt),
// opdateres resten af dashboardet stadig live.
function render() {
  const parts = [
    renderHeader,
    renderTechCases,
    renderAgent,
    () => {
      if ($("floorFilter").options.length !== new Set(state.rooms.map((r) => r.floor)).size + 1) renderFloorFilter();
    },
    renderSummary,
    renderRooms,
    renderDetail,
    renderAlerts,
  ];
  for (const part of parts) {
    try { part(); } catch (err) { console.error(err); }
  }
}

async function refresh() {
  try {
    state = await api("/api/state");
    window.dashboardState = state;
    if (selected && !state.rooms.some((r) => r.number === selected)) selected = null;
    if (!selected && state.rooms.length) selected = state.rooms[0].number;
    detail = selected ? await api(`/api/rooms/${encodeURIComponent(selected)}`) : null;
    render();
  } catch (err) {
    console.error(err);
  }
}

// --- Knapper --------------------------------------------------------------------

$("btnRun").onclick = async () => {
  if (state.running) await api("/api/simulation/stop", {});
  else await api("/api/simulation/start", { speed: Number($("speed").value) });
  refresh();
};
$("speed").onchange = () => state.running && api("/api/simulation/start", { speed: Number($("speed").value) });
$("btnStep").onclick = () => api("/api/simulation/step", {}).then(refresh);
$("btnReset").onclick = () => api("/api/simulation/reset", { season: $("season").value }).then(refresh);
$("season").onchange = () => api("/api/simulation/reset", { season: $("season").value }).then(refresh);
document.querySelectorAll("[data-weather]").forEach((b) => {
  b.onclick = () => api("/api/weather", { scenario: b.dataset.weather }).then(refresh);
});

document.addEventListener("click", (e) => {
  if (e.target.closest("[data-open-system-center], #scModal, #scMenu")) return;  // systemcenteret
  const resolve = e.target.closest("[data-resolve]");
  if (resolve) {
    api(`/api/rooms/${encodeURIComponent(resolve.dataset.resolve)}/technician/resolve`, {}).then(refresh, console.error);
    return;
  }
  const guest = e.target.closest("[data-guest]");
  if (guest && selected) {
    api(`/api/rooms/${encodeURIComponent(selected)}/${guest.dataset.guest}`, {}).then(refresh, console.error);
    return;
  }
  const thermo = e.target.closest("[data-thermostat]");
  if (thermo && selected && detail) {
    const setpoint = Number(detail.guest_setpoint) + Number(thermo.dataset.thermostat);
    api(`/api/rooms/${encodeURIComponent(selected)}/thermostat`, { setpoint }).then(refresh, console.error);
    return;
  }
  const room = e.target.closest("[data-room]");
  if (room) { selected = room.dataset.room; refresh(); return; }
  const ack = e.target.closest("[data-ack]");
  if (ack) { api(`/api/alerts/${ack.dataset.ack}/acknowledge`, {}).then(refresh); return; }
  const sc = e.target.closest("[data-scenario]");
  if (sc && selected) {
    api(`/api/rooms/${encodeURIComponent(selected)}/scenario`, { scenario: sc.dataset.scenario }).then(refresh);
  }
});

document.addEventListener("keydown", (e) => {
  const room = e.target.closest && e.target.closest("#floors [data-room]");
  if (room && (e.key === "Enter" || e.key === " ")) {
    e.preventDefault();
    selected = room.dataset.room;
    refresh();
  }
});

$("btnTests").onclick = async () => {
  $("dialogTitle").textContent = "Automatiske tests";
  $("testDialog").classList.remove("hidden");
  $("testSummary").textContent = "Kører tests…";
  $("testSummary").className = "muted";
  $("testOutput").textContent = "";
  try {
    const result = await api("/api/tests/run", {});
    $("testSummary").textContent = (result.passed ? "Alle tests bestået: " : "Nogle tests fejlede: ") + result.summary;
    $("testSummary").className = result.passed ? "pass" : "fail";
    $("testOutput").textContent = result.output;
  } catch (err) {
    $("testSummary").textContent = "Kunne ikke køre tests: " + err.message;
    $("testSummary").className = "fail";
  }
};
$("btnAgent").onclick = () =>
  api(state.agent.enabled ? "/api/agent/stop" : "/api/agent/start", {}).then(refresh);
$("agentDelay").onchange = () =>
  api("/api/agent/settings", { resume_delay_minutes: Number($("agentDelay").value) }).then(refresh);
$("randomWindows").onchange = () =>
  api("/api/agent/settings", { random_windows: $("randomWindows").checked }).then(refresh);
$("randomGuests").onchange = () =>
  api("/api/agent/settings", { random_guests: $("randomGuests").checked }).then(refresh);

$("decisionModel").onchange = () =>
  api("/api/simulation/model", { decision_model: $("decisionModel").value }).then(refresh);

$("btnModels").onclick = async () => {
  const info = await api("/api/models");
  const lr = info.linear_regression;
  const dt = info.decision_tree;
  const max = Math.max(...Object.values(dt.feature_importances), 0.01);
  $("dialogTitle").textContent = "Om modellerne";
  $("testSummary").className = "model-info";
  $("testSummary").innerHTML = `
    <p>Begge modeller er prototyper, der er trænet på syntetiske data.</p>
    <h3>Lineær regression · forudsiger et tal</h3>
    <p>${esc(lr.purpose)} Forklaringsgrad (R²) på træningsdata: <b>${lr.r2_on_training_data}</b>.</p>
    <h3>Beslutningstræ · forudsiger en kategori</h3>
    <p>${esc(dt.purpose)} Træffer ${(dt.accuracy_on_training_data * 100).toFixed(1)} % rigtigt på træningsdata,
       dybde ${dt.depth}, ${dt.leaves} blade. Det har selv lært fx "vindue åbent → sluk" ud fra data.</p>
    <p class="label">Hvor meget hver oplysning betyder for træet</p>
    ${Object.entries(dt.feature_importances).sort((a, b) => b[1] - a[1]).map(([name, v]) => `
      <div class="importance"><span>${esc(name)}</span>
        <div class="bar" style="width:${(v / max) * 100}%"></div><span>${(v * 100).toFixed(0)} %</span></div>`).join("")}
    <p class="label" style="margin-top:12px">Hele træet</p>`;
  $("testOutput").textContent = dt.tree_text;
  $("testDialog").classList.remove("hidden");
};

$("closeTests").onclick = () => $("testDialog").classList.add("hidden");

// --- Start ----------------------------------------------------------------------

(async () => {
  scenarios = await api("/api/scenarios");
  await refresh();
  $("floorFilter").onchange = render;
  $("viewFilter").onchange = render;
  setInterval(refresh, 1000);
})();

// Systemcenteret (static/system-center.js) kan bede dashboardet om at opdatere og vælge et værelse
window.dashboard = {
  refresh,
  select(number) { selected = number; refresh(); },
};
