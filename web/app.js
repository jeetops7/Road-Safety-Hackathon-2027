(() => {
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? '').replace(/[&<>"]/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const SEV = {CRITICAL:'#FF5C4D', 'MASS CASUALTY':'#FF2D6F', MINOR:'#9CC4FF'};
const UCOL = {available:'#5EE0A0', dispatched:'#FFB340', on_scene:'#FF5C4D', transporting:'#FFFFFF', returning:'#8A93A6'};
const UGLYPH = {ambulance:'A', patrol:'P', crane:'C', fire_service:'F'};
const ENGINE_LABEL = {rules:'Offline', claude:'Claude', ollama:'Ollama'};
const CW = {pune_bound:'Pune-bound', mumbai_bound:'Mumbai-bound'};
const STAT_LABEL = {provisional:'Provisional', confirmed:'Confirmed', false_alarm:'False alarm', closed:'Closed'};
const CRASH = ['head_on','rear_end','side','rollover','pedestrian','run_off','unknown'];

const STORE = 'crash.layers';
const layers = Object.assign({prov: true, conf: true, done: false, ambulance: true, patrol: true, crane: true, fire_service: true, hospitals: true, coverage: false},
  (() => { try { return JSON.parse(localStorage.getItem(STORE)) || {}; } catch { return {}; } })());
const LAYER_DEFS = [['prov','Provisional','#FFB340'], ['conf','Confirmed','#FF5C4D'], ['done','Closed / false alarm','#8A93A6'], null,
  ['ambulance','Ambulance'], ['patrol','Patrol'], ['crane','Crane'], ['fire_service','Fire'], null, ['hospitals','Hospitals'], ['coverage','Coverage ≤10 / 10–20 / >20 min']];
const caseKey = (c) => (c.status === 'provisional' ? 'prov' : c.status === 'confirmed' ? 'conf' : 'done');
let S = null, picked = null, tab = 'incidents', fresh = false, busy = false, query = '', covData = null, covAsked = false;
const pins = new Map();

// ---------- globe: starts over the expressway ----------
const HOME = {lat: 18.83, lng: 73.42, altitude: 0.075};
const world = Globe({animateIn: false, rendererConfig: {antialias: true, alpha: true, powerPreference: 'high-performance'}})($('#globe'))
  .globeImageUrl('vendor/earth-blue-marble.jpg')
  .bumpImageUrl('vendor/earth-topology.png')
  // sharp slippy-map imagery streamed per zoom level; the bundled texture is the offline fallback
  .globeTileEngineUrl((x, y, l) => `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${l}/${y}/${x}`)
  .backgroundColor('rgba(0,0,0,0)')
  .atmosphereColor('#8DB8FF').atmosphereAltitude(0.08)
  .pointOfView(HOME)
  .htmlLat('lat').htmlLng('lng').htmlAltitude(0.0004).htmlElement((d) => d.el)
  .pathPoints('pts').pathPointLat((p) => p[0]).pathPointLng((p) => p[1]).pathPointAlt(0.0003).pathTransitionDuration(0)
  // path widths are in screen pixels in this globe.gl build (LineMaterial, worldUnits off)
  .pathColor((d) => d.color).pathStroke((d) => d.w).pathDashLength((d) => d.dash || 1).pathDashGap((d) => (d.dash ? d.dash : 0)).pathDashAnimateTime(0)
  .ringColor((d) => (t) => `rgba(${d.rgb},${(1 - t) * 0.85})`).ringAltitude(0.0004)
  .ringMaxRadius((d) => d.r).ringPropagationSpeed(0.25).ringRepeatPeriod((d) => d.period);
window.world = world;
const mat = world.globeMaterial();
mat.bumpScale = 0.5; mat.shininess = 8;
const ctl = world.controls();
ctl.autoRotate = false; ctl.enableDamping = true; ctl.minDistance = 100.25; ctl.zoomSpeed = 0.8; ctl.rotateSpeed = 0.35;
ctl.addEventListener('change', () => { const a = world.pointOfView().altitude; document.body.classList.toggle('near', a < 0.12); document.body.classList.toggle('mid', a < 0.4); document.body.classList.toggle('far', a > 0.2); });
world.renderer().setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
const fit = () => world.width(innerWidth).height(innerHeight);
addEventListener('resize', fit); fit();
document.body.classList.add('near', 'mid');

const tip = $('#tip');
addEventListener('mousemove', (e) => { tip.style.left = Math.min(e.clientX + 18, innerWidth - 300) + 'px'; tip.style.top = e.clientY + 18 + 'px'; });
function fly(lat, lng, altitude = 0.03) { world.pointOfView({lat, lng, altitude}, 1200); }
const hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)).join(',');

function pin(key, cls) {
  let o = pins.get(key);
  if (!o) { o = {lat: 0, lng: 0, el: document.createElement('div')}; pins.set(key, o); }
  o.el.className = cls;
  return o;
}
function showTip(el, html) { el.onmouseenter = () => { tip.innerHTML = html; tip.style.opacity = 1; }; el.onmouseleave = () => { tip.style.opacity = 0; }; }

function pinData() {
  const out = [];
  for (const j of S.corridor.interchanges) {
    const o = pin('jx' + j.chainage_km, 'pin jx'); o.lat = j.lat; o.lng = j.lon;
    o.el.innerHTML = `<i></i><span class="lab">${esc(j.name)} · km ${j.chainage_km}</span>`;
    showTip(o.el.querySelector('i'), `<b>${esc(j.name)}</b><br><span>Interchange at km ${j.chainage_km}: the only place a vehicle can change carriageway${j.assumed ? ' (ASSUMED stand-in)' : ''}</span>`);
    out.push(o);
  }
  if (layers.hospitals) for (const h of S.hospitals) {
    const o = pin('h' + h.hospital_id, `pin hosp${h.capability_stale ? ' stale' : ''}${h.incoming ? ' inc' : ''}`); o.lat = h.lat; o.lng = h.lon;
    o.el.innerHTML = `<i></i><span class="lab">${esc(h.name.length > 34 ? h.name.slice(0, 32) + '…' : h.name)}</span>`;
    const caps = ['trauma_bay','ct_24x7','neurosurgery_on_call','orthopaedics','burns_unit','blood_bank','general_surgery'].filter((k) => h[k]).map((k) => k.replace(/_/g, ' '));
    showTip(o.el.querySelector('i'), `<b>${esc(h.name)}</b><br><span>ASSUMED capability (name and location are real OSM data)<br>${esc(caps.join(', ') || 'casualty only')}<br>ICU beds free ${h.icu_beds_free} · PM RAHAT ${h.pm_rahat_designated ? 'yes' : 'no'}${h.capability_stale ? '<br>capability older than 12 h: counts as unknown' : ''}<br><a>Open board: hospital.html#${h.hospital_id}</a></span>`);
    o.el.querySelector('i').onclick = () => window.open('hospital.html#' + h.hospital_id, '_blank');
    out.push(o);
  }
  if (layers.coverage && covData && covData.available && covData.plus1) {
    const p = covData.plus1, line = S.corridor.lines[p.carriageway] || S.corridor.lines.pune_bound;
    const pt = line[Math.min(line.length - 1, Math.round(p.site.chainage_km / 0.5))];
    const o = pin('bestnext', 'pin bestnext'); o.lat = pt[0]; o.lng = pt[1];
    o.el.innerHTML = `<i>+</i><span class="lab">Best next unit · km ${p.site.chainage_km}</span>`;
    showTip(o.el.querySelector('i'), `<b>Best site for one more ambulance</b><br><span>${esc(p.site.name)}, km ${p.site.chainage_km} ${esc(CW[p.carriageway])}<br>Corridor within 10 min: ${Math.round(covData.baseline.within_10 * 100)}% → ${Math.round(p.within_10 * 100)}%<br>Greedy pick from OSM toll/service sites · ASSUMED speeds, night</span>`);
    out.push(o);
  }
  for (const u of S.units) {
    if (!layers[u.type]) continue;
    const o = pin('u' + u.unit_id, `pin unit s-${u.status}`); o.lat = u.lat; o.lng = u.lon;
    o.el.innerHTML = `<i>${UGLYPH[u.type]}</i><span class="lab">${esc(u.unit_id)} · ${u.status.replace('_', ' ')}</span>`;
    showTip(o.el.querySelector('i'), `<b>${esc(u.name)}</b><br><span>${esc(u.status.replace('_', ' '))}${u.case_id ? ' · ' + esc(u.case_id) : ''}${u.eta_remaining_min != null ? ' · ' + u.eta_remaining_min + ' min left' : ''}<br>km ${u.chainage_km.toFixed(1)} ${esc(CW[u.carriageway])}<br>SIMULATED position · base site ASSUMED</span>`);
    out.push(o);
  }
  return out;
}

function paintGlobe() {
  const paths = [];
  const C = S.corridor;
  paths.push({pts: C.lines.pune_bound, color: 'rgba(120,180,255,.95)', w: 2.5});
  paths.push({pts: C.lines.mumbai_bound, color: 'rgba(255,170,110,.95)', w: 2.5});
  if (layers.coverage && covData && covData.available) {
    const L = C.lines;
    for (const sg of covData.segments) {
      const line = L[sg.cw === 'pune_bound' ? 'pune_bound' : 'mumbai_bound'];
      const i = Math.min(line.length - 2, Math.round(sg.km / 0.5));
      const col = sg.eta <= 10 ? 'rgba(94,224,160,.9)' : sg.eta <= 20 ? 'rgba(255,179,64,.9)' : 'rgba(255,92,77,.9)';  // ambulance ETA: green <= 10, amber 10-20, red > 20 min
      paths.push({pts: [line[i], line[i + 1]], color: col, w: 7});
    }
  }
  for (const u of S.units) if (u.route && u.route.length > 1 && layers[u.type]) paths.push({pts: u.route, color: u.type === 'ambulance' ? 'rgba(255,255,255,.95)' : 'rgba(255,179,64,.9)', w: 4, dash: u.status === 'dispatched' ? 0.02 : 0});
  world.pathsData(paths);
  world.htmlElementsData(pinData());
  const vis = S.cases.filter((c) => layers[caseKey(c)] && c.status !== 'false_alarm' || (c.status === 'false_alarm' && layers.done));
  const rings = vis.filter((c) => c.status === 'provisional' || c.status === 'confirmed').map((c) => ({lat: c.lat, lng: c.lon, rgb: hex(SEV[c.severity.toUpperCase()] || SEV.CRITICAL), r: 0.12, period: 1800}));
  for (const v of S.volunteer_alerts) rings.push({lat: S.cases.find((c) => c.case_id === v.case_id)?.lat ?? 0, lng: S.cases.find((c) => c.case_id === v.case_id)?.lon ?? 0, rgb: '94,224,160', r: 0.25, period: 2600});
  world.ringsData(rings);
}

// ---------- api ----------
async function api(path, body) {
  const r = await fetch('/api/' + path, body === undefined ? {} : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  return r.json();
}
async function act(path, body) {
  if (busy || demoOn()) return;  // the demo owns the clock while it runs, so manual clicks cannot change its course
  setBusy(true);
  const before = S ? S.investigations.length : 0, ids = new Set(S ? S.cases.map((c) => c.case_id) : []);
  try {
    S = await api(path, body);
    const newCase = S.cases.find((c) => !ids.has(c.case_id));
    if (path === 'inject' && newCase) { tab = 'incidents'; fresh = true; fly(newCase.lat, newCase.lon, 0.03); }
    if (S.investigations.length > before && path === 'inject') { fresh = true; tab = 'trace'; }
    if (path === 'reset') { tab = 'incidents'; world.pointOfView(HOME, 1000); }
  } finally { setBusy(false); render(); if (dash.open) renderDash(); }
}
function setBusy(b) {
  busy = b;
  document.querySelectorAll('.dock button').forEach((el) => (el.disabled = b && el.id !== 'btn-auto'));
  $('#btn-tick').textContent = b ? 'Working…' : 'Advance 1 min';
}

// ---------- render ----------
function render() {
  $('#tick').textContent = `${S.clock_hm} IST${S.night ? ' · night' : ''} · +${S.tick} min`;
  $('#retrieval').textContent = 'RAG · ' + S.retrieval;
  $('#rengine').textContent = 'rules · ' + S.rules_engine;
  const k = S.kpis;
  $('#stats').innerHTML = [
    ['Active cases', k.active_cases, k.active_cases ? 'hot' : ''], ['Units free', `${k.units_free}/${k.units_total}`, ''],
    ['Median time to scene', k.median_time_to_scene == null ? '–' : k.median_time_to_scene + ' min', ''],
    ['Median crash to care', k.median_crash_to_care == null ? '–' : k.median_crash_to_care + ' min', ''],
    ['Capable hospital ≤ 60 min', k.pct_capable_within_60 == null ? '–' : k.pct_capable_within_60 + '%', ''],
  ].map(([l, n, c]) => `<div class="stat ${c}"><div class="n">${n}</div><div class="l">${l}</div></div>`).join('');
  if (!S.scenarios.some((e) => e.event_id === picked)) picked = S.scenarios.length ? S.scenarios[0].event_id : null;
  paintMenu();
  $('#btn-inject').disabled = busy || !S.scenarios.length;
  const st = S.settings;
  $('#e3mode').innerHTML = st.e3_modes.map((m) => `<button data-m="${m}" class="${m === st.e3_mode ? 'on' : ''}" title="${esc(st.e3_mode_labels[m])}">${m === 'unstable_only' ? 'unstable only' : m}</button>`).join('');
  $('#e3note').textContent = st.e3_mode === 'unstable_only' ? 'pending clinician review' : st.e3_mode === 'off' ? 'not clinically reviewed' : 'as drafted';
  $('#engine').innerHTML = S.engines.map((e) => `<button data-e="${e}" class="${e === S.engine ? 'on' : ''}">${ENGINE_LABEL[e]}</button>`).join('');
  document.querySelectorAll('#tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
  paintLayers(); paintGlobe(); pane();
}

function paintLayers() {
  const cnt = (k) => k in {prov:1, conf:1, done:1} ? S.cases.filter((c) => caseKey(c) === k).length
    : ['ambulance','patrol','crane','fire_service'].includes(k) ? S.units.filter((u) => u.type === k).length : k === 'hospitals' ? S.hospitals.length : null;
  $('#layers').innerHTML = '<span class="lt">Show</span>' + LAYER_DEFS.map((d) => {
    if (d === null) return '<span class="lsep"></span>';
    const n = cnt(d[0]);
    return `<button class="chipbtn ${layers[d[0]] ? 'on' : ''} ${n === 0 ? 'zero' : ''}" data-k="${d[0]}">${d[2] ? `<i style="background:${d[2]}"></i>` : ''}${d[1]}${n == null ? '' : `<em>${n}</em>`}</button>`;
  }).join('');
}

function pane() {
  const el = $('#pane');
  if (tab === 'incidents') el.innerHTML = incidents();
  else if (tab === 'trace') el.innerHTML = trace();
  else policyPane(el);
  fresh = false;
}

function goldenHtml(c) {
  const m = Math.round(c.golden_clock_min);
  return `<span class="gh ${c.golden_clock_running ? 'run' : ''}">${c.golden_clock_running ? '⏱ ' : '✔ '}${m} min${m > 60 ? ' (over the golden hour)' : ''}</span>`;
}
function incidents() {
  const list = S.cases.filter((c) => layers[caseKey(c)]);
  const cards = list.length ? [...list].reverse().map((c) => `
    <div class="inc" data-fly="${c.lat},${c.lon}">
      <div class="row"><span class="sev" style="background:${SEV[c.severity.toUpperCase()]};box-shadow:0 0 12px ${SEV[c.severity.toUpperCase()]}"></span><h4>${esc(c.case_id)} · ${esc(c.crash_type.replace('_', ' '))}</h4>
        ${c.provisional ? '<span class="tag badge-prov">PROVISIONAL</span>' : `<span class="tag ${c.status === 'confirmed' ? 'ok' : ''}">${esc(STAT_LABEL[c.status])}</span>`}
        ${c.possible_duplicate ? '<span class="tag warn">possible duplicate</span>' : ''}</div>
      <div class="meta">km ${c.chainage_km.toFixed(1)} ${esc(CW[c.carriageway])}${c.carriageway_unconfirmed ? ' (carriageway unconfirmed)' : ''} · ${esc(c.severity)} · ${c.casualties_reported} casualt${c.casualties_reported === 1 ? 'y' : 'ies'} · ${esc(c.sources_label)}</div>
      <div class="meta">${goldenHtml(c)} ${c.target_hospital_name ? ' → ' + esc(c.target_hospital_name) : ''}</div>
      <div class="meta">${c.simulated ? '<span class="tag warn">SIMULATED INPUT</span> ' : ''}<span class="tag">${esc(c.location_method.replace('_', ' '))} ±${Math.round(c.accuracy_m)} m</span> ${c.trust_flag ? '<span class="tag red">low trust flag</span>' : ''}</div>
      <div class="rules">${c.rules_fired.map((r) => `<span class="rchip">${esc(r)}</span>`).join('')}</div></div>`).join('')
    : `<div class="empty"><b>No cases</b>No crash alarms are open.<br>Advance the clock, inject a scenario, or use Intake.</div>`;
  const log = S.audit.length ? S.audit.slice(0, 10).map((a) => `<div class="log"><span class="tag ice">${esc(a.action)}</span><b>${esc(a.time)} ${esc(a.case_id)}</b><span>${esc(a.details)}</span></div>`).join('') : '';
  const ops = S.operator_queue.length ? S.operator_queue.slice(-4).reverse().map((q) => `<div class="log"><span class="tag warn">OPERATOR</span><span>${esc(q.reason)}</span></div>`).join('') : '';
  return `<div class="eyebrow">Cases</div>${cards}${ops ? `<div class="eyebrow">Needs a human</div>${ops}` : ''}${log ? `<div class="eyebrow">Audit log (simulated clock)</div>${log}` : ''}`;
}

const SEARCHY = new Set(['search_policy', 'evaluate_rules']);
function trace() {
  if (!S.investigations.length) return `<div class="empty"><b>No decisions yet</b>When an alarm arrives the engine merges it, triages it with decision tables and cites the rule that fired. Every step is recorded here.</div>`;
  return S.investigations.map((inv, idx) => {
    const risk = (inv.risk_level || '').toUpperCase();
    const steps = inv.steps.map((s, i) => {
      const search = SEARCHY.has(s.tool), rej = s.observation && s.observation.status === 'error';
      const cls = rej ? 'err' : (search || ['rule_fired', 'merge_case', 'flag_trust'].includes(s.tool)) ? '' : 'act';
      let ob = '';
      if (search) {
        const r = s.observation.results || [];
        ob = `<div class="ob">${r.length} rule${r.length === 1 ? '' : 's'} · ${esc(s.observation.backend || '')}</div><div class="chips">${r.map((h) => `<span class="chip" title="${esc(h.text)}">${esc(h.rule_id)}</span>`).join('')}</div>`;
      } else if (s.tool === 'rule_fired') ob = `<div class="ob">Rule ${esc(s.args.rule_id)} · ${esc(s.args.table)}</div>`;
      else if (s.tool === 'merge_case' || s.tool === 'flag_trust') ob = `<div class="ob">${esc(s.observation.result || 'noted')}</div>`;
      else ob = `<div class="ob">${rej ? 'Rejected by guardrail: ' + esc(s.observation.message) : 'Applied'}</div>`;
      const delay = fresh && idx === 0 ? `style="animation-delay:${i * 90}ms"` : 'style="animation-duration:.01s"';
      const call = (search || s.tool === 'rule_fired' || s.tool === 'merge_case') ? '' : `<code class="call">${esc(s.tool)}(${esc(JSON.stringify(s.args).slice(0, 140))})</code>`;
      return `<div class="st ${cls}" ${delay}><div class="th">${esc(s.thought)}</div>${call}${ob}</div>`;
    }).join('');
    return `<div class="inv"><div class="hd"><h3>${esc(inv.event.type)}</h3>
      <span class="tag ${risk === 'MINOR' ? 'ice' : 'red'}">${esc(inv.risk_level)}</span>
      <span class="tag">${esc(inv.clock)} · ${esc(inv.brain)}</span>${inv.simulated ? '<span class="tag warn">SIMULATED</span>' : ''}
      <span class="tag e3" title="${esc(inv.e3_mode_label || '')}">E3 mode: ${esc(inv.e3_mode || '?')}${inv.e3_mode === 'unstable_only' ? ' · pending clinician review' : ''}</span></div>
      <div class="summary">${esc(inv.summary)}</div><div class="tl">${steps}</div></div>${idx < S.investigations.length - 1 ? '<div class="eyebrow">Earlier</div>' : ''}`;
  }).join('');
}

async function policyPane(el) {
  el.innerHTML = `<div class="search"><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="rgba(235,240,255,.5)" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
    <input id="q" placeholder="Ask the protocol knowledge base…" value="${esc(query)}" autocomplete="off"></div><div id="res"></div>`;
  const input = $('#q'), res = $('#res');
  const run = async () => {
    query = input.value;
    const d = query.trim() ? await api('search', {query}) : await api('policies');
    const rows = query.trim() ? d.results : d.rules.map((r) => ({rule_id: r.id, text: r.text, score: null}));
    res.innerHTML = `<div class="eyebrow">${query.trim() ? `Top matches · ${esc(d.backend)}` : 'Protocol rules'}</div>` +
      rows.map((h) => `<div class="rule"><span class="id">${esc(h.rule_id)}</span><span>${esc(h.text)}</span>${h.score == null ? '' : `<span class="sc">${h.score.toFixed(2)}</span>`}</div>`).join('');
  };
  let t; input.addEventListener('input', () => { clearTimeout(t); t = setTimeout(run, 220); });
  run();
}

// ---------- case table (modal) ----------
const dash = {open: false, status: 'all', q: '', expanded: new Set()};
const clk = (iso) => iso.slice(11, 16);
function openCases() { dash.open = true; $('#dash').hidden = false; renderDash(); }
function closeDash() { dash.open = false; $('#dash').hidden = true; }
function renderDash() {
  const cs = S.cases;
  $('#dhead').innerHTML = `<div class="t"><div class="kind">Case table · one row per case · simulated clock ${esc(S.clock_hm)}</div><h2>Cases</h2><div class="sub">${cs.length} total · expand a row for the full timeline with the rule behind each step</div></div><button class="xbtn" id="dash-x" aria-label="Close">×</button>`;
  const n = (f) => cs.filter(f).length;
  $('#dkpis').innerHTML = [['Open', n((c) => ['provisional','confirmed'].includes(c.status)), ''], ['Provisional', n((c) => c.status === 'provisional'), ''], ['Confirmed', n((c) => c.status === 'confirmed'), ''],
    ['Mass casualty', n((c) => c.severity === 'Mass casualty'), 'hot'], ['False alarms', n((c) => c.status === 'false_alarm'), ''], ['Closed', n((c) => c.status === 'closed'), '']]
    .map(([l, v, c]) => `<div class="dk ${c}"><div class="n">${v}</div><div class="l">${l}</div></div>`).join('');
  $('#dtools').innerHTML = `<label class="dsearch"><input id="dq" placeholder="Search case, rule, hospital…" value="${esc(dash.q)}" autocomplete="off"></label>
    <div class="grp" id="dstatus">${[['all','All'],['provisional','Provisional'],['confirmed','Confirmed'],['false_alarm','False alarm'],['closed','Closed']].map(([v, l]) => `<button data-v="${v}" class="${dash.status === v ? 'on' : ''}">${l}</button>`).join('')}</div><span class="cnt" id="dcnt"></span>`;
  renderTable();
}
function renderTable() {
  const q = dash.q.trim().toLowerCase();
  const rows = S.cases.filter((c) => (dash.status === 'all' || c.status === dash.status) && (!q || `${c.case_id} ${c.rules_fired.join(' ')} ${c.target_hospital_name || ''} ${c.crash_type}`.toLowerCase().includes(q)));
  const head = ['Case', 'Status', 'Severity', 'Crash', 'Location', 'Cas.', 'Sources', 'Rules fired', 'Hospital', 'Crash→care', 'Units'].map((h) => `<th>${h}</th>`).join('');
  const body = rows.map((c) => {
    const open = dash.expanded.has(c.case_id);
    const tl = open ? `<tr class="xrow"><td colspan="11"><div class="tlwrap">${c.timeline.map((t) => `<div class="tlrow"><b>${esc(clk(t.t))}</b><span>${esc(t.text)}${t.rule ? `<em>${esc(t.rule)}</em>` : ''}</span></div>`).join('')}</div></td></tr>` : '';
    return `<tr class="row ${open ? 'open' : ''}" data-id="${c.case_id}"><td class="id">${esc(c.case_id)}</td><td>${c.provisional ? '<span class="tag badge-prov">PROVISIONAL</span>' : esc(STAT_LABEL[c.status])}${c.possible_duplicate ? ' <span class="tag warn">dup?</span>' : ''}</td>
      <td>${esc(c.severity)}</td><td>${esc(c.crash_type.replace('_', ' '))}</td><td>km ${c.chainage_km.toFixed(1)} ${esc(CW[c.carriageway])}<small style="display:block;color:var(--fg3)">${esc(c.digipin)}</small></td>
      <td>${c.casualties_reported}</td><td>${esc(c.sources_label)}</td><td>${c.rules_fired.map((r) => `<span class="rchip">${esc(r)}</span>`).join(' ')}</td>
      <td>${esc(c.target_hospital_name || '–')}</td><td>${c.golden_hour.crash_to_care == null ? (c.golden_clock_running ? Math.round(c.golden_clock_min) + ' min …' : '–') : Math.round(c.golden_hour.crash_to_care) + ' min'}</td><td class="m">${esc(c.assigned_units.join(', '))}</td></tr>${tl}`;
  }).join('');
  $('#dtable').innerHTML = rows.length ? `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>` : '<div class="empty"><b>No cases</b>Inject a scenario or post a call from Intake.</div>';
  $('#dcnt').textContent = `${rows.length} of ${S.cases.length}`;
}
$('#dash').addEventListener('click', (e) => {
  if (e.target.id === 'scrim' || e.target.closest('#dash-x')) return closeDash();
  const gs = e.target.closest('#dstatus button'); if (gs) { dash.status = gs.dataset.v; return renderDash(); }
  const row = e.target.closest('tr.row'); if (row) { const id = row.dataset.id; dash.expanded.has(id) ? dash.expanded.delete(id) : dash.expanded.add(id); renderTable(); }
});
$('#dash').addEventListener('input', (e) => { if (e.target.id === 'dq') { dash.q = e.target.value; renderTable(); } });

// ---------- operator intake ----------
const opts = (el, list) => { $(el).innerHTML = list.map((v) => `<option value="${v}">${v.replace('_', ' ')}</option>`).join(''); };
opts('#f-type', CRASH); ['#f-trapped', '#f-fire', '#f-unresp', '#f-walk'].forEach((s) => opts(s, ['unknown', 'yes', 'no']));
const openIntake = () => { $('#intake').hidden = false; };
const closeIntake = () => { $('#intake').hidden = true; };
$('#btn-intake').onclick = openIntake; $('#intake-x').onclick = closeIntake; $('#iscrim').onclick = closeIntake;
$('#f-parse').onclick = async () => {
  const r = await api('parse', {free_text: $('#f-text').value});
  $('#f-parse-note').textContent = `${ENGINE_LABEL[r.backend] || r.backend}: ${r.note}`;
  const f = r.fields || {};
  if (f.crash_type) $('#f-type').value = f.crash_type;
  if (typeof f.casualties_reported === 'number') $('#f-cas').value = f.casualties_reported;
  if (f.vehicles && f.vehicles.length) $('#f-veh').value = f.vehicles.join(', ');
  if (f.trapped) $('#f-trapped').value = f.trapped; if (f.fire) $('#f-fire').value = f.fire; if (f.unresponsive) $('#f-unresp').value = f.unresponsive; if (f.all_walking) $('#f-walk').value = f.all_walking;
};
$('#iform').addEventListener('submit', async (e) => {
  e.preventDefault();
  const body = {source: 'call_ticket', location: {method: 'operator_chainage', chainage_km: Number($('#f-km').value), carriageway: $('#f-cw').value || null, accuracy_m: 500},
    payload: {crash_type: $('#f-type').value, vehicles: $('#f-veh').value.split(',').map((s) => s.trim()).filter(Boolean), casualties_reported: Number($('#f-cas').value),
      trapped: $('#f-trapped').value, fire: $('#f-fire').value, unresponsive: $('#f-unresp').value, all_walking: $('#f-walk').value, operator_id: 'op-ui', free_text: $('#f-text').value || undefined}};
  const r = await fetch('/api/events', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const d = await r.json();
  if (!r.ok) { $('#f-result').textContent = 'Rejected: ' + JSON.stringify(d.detail).slice(0, 120); return; }
  $('#f-result').textContent = `${d.merged ? 'Merged into' : 'Opened'} ${d.case_id} · ${d.severity} · rules ${d.rules_fired.join(', ') || '–'}`;
  S = d.state; tab = 'trace'; fresh = true; render(); const c = S.cases.find((x) => x.case_id === d.case_id); if (c) fly(c.lat, c.lon, 0.03);
});

// ---------- events ----------
$('#layers').addEventListener('click', async (e) => {
  const b = e.target.closest('.chipbtn'); if (!b) return;
  layers[b.dataset.k] = !layers[b.dataset.k];
  try { localStorage.setItem(STORE, JSON.stringify(layers)); } catch {}
  if (b.dataset.k === 'coverage' && layers.coverage && !covAsked) { covAsked = true; covData = await api('coverage'); }
  render();
});
$('#tabs').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) { tab = b.dataset.tab; render(); } });
$('#pane').addEventListener('click', (e) => { const c = e.target.closest('[data-fly]'); if (c) { const [la, ln] = c.dataset.fly.split(',').map(Number); fly(la, ln); } });
$('#btn-tick').onclick = () => act('tick', {});
$('#btn-inject').onclick = () => { if (picked) act('inject', {scenario_id: picked}); };
$('#btn-cases').onclick = openCases;

function paintMenu() {
  const cur = S.scenarios.find((e) => e.event_id === picked);
  $('#pick-label').textContent = cur ? `${cur.event_id} · ${cur.type}` : 'No scenarios left';
  const q = $('#msearch').value.trim().toLowerCase();
  const rows = S.scenarios.filter((e) => `${e.type} ${e.region} ${e.location}`.toLowerCase().includes(q));
  $('#mlist').innerHTML = rows.length ? rows.map((e) => `<button class="mi ${e.event_id === picked ? 'on' : ''}" data-id="${e.event_id}" title="${esc(e.summary)}">
      <span class="sev" style="background:#FF5C4D"></span><span class="mt">${esc(e.event_id)} · ${esc(e.type)}</span><span class="mr">${esc(e.location)}</span></button>`).join('')
    : '<div class="mnone">No matches</div>';
}
const menu = $('#menu');
const closeMenu = () => { menu.hidden = true; };
$('#pick-btn').onclick = (e) => { e.stopPropagation(); menu.hidden = !menu.hidden; if (!menu.hidden) { $('#msearch').value = ''; paintMenu(); $('#msearch').focus(); } };
$('#msearch').addEventListener('input', paintMenu);
$('#msearch').addEventListener('keydown', (e) => { if (e.key === 'Escape') closeMenu(); if (e.key === 'Enter') { const f = $('#mlist .mi'); if (f) f.click(); } });
$('#mlist').addEventListener('click', (e) => { const b = e.target.closest('.mi'); if (!b) return; picked = b.dataset.id; closeMenu(); paintMenu(); });
menu.addEventListener('click', (e) => e.stopPropagation());
document.addEventListener('click', closeMenu);
addEventListener('keydown', (e) => { if (e.key === 'Escape') { if (dash.open) closeDash(); closeIntake(); } });
let auto = null;
$('#btn-auto').onclick = () => {
  if (auto) { clearInterval(auto); auto = null; } else { auto = setInterval(() => { if (!busy) act('tick', {}); }, 1000); if (!busy) act('tick', {}); }  // Auto = 1 tick (1 simulated minute) per second
  $('#btn-auto').classList.toggle('on', !!auto);
  $('#btn-auto').textContent = auto ? 'Auto · on' : 'Auto';
};
$('#btn-reset').onclick = () => act('reset', {});
$('#e3mode').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) act('settings', {e3_mode: b.dataset.m}); });
$('#engine').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) act('engine', {engine: b.dataset.e}); });

