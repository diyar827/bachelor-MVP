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
};

const CATEGORY_LABEL = {
  styring: "Styring", agent: "Agent", alarm: "Alarm", tekniker: "Tekniker", vindue: "Vindue",
  sensor: "Sensor", scenarie: "Scenarie", vejr: "Vejr", indstillinger: "Indstillinger",
  mail: "Mail", system: "System",
};

let state = null;
let scenarios = { room: {}, weather: {} };
let selected = null;
let detail = null;
let detailLogOpen = false; // "Værelsets historik" forbliver åben mellem opdateringer
let detailLogRoom = null;
let events = null;       // Svar fra /api/events med de valgte filtre
let roomEvents = null;   // Det valgte værelses historik (samme filtre)

// --- Filtre til hændelsesloggen (huskes mellem opdateringer og genindlæsning) ----------

const EVENT_FILTER_FIELDS = {
  kategori: "evKategori", alvorlighed: "evAlvorlighed", etage: "evEtage",
  vaerelse: "evVaerelse", soeg: "evSoeg",
};
const EVENT_PRESETS = {
  all: {},
  problems: { alvorlighed: "advarsel,kræver_tekniker" },
  technician: { alvorlighed: "kræver_tekniker" },
  control: { kategori: "styring" },
  agent: { kategori: "agent" },
};
let eventFilters = (() => {
  try { return JSON.parse(localStorage.getItem("eventFilters")) || {}; } catch { return {}; }
})();

function saveEventFilters() {
  try { localStorage.setItem("eventFilters", JSON.stringify(eventFilters)); } catch { /* privat tilstand */ }
}

function eventQuery(extra = {}) {
  const params = new URLSearchParams();
  const all = { ...eventFilters, ...extra };
  for (const [key, value] of Object.entries(all)) {
    if (value === true) params.set(key, "true");
    else if (value !== undefined && value !== null && value !== "" && value !== false) params.set(key, value);
  }
  return params.toString();
}

function syncFilterInputs() {
  for (const [key, id] of Object.entries(EVENT_FILTER_FIELDS)) {
    const el = $(id);
    if (document.activeElement !== el) el.value = eventFilters[key] ?? "";
  }
  $("evAabne").checked = !!eventFilters.kun_aabne;
  document.querySelectorAll("[data-preset]").forEach((b) => {
    const preset = EVENT_PRESETS[b.dataset.preset];
    const same = ["kategori", "alvorlighed"].every((k) => (eventFilters[k] || "") === (preset[k] || ""));
    b.classList.toggle("on", same);
  });
}

function setEventFilter(changes) {
  eventFilters = { ...eventFilters, ...changes };
  for (const key of Object.keys(eventFilters)) {
    if (eventFilters[key] === "" || eventFilters[key] === false) delete eventFilters[key];
  }
  saveEventFilters();
  syncFilterInputs();
  refreshEvents();
}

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
  if (!res.ok) {
    const err = new Error(`${path}: ${res.status}`);
    err.status = res.status;
    throw err;
  }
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
          <div class="room ${r.status} ${r.occupied ? "" : "vacant"} ${r.number === selected ? "selected" : ""}"
               data-room="${esc(r.number)}" tabindex="0" role="button"
               aria-label="Værelse ${esc(r.number)}, ${r.temperature.toFixed(1)} grader. Enter: vælg. S: åbn systemcenter." title="${esc(r.number)}: ${ACTION_LABEL[r.action]} · vindue ${WINDOW_LABEL[r.window]} · A/C ${AC_LABEL[r.ac]}${r.agent_state !== "normal" ? " · agent: " + AGENT_STATE_LABEL[r.agent_state] : ""}${r.scenario ? " · " + esc(r.scenario) : ""}">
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

function eventHtml(e, withRoom = true) {
  const isCase = e.alvorlighed === "kræver_tekniker";
  const where = e.vaerelse === "-" ? "Hele hotellet"
    : withRoom ? `<span data-room="${esc(e.vaerelse)}">Værelse ${esc(e.vaerelse)}</span>` : `Værelse ${esc(e.vaerelse)}`;
  return `
    <div class="ev sev-${esc(e.alvorlighed)}">
      <div class="row">
        <span class="what">${esc(e.haendelse)}</span>
        <span class="tags">
          ${isCase ? `<span class="status ${e.status === "åben" ? "open" : "solved"}">${e.status === "åben" ? "Åben sag" : "Løst"}</span>` : ""}
          <span class="cat">${esc(CATEGORY_LABEL[e.kategori] || e.kategori)}</span>
          ${e.regel ? `<span class="rule">${esc(e.regel)}</span>` : ""}
        </span>
      </div>
      ${e.aarsag ? `<p><b>Årsag:</b> ${esc(e.aarsag)}</p>` : ""}
      ${e.resultat ? `<p><b>Resultat:</b> ${esc(e.resultat)}</p>` : ""}
      ${e.forsoegt ? `<p><b>Forsøgt:</b> ${esc(e.forsoegt)}</p>` : ""}
      ${e.forslag ? `<p><b>Forslag til tekniker:</b> ${esc(e.forslag)}</p>` : ""}
      ${isCase && e.status === "løst" ? `<p><b>Løst:</b> ${esc(e.loest_tid)} af ${esc(e.loest_af)}${e.loest_note ? ` (${esc(e.loest_note)})` : ""}</p>` : ""}
      ${isCase && e.status === "åben" ? `<button class="small" data-resolve="${e.id}">Markér som håndteret</button>` : ""}
      <span class="label">#${e.id} · ${esc(e.tid)} · ${where} · ${esc(e.kilde)}</span>
    </div>`;
}

function caseHtml(e) {
  return `
    <div class="case" data-room="${esc(e.vaerelse)}" data-case-room="${esc(e.vaerelse)}" title="Vis værelsets detaljer">
      <div class="row">
        <strong>Værelse ${esc(e.vaerelse)}${e.etage !== null ? ` · etage ${esc(e.etage)}` : ""}</strong>
        <button class="small" data-resolve="${e.id}">Markér som håndteret</button>
      </div>
      <p>${esc(e.haendelse)}</p>
      ${e.aarsag ? `<p class="meta"><b>Årsag:</b> ${esc(e.aarsag)}</p>` : ""}
      ${e.forsoegt ? `<p class="meta"><b>Forsøgt:</b> ${esc(e.forsoegt)}</p>` : ""}
      ${e.forslag ? `<p class="suggest">Forslag: ${esc(e.forslag)}</p>` : ""}
      <p class="meta">#${e.id} · ${esc(e.tid)} · ${esc(e.kilde)} · åben</p>
    </div>`;
}

function renderTechnician() {
  const t = state.technician || { open_count: 0, open: [] };
  const panel = $("techPanel");
  panel.classList.toggle("has-open", t.open_count > 0);
  const count = $("techCount");
  count.textContent = t.open_count;
  count.classList.toggle("zero", t.open_count === 0);
  const list = $("techList");
  setHtmlKeepScroll(list, t.open_count
    ? t.open.map(caseHtml).join("") +
      (t.open_count > t.open.length ? `<p class="label">Viser de nyeste ${t.open.length} af ${t.open_count}. Se alle i hændelsesloggen med "Kun kræver tekniker".</p>` : "")
    : '<p class="muted">Ingen åbne sager. Alt kører, eller systemet har selv løst problemerne.</p>',
    () => list);
}

function renderEventFloors() {
  const select = $("evEtage");
  const floors = [...new Set(state.rooms.map((r) => r.floor))].sort((a, b) => a - b);
  if (select.options.length === floors.length + 1) return;
  select.innerHTML = '<option value="">Alle</option>' +
    floors.map((f) => `<option value="${f}">Etage ${f}</option>`).join("");
  select.value = eventFilters.etage ?? "";
}