// ---------- demo mode (button or ?demo=1): deterministic, fixed pace ----------
// Each scenario starts from a reset, so the run never depends on what happened before; the simulator itself is deterministic.
const DEMO = [
  {id: 'S1', ticks: 26, caption: 'S1 · Night head-on, driver trapped · a second caller 3 min later is merged into the same case (M1)'},
  {id: 'S3', ticks: 19, caption: 'S3 · Phone crash alert, nobody speaks · dispatch without waiting (P1)'},
  {id: 'S4', ticks: 11, caption: 'S4 · AIS-140 panic, contact does not answer (P2) → patrol first (P3) → false alarm (P6)'},
];
const DEMO_MS = 1500;  // 1 simulated minute per 1.5 s
let demoRun = 0;
function demoOn() { return $('#btn-demo').classList.contains('on'); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
function demoBanner(text) {
  let b = $('#demobar');
  if (!b) { b = document.createElement('div'); b.id = 'demobar'; document.body.appendChild(b); }
  b.hidden = !text; b.innerHTML = text ? `<b>DEMO</b><span>${esc(text)}</span><em>SIMULATED INPUT</em>` : '';
}
async function runDemo() {
  const me = ++demoRun;
  if (auto) $('#btn-auto').click();
  $('#btn-demo').classList.add('on'); $('#btn-demo').textContent = '■ Stop demo';
  const live = () => me === demoRun;
  try {
    for (let k = 0; k < DEMO.length && live(); k++) {
      const sc = DEMO[k];
      demoBanner(`${k + 1}/${DEMO.length} · ${sc.caption}`);
      S = await api('reset', {}); tab = 'incidents'; render();
      await sleep(600); if (!live()) break;
      const before = S.investigations.length;
      S = await api('inject', {scenario_id: sc.id});
      const c = S.cases[S.cases.length - 1];
      if (c) fly(c.lat, c.lon, 0.014);
      if (S.investigations.length > before) { tab = 'trace'; fresh = true; }
      render();
      for (let t = 0; t < sc.ticks && live(); t++) {
        await sleep(DEMO_MS); if (!live()) break;
        const n = S.investigations.length;
        S = await api('tick', {});
        if (S.investigations.length > n) { tab = 'trace'; fresh = true; }
        render(); if (dash.open) renderDash();
      }
      await sleep(2500);
    }
    if (live()) demoBanner('Demo complete · S2 (mass casualty) is still available from the scenario menu');
  } finally {
    if (live()) { $('#btn-demo').classList.remove('on'); $('#btn-demo').textContent = '▶ Demo'; demoRun++; setTimeout(() => demoBanner(''), 6000); }
  }
}
$('#btn-demo').onclick = () => {
  if ($('#btn-demo').classList.contains('on')) { demoRun++; $('#btn-demo').classList.remove('on'); $('#btn-demo').textContent = '▶ Demo'; demoBanner(''); }
  else runDemo();
};

api('state').then(async (s) => { S = s; if (layers.coverage) { covAsked = true; covData = await api('coverage'); } render(); if (new URLSearchParams(location.search).get('demo') === '1') runDemo(); });
})();