function renderEvents() {
  if (!events) return;
  syncFilterInputs();
  const count = $("eventCount");
  count.textContent = events.antal;
  count.classList.toggle("zero", events.antal === 0);
  $("eventShown").textContent = events.antal > events.vist
    ? `Viser de nyeste ${events.vist} af ${events.antal}` : `${events.antal} hændelser`;
  $("btnCsv").href = "/api/events.csv?" + eventQuery();
  const current = eventFilters.kategori || "";
  const countsHtml = Object.entries(events.pr_kategori).map(([key, n]) =>
    `<button class="${current === key ? "on" : ""} ${n ? "" : "empty"}" data-kategori="${key}"
       title="Vis kun ${esc(CATEGORY_LABEL[key])}">${esc(CATEGORY_LABEL[key])} ${n}</button>`).join("");
  const countsBox = $("eventCounts");
  if (countsBox._lastHtml !== countsHtml) { countsBox.innerHTML = countsHtml; countsBox._lastHtml = countsHtml; }
  const logBox = $("eventLog");
  setHtmlKeepScroll(logBox, events.haendelser.length
    ? `<div class="log">${events.haendelser.map((e) => eventHtml(e)).join("")}</div>`
    : '<p class="muted">Ingen hændelser matcher filtrene.</p>',
    () => logBox.querySelector(".log"));
}

// Henter hændelsesloggen. Fejler den, vises fejlen i logpanelet, men resten af
// dashboardet (værelser, detaljer, alarmer) tegnes stadig.
async function loadEvents() {
  try {
    events = await api("/api/events?" + eventQuery({ limit: 200 }));
    roomEvents = selected
      ? await api("/api/events?" + eventQuery({ vaerelse: selected, etage: "", limit: 100 }))
      : null;
    if (roomEvents) roomEvents.vaerelse = selected;
    return true;
  } catch (err) {
    console.error(err);
    events = null;
    roomEvents = null;
    if (err.status === 422 && Object.keys(eventFilters).length) {
      // Et gemt filter er ugyldigt (fx fra en ældre version): start forfra med filtrene
      eventFilters = {};
      saveEventFilters();
      syncFilterInputs();
    }
    const box = $("eventLog");
    box._lastHtml = null;
    box.innerHTML = err.status === 404
      ? '<p class="fail">Hændelsesloggen svarer ikke (404). Serveren kører sandsynligvis en ældre version: stop den og start den igen med python3 start.py.</p>'
      : `<p class="fail">Hændelsesloggen kunne ikke hentes (${esc(err.message)}).</p>`;
    return false;
  }
}

async function refreshEvents() {
  if (await loadEvents()) renderEvents();
  if (detail) safely(renderDetail);
}

// Kør én del af dashboardet. En fejl i én del må ikke skjule resten (fx værelserne).
function safely(fn) {
  try {
    fn();
  } catch (err) {
    console.error(err);
  }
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
    ${r.open_cases && r.open_cases.length ? `
      <div class="room-cases">
        <p><b>Kræver tekniker (${r.open_cases.length} åben${r.open_cases.length > 1 ? "e" : ""})</b></p>
        ${r.open_cases.map((c) => `<p>${esc(c.forslag || c.haendelse)}
          <button class="small" data-resolve="${c.id}">Markér som håndteret</button></p>`).join("")}
      </div>` : ""}
    ${roomEvents && roomEvents.vaerelse === r.number ? `
      <details${detailLogOpen ? " open" : ""}><summary class="label">Værelsets historik fra hændelsesloggen
        (${roomEvents.antal}${Object.keys(eventFilters).length ? ", filtreret" : ""})</summary>
        ${roomEvents.haendelser.length
          ? `<div class="log">${roomEvents.haendelser.map((e) => eventHtml(e, false)).join("")}</div>`
          : '<p class="muted">Ingen hændelser matcher filtrene for dette værelse.</p>'}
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
  const latest = a.events.find((e) => e.level === "action") || a.events[0];
  const r7Rooms = state.rooms.filter((r) => R7_STATES.includes(r.agent_state));
  banner.className = "agent-banner" + (a.enabled ? "" : " off");
  banner.innerHTML = a.enabled
    ? `<span><b>Agent aktiv</b> · overvåger ${state.rooms.length} vinduessensorer · ${a.actions_taken} handlinger</span>
       ${r7Rooms.length ? `<span class="r7-banner">R7 svingninger: ${r7Rooms.map((r) => `værelse ${esc(r.number)} – ${AGENT_STATE_LABEL[r.agent_state]}`).join(" · ")}</span>` : ""}
       ${latest ? `<span class="latest">Seneste: ${esc(latest.time)} værelse ${esc(latest.room)} – ${esc(latest.event)}: ${esc(latest.decision)}</span>` : ""}`
    : "<span>Agenten er stoppet. Vinduer overvåges ikke, og A/C bliver ikke slukket automatisk.</span>";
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
      <div><span class="label">Komforttemperatur</span><strong>${fmt(r.target)}</strong></div>
      <div><span class="label">Anomalier</span><strong>${esc(anomalies)}</strong></div>
    </div>
    <div class="explanation">${esc(r.explanation || "Ingen beslutning endnu. Start simuleringen.")}</div>
    ${renderModels(r)}
    ${r.scenario ? `
      <div class="scenario-active">
        <span>Scenarie i gang: <b>${esc(r.scenario)}</b></span>
        <button class="small stop" id="stopScenario">Stop scenariet</button>
      </div>` : ""}
    <label><input type="checkbox" id="occupied" ${r.occupied ? "checked" : ""}> Værelset er optaget</label>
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
  $("occupied").onchange = (e) =>
    api(`/api/rooms/${encodeURIComponent(r.number)}/occupancy`, { occupied: e.target.checked }).then(refresh);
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

function render() {
  // Værelserne tegnes først, og hver del for sig, så én fejl ikke skjuler resten
  safely(renderHeader);
  safely(() => {
    if ($("floorFilter").options.length !== new Set(state.rooms.map((r) => r.floor)).size + 1) renderFloorFilter();
  });
  safely(renderSummary);
  safely(renderRooms);
  safely(renderTechnician);
  safely(renderEventFloors);
  safely(renderAgent);
  safely(renderDetail);
  safely(renderAlerts);
}

async function refresh() {
  try {
    state = await api("/api/state");
    window.dashboardState = state;
    if (selected && !state.rooms.some((r) => r.number === selected)) selected = null;
    if (!selected && state.rooms.length) selected = state.rooms[0].number;
    detail = selected ? await api(`/api/rooms/${encodeURIComponent(selected)}`) : null;
    const eventsOk = await loadEvents();
    render();
    if (eventsOk) safely(renderEvents);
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
    resolve.disabled = true;
    api(`/api/events/${resolve.dataset.resolve}/resolve`, { af: "Tekniker (dashboard)" }).then(refresh);
    return;
  }
  const preset = e.target.closest("[data-preset]");
  if (preset) {
    const p = EVENT_PRESETS[preset.dataset.preset];
    setEventFilter({ kategori: p.kategori || "", alvorlighed: p.alvorlighed || "", kun_aabne: false });
    return;
  }
  const chip = e.target.closest("[data-kategori]");
  if (chip) {
    setEventFilter({ kategori: eventFilters.kategori === chip.dataset.kategori ? "" : chip.dataset.kategori });
    return;
  }
  const room = e.target.closest("[data-room]");
  if (room) {
    selected = room.dataset.room;
    if (room.dataset.caseRoom) $("detail").scrollIntoView({ behavior: "smooth", block: "start" });
    refresh();
    return;
  }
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
  for (const [key, id] of Object.entries(EVENT_FILTER_FIELDS)) {
    const el = $(id);
    const isText = el.tagName === "INPUT";
    let timer = null;
    el.addEventListener(isText ? "input" : "change", () => {
      clearTimeout(timer);
      timer = setTimeout(() => setEventFilter({ [key]: el.value.trim() }), isText ? 250 : 0);
    });
  }
  $("evAabne").onchange = (e) => setEventFilter({ kun_aabne: e.target.checked });
  syncFilterInputs();
  setInterval(refresh, 1000);
})();

// Systemcenteret (static/system-center.js) kan bede dashboardet om at opdatere og vælge et værelse
window.dashboard = {
  refresh,
  select(number) { selected = number; refresh(); },
};
