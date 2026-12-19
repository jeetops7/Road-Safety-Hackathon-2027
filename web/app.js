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
const LAYER_GROUPS = [['Cases', [['prov','Provisional','#FFB340'], ['conf','Confirmed','#FF5C4D'], ['done','Closed','#8A93A6']]],
  ['Units', [['ambulance','Ambulance'], ['patrol','Patrol'], ['crane','Crane'], ['fire_service','Fire']]],
  [null, [['hospitals','Hospitals']]]];
const DEV = new URLSearchParams(location.search).get('dev') === '1';  // ?dev=1 shows developer switches (report parser)
if (DEV) document.body.classList.add('dev');
const caseKey = (c) => (c.status === 'provisional' ? 'prov' : c.status === 'confirmed' ? 'conf' : 'done');
let S = null, picked = null, tab = 'incidents', fresh = false, busy = false, query = '', covData = null, covAsked = false;
const pins = new Map();
const BUSY = new Map([['dispatched', 'en route'], ['on_scene', 'on scene'], ['transporting', 'to hospital']]);
const is108 = (u) => !!u.backup_108 || u.unit_id === 'AMB-108';
const shortUnit = (u) => (u.backup_108 ? '108 ' + (u.name.split(', ')[1] || '').split(' (')[0] : u.unit_id === 'AMB-108' ? '108 ambulance' : u.name.split(' (')[0]);
const caseLabel = (id) => 'Case ' + String(id).replace(/^CASE-/, '');
const FAM = {T: 'Triage', P: 'Provisional', E: 'Escalation', H: 'Hospital', M: 'Merge'};
const rchip = (r) => `<span class="rchip f-${esc(String(r)[0])}" title="${esc(FAM[String(r)[0]] || '')} rule">${esc(r)}</span>`;
const plain = (t) => String(t ?? '').replace(/->/g, '→').replace(/CASE-(\d+)/g, 'Case $1');

// ---------- globe: starts over the expressway ----------
const HOME = {lat: 18.78, lng: 73.50, altitude: 0.0165};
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
const fit = () => world.width(Math.round(innerWidth * 1.09)).height(innerHeight);
// panels sit under the header, which can wrap to two lines on narrow screens
const hdrObs = new ResizeObserver(() => document.documentElement.style.setProperty('--hdr', Math.round($('#hbar').getBoundingClientRect().bottom) + 'px'));
hdrObs.observe($('#hbar'));  // the globe is shifted 9vw left (CSS); widen it so no strip is left uncovered
addEventListener('resize', fit); fit();
document.body.classList.add('near', 'mid');

const tip = $('#tip');
addEventListener('mousemove', (e) => { tip.style.left = Math.min(e.clientX + 18, innerWidth - 300) + 'px'; tip.style.top = (e.clientY > innerHeight - 160 ? e.clientY - 18 - tip.offsetHeight : e.clientY + 18) + 'px'; });  // flip above near the bottom edge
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
    o.el.innerHTML = `<i>H</i><span class="lab">${esc(h.name.length > 34 ? h.name.slice(0, 32) + '…' : h.name)}</span>`;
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
  for (const c of S.cases) {
    if (!(c.status === 'provisional' || c.status === 'confirmed') || !layers[caseKey(c)]) continue;
    const o = pin('c' + c.case_id, `pin scene ${c.status} keep`); o.lat = c.lat; o.lng = c.lon; o.prio = 0;
    o.el.innerHTML = `<i>!</i><span class="lab">${esc(caseLabel(c.case_id))}</span>`;
    showTip(o.el.querySelector('i'), `<b>${esc(caseLabel(c.case_id))}</b><br><span>${esc(STAT_LABEL[c.status])} · ${esc(c.severity)}<br>km ${c.chainage_km.toFixed(1)} ${esc(CW[c.carriageway])}<br>SIMULATED INPUT</span>`);
    out.push(o);
  }
  for (const u of S.units) {
    if (!layers[u.type]) continue;
    const engaged = BUSY.has(u.status);
    const o = pin('u' + u.unit_id, `pin unit s-${u.status}${is108(u) ? ' b108' : ''}${engaged ? ' keep' : ''}`); o.lat = u.lat; o.lng = u.lon; o.prio = u.status === 'on_scene' ? 1 : u.status === 'transporting' ? 2 : u.type === 'ambulance' ? 3 : 4;
    o.el.innerHTML = `<i>${is108(u) ? '108' : UGLYPH[u.type]}</i><span class="lab">${esc(shortUnit(u))}${engaged ? ' · ' + BUSY.get(u.status) : ''}</span>`;
    showTip(o.el.querySelector('i'), `<b>${esc(u.name)}</b><br><span>${esc(u.status.replace('_', ' '))}${u.case_id ? ' · ' + esc(u.case_id) : ''}${u.eta_remaining_min != null ? ' · ' + u.eta_remaining_min + ' min left' : ''}<br>km ${u.chainage_km.toFixed(1)} ${esc(CW[u.carriageway])}<br>SIMULATED position · base site ASSUMED</span>`);
    out.push(o);
  }
  return out;
}

// Keep only non-overlapping labels: scene first, then on-scene, transporting, en-route units. Others show on hover.
function declutter() {
  const shown = [];
  const els = [...pins.values()].filter((o) => o.el.isConnected && o.el.classList.contains('keep')).sort((a, b) => (a.prio ?? 9) - (b.prio ?? 9));
  for (const o of els) {
    const lab = o.el.querySelector('.lab'); if (!lab) continue;
    const clash = (r) => shown.some((q) => !(r.right + 4 < q.left || r.left - 4 > q.right || r.bottom + 2 < q.top || r.top - 2 > q.bottom));
    o.el.classList.remove('flip');  // hidden labels keep their layout (visibility), so they measure the same
    let r = lab.getBoundingClientRect();
    if (!r.width) continue;
    if (clash(r)) { o.el.classList.add('flip'); r = lab.getBoundingClientRect(); }  // try the left side first
    const hit = clash(r);
    if (hit) o.el.classList.remove('flip');
    o.el.classList.toggle('hidelab', hit);
    if (!hit) shown.push(r);
  }
}
setInterval(declutter, 250);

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
  const k = S.kpis;
  $('#stats').innerHTML = [
    ['Active cases', k.active_cases, k.active_cases ? 'hot' : ''], ['Units free', `${k.units_free}/${k.units_total}`, ''],
    ['Median time to scene', k.median_time_to_scene == null ? null : k.median_time_to_scene + ' min', '', '(this session)'],
    ['Median crash to care', k.median_crash_to_care == null ? null : k.median_crash_to_care + ' min', '', '(this session)'],
    ['Capable hospital ≤ 60 min', k.pct_capable_within_60 == null ? null : k.pct_capable_within_60 + '%', '', '(this session)'],
  ].map(([l, n, c, sub]) => `<div class="stat ${c}"><div class="n ${n == null ? 'nd' : ''}">${n == null ? 'No data yet' : n}</div><div class="l">${l}${sub ? `<small>${sub}</small>` : ''}</div></div>`).join('');
  if (!S.scenarios.some((e) => e.event_id === picked)) picked = S.scenarios.length ? S.scenarios[0].event_id : null;
  paintMenu();
  $('#btn-inject').disabled = busy || !S.scenarios.length;
  const st = S.settings;
  $('#e3mode').innerHTML = st.e3_modes.map((m) => `<button data-m="${m}" class="${m === st.e3_mode ? 'on' : ''}" title="${esc(st.e3_mode_labels[m])}">${m === 'unstable_only' ? 'unstable only' : m}</button>`).join('');
  $('#engine').innerHTML = S.engines.map((e) => `<button data-e="${e}" class="${e === S.engine ? 'on' : ''}">${ENGINE_LABEL[e]}</button>`).join('');
  document.querySelectorAll('#tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
  paintLayers(); paintGlobe(); pane();
}

function paintLayers() {
  const cnt = (k) => k in {prov:1, conf:1, done:1} ? S.cases.filter((c) => caseKey(c) === k).length
    : ['ambulance','patrol','crane','fire_service'].includes(k) ? S.units.filter((u) => u.type === k).length : k === 'hospitals' ? S.hospitals.length : null;
  const chip = (d) => { const n = cnt(d[0]); return `<button class="chipbtn ${layers[d[0]] ? 'on' : ''} ${n === 0 ? 'zero' : ''}" data-k="${d[0]}" aria-pressed="${!!layers[d[0]]}">${d[2] ? `<i style="background:${d[2]}"></i>` : ''}${d[1]}${n == null ? '' : `<em>${n}</em>`}</button>`; };
  $('#layers').innerHTML = LAYER_GROUPS.map(([label, defs]) => `<div class="lgrp">${label ? `<span class="lt">${label}</span>` : ''}${defs.map(chip).join('')}</div>`).join('') +
    `<div class="lgrp"><button class="chipbtn cov ${layers.coverage ? 'on' : ''}" data-k="coverage" aria-pressed="${!!layers.coverage}">Coverage<span class="cleg"><i style="background:#5EE0A0"></i>≤10<i style="background:#FFB340"></i>10–20<i style="background:#FF5C4D"></i>&gt;20 min</span></button></div>`;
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
function caseCard(c) {
  const col = SEV[c.severity.toUpperCase()] || SEV.CRITICAL, open = c.status === 'provisional' || c.status === 'confirmed';
  return `<div class="inc ${open ? '' : 'done'}" data-fly="${c.lat},${c.lon}">
      <div class="row"><span class="sev" style="background:${col};box-shadow:0 0 10px ${col}"></span><h4>${esc(caseLabel(c.case_id))} · ${esc(c.crash_type.replace('_', ' '))}</h4>
        ${c.provisional ? '<span class="tag badge-prov">Provisional</span>' : `<span class="tag ${c.status === 'confirmed' ? 'ok' : ''}">${esc(STAT_LABEL[c.status])}</span>`}
        ${c.possible_duplicate ? '<span class="tag warn">possible duplicate</span>' : ''}</div>
      <div class="meta">km ${c.chainage_km.toFixed(1)} ${esc(CW[c.carriageway])}${c.carriageway_unconfirmed ? ' (carriageway unconfirmed)' : ''} · ${esc(c.severity)} · ${c.casualties_reported} casualt${c.casualties_reported === 1 ? 'y' : 'ies'} · ${esc(c.sources_label)}</div>
      ${open ? `<div class="meta">${goldenHtml(c)} ${c.target_hospital_name ? ' → ' + esc(c.target_hospital_name) : ''}</div>` : ''}
      <div class="meta">${c.simulated ? '<span class="tag warn">SIMULATED INPUT</span> ' : ''}<span class="tag">${esc(c.location_method.replace('_', ' '))} ±${Math.round(c.accuracy_m)} m</span> ${c.trust_flag ? '<span class="tag red">low trust flag</span>' : ''}</div>
      <div class="rules">${c.rules_fired.map(rchip).join('')}</div></div>`;
}
function incidents() {
  if (!S.cases.length) return `<div class="empty"><b>No cases yet</b>Press ▶ Demo, inject a scenario, or post a call from Intake.</div>`;
  const open = S.cases.filter((c) => c.status === 'provisional' || c.status === 'confirmed').reverse();
  const closed = S.cases.filter((c) => !(c.status === 'provisional' || c.status === 'confirmed')).reverse();
  const ops = S.operator_queue.length ? S.operator_queue.slice(-4).reverse().map((q) => `<div class="log"><span class="tag warn">Operator</span><span>${esc(plain(q.reason))}</span></div>`).join('') : '';
  const log = S.audit.length ? S.audit.slice(0, 8).map((a) => `<div class="log au"><span class="tag">${esc(a.action.replace(/_/g, ' '))}</span><b>${esc(a.time)} ${esc(caseLabel(a.case_id))}</b><span>${esc(plain(a.details))}</span></div>`).join('') : '';
  return `<div class="eyebrow">Open (${open.length})</div>${open.length ? open.map(caseCard).join('') : '<div class="none">No open cases.</div>'}
    <div class="eyebrow">Closed (${closed.length})</div>${closed.length ? closed.map(caseCard).join('') : '<div class="none">None closed yet.</div>'}
    ${ops ? `<div class="eyebrow">Needs a human</div>${ops}` : ''}${log ? `<div class="eyebrow">Audit log (simulated clock)</div>${log}` : ''}`;
}

// ---------- agent trace: one plain-English line per decision ----------
const SVG = (d) => `<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const ICON = {
  dispatch: SVG('<path d="M2 14V7h11v7M13 10h4l3 3v1h-7"/><circle cx="6" cy="17" r="2"/><circle cx="17" cy="17" r="2"/>'),
  hospital: SVG('<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M12 8v8M8 12h8"/>'),
  prealert: SVG('<path d="M6 16v-5a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 21h4"/>'),
  notify: SVG('<path d="M4 5h16v11H9l-5 4z"/>'),
  escalate: SVG('<path d="M12 3 2 20h20z"/><path d="M12 10v4M12 17v.5"/>'),
  merge: SVG('<path d="M6 3v6a4 4 0 0 0 4 4h8"/><path d="m15 10 3 3-3 3"/><path d="M6 21v-4"/>'),
  volunteers: SVG('<circle cx="9" cy="8" r="3"/><path d="M3 20a6 6 0 0 1 12 0"/><path d="M16 5.2a3 3 0 1 1 1 5.8M21 20a6 6 0 0 0-4-5.6"/>'),
  corridor: SVG('<path d="M8 3 5 21M16 3l3 18M12 5v2M12 11v2M12 17v2"/>'),
  release: SVG('<path d="M5 12h14M13 6l6 6-6 6"/>'),
  flag: SVG('<path d="M5 21V4h12l-2 4 2 4H5"/>'),
  rule: SVG('<circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2"/>'),
  need: SVG('<path d="M9 5h6M9 3h6v4H9z"/><rect x="5" y="5" width="14" height="16" rx="2"/><path d="M9 12h6M9 16h4"/>'),
};
const TOOL_KIND = {dispatch_unit: 'dispatch', select_hospital: 'hospital', prealert_hospital: 'prealert', notify_caller: 'notify', escalate_to_operator: 'escalate',
  merge_case: 'merge', alert_volunteers: 'volunteers', request_corridor: 'corridor', release_unit: 'release', flag_trust: 'flag', flag_carriageway: 'flag'};
const TRIGGER = {call_ticket: 'Call received', phone_crash: 'Phone crash alert', ais140_panic: 'AIS-140 panic button', app_sos: 'SOS app alert', crew_update: 'Crew update',
  'minute re-evaluation': 'Re-check'};
const RID = /^([TPEHM]\d)\b/;
const ruleOf = (st) => (st.args && st.args.rule_id) || (st.observation && st.observation.rule_id) || ((st.thought || '').match(RID) || [])[1] || null;

function traceCtx() {
  const seen = new Set();
  const U = (id) => {
    const u = S.units.find((x) => x.unit_id === id); if (!u) return id;
    const n = shortUnit(u);
    if (seen.has(id)) return n;
    seen.add(id); return `${n} (${id})`;
  };
  const H = (id) => { const h = S.hospitals.find((x) => x.hospital_id === id); return h ? h.name : id; };
  const clean = (t) => plain(String(t || '').replace(RID, '').replace(/^\s*(fired|checked)?\s*:?\s*/, '').replace(/\s*\((logged only)[^)]*\)/gi, '').replace(/\s*->\s*/g, ' → '))
    .replace(/\b((?:AMB|PAT|CRN|FIR|108)-[A-Z0-9]+)\b/g, (m) => U(m)).replace(/\bH\d{2}\b/g, (m) => H(m))
    .replace(/^hospital need H\d:\s*/i, 'Hospital needs: ').replace(/(\w)_(?=\w)/g, '$1 ').trim().replace(/^./, (ch) => ch.toUpperCase());
  return {U, H, clean};
}

function sentence(st, x, cid) {
  const a = st.args || {}, o = st.observation || {}, C = caseLabel(cid);
  const sim = !!o.logged_only || /logged only/i.test(st.thought || '');
  const r = (v) => Math.round(Number(v));
  if (o.status === 'error') return {text: `Refused by a guardrail: ${plain(o.message || st.thought)}`, sim: false, err: true};
  switch (st.tool) {
    case 'dispatch_unit': return {text: `${x.U(a.unit_id)} sent to ${C}, arriving in about ${r(a.eta_min ?? o.eta_min)} min`};
    case 'select_hospital': return {text: `Patient goes to ${o.name || x.H(a.hospital_id)}, about ${r(a.eta_min)} min from the scene${a.e3 ? '; stabilise there first, then transfer (E3)' : ''}`};
    case 'prealert_hospital': return {text: `${x.H(a.hospital_id)} pre-alerted so the trauma team is ready`};
    case 'notify_caller': return {text: `Caller told help is on the way: “${plain(a.message || '').slice(0, 90)}”`, sim: true};
    case 'request_corridor': return {text: `Traffic control asked to keep the lane clear at km ${Number(a.chainage_km).toFixed(0)}`, sim: true};
    case 'alert_volunteers': return {text: `Trained volunteers within ${a.radius_km ?? o.radius_km} km ahead of the scene alerted`, sim: true};
    case 'escalate_to_operator': return {text: `Handed to the operator: ${x.clean(a.reason).replace(/^./, (ch) => ch.toLowerCase())}`};
    case 'release_unit': return {text: `${x.U(a.unit_id)} released from ${C}`};
    case 'flag_trust': return {text: `Low reporter trust (${o.reporter_trust}): flagged for the operator; dispatch is not blocked`};
    case 'merge_case':
      if (o.result === 'new_case') return {text: `New case opened: no open case within 2 km / 15 min on this carriageway`};
      if (o.result === 'merged') { const m = (st.thought || '').match(/\(([^)]*)\)/); return {text: `Second report merged into ${C}${m ? ` (${plain(m[1]).replace(/ from Case \d+/, '')})` : ''}`}; }
      return {text: x.clean(st.thought)};
    default: return {text: x.clean(st.thought), sim};
  }
}

function decisions(inv, x) {
  const cid = inv.event.case_id, steps = inv.steps || [];
  const actionRules = new Set(steps.filter((s) => !['rule_fired', 'evaluate_rules', 'search_policy'].includes(s.tool)).map(ruleOf).filter(Boolean));
  const out = []; let pend = [], why = {};
  for (const st of steps) {
    if (st.tool === 'rule_fired') {
      const rid = ruleOf(st);
      if (rid && actionRules.has(rid)) { why[rid] = st; continue; }
      out.push({rules: [rid].filter(Boolean), kind: 'rule', text: x.clean(st.thought), details: [st]});
      continue;
    }
    if (st.tool === 'evaluate_rules' || st.tool === 'search_policy') { pend.push(st); continue; }
    const rid = ruleOf(st);
    const s2 = sentence(st, x, cid);
    const because = rid && why[rid] ? x.clean(why[rid].thought) : '';
    out.push({rules: [rid || (st.tool === 'merge_case' ? 'M1' : null)].filter(Boolean), kind: TOOL_KIND[st.tool] || 'rule', text: s2.text, sim: s2.sim, err: s2.err,
      because, details: [...(rid && why[rid] ? [why[rid]] : []), ...pend, st]});
    if (rid) delete why[rid];
    pend = [];
  }
  for (const st of pend) {  // lookups that did not lead to an action (e.g. hospital need re-checked, choice unchanged)
    const rids = [...new Set(((st.observation && st.observation.results) || []).map((h) => h.rule_id).filter((r) => RID.test(r)))];
    out.push({rules: rids.length ? rids : [ruleOf(st)].filter(Boolean), kind: /hospital need/i.test(st.thought) ? 'need' : 'hospital', text: x.clean(st.thought), details: [st]});
  }
  return out;
}

function detailsHtml(steps) {
  return `<details class="tdet"><summary>Details</summary>${steps.map((s) => `<div class="raw"><span>${esc(s.tool)}</span>(${esc(JSON.stringify(s.args))})${s.observation ? `<br>→ ${esc(JSON.stringify(s.observation).slice(0, 400))}` : ''}</div>`).join('')}</details>`;
}

function trace() {
  if (!S.investigations.length) return `<div class="empty"><b>No decisions yet</b>When an alarm arrives the engine merges it, triages it with decision tables and cites the rule behind every decision.</div>`;
  const legend = `<div class="flegend">${Object.entries(FAM).map(([k, v]) => `<span><span class="rchip f-${k}">${k}</span>${v}</span>`).join('')}</div>`;
  const engine = S.rules_engine === 'zen' ? 'ZEN' : 'fallback';
  const order = [], byCase = new Map();
  for (const inv of S.investigations) { const id = inv.event.case_id; if (!byCase.has(id)) { byCase.set(id, []); order.push(id); } byCase.get(id).push(inv); }
  const newest = S.investigations[0];
  return legend + order.map((cid) => {
    const invs = byCase.get(cid), c = S.cases.find((k) => k.case_id === cid), x = traceCtx();
    const mode = invs[0].e3_mode || S.settings.e3_mode;
    // build oldest first so a unit's first mention carries its id, then show newest first
    const body = [...invs].reverse().map((inv) => {
      const trig = (inv.event.type.split(' · ')[1] || '').split(' ');
      const label = TRIGGER[trig[0]] || TRIGGER[trig.join(' ')] || plain(trig.join(' '));
      const lines = decisions(inv, x).map((d, i) => `<div class="dl ${d.err ? 'err' : ''} ${fresh && inv === newest ? 'new' : ''}" style="${fresh && inv === newest ? `animation-delay:${i * 80}ms` : ''}">
          <span class="dic k-${d.kind}">${ICON[d.kind] || ICON.rule}</span>
          <div class="dm"><div class="dh">${d.rules.map(rchip).join('')}<span class="dt">${esc(inv.clock)}</span>${d.sim ? '<span class="simtag3" title="Logged only: no real message or request is sent">simulated</span>' : ''}</div>
          <div class="dx">${esc(d.text)}</div>${d.because ? `<div class="db">${esc(d.because)}</div>` : ''}${detailsHtml(d.details)}</div></div>`).join('');
      return `<div class="tev"><span>${esc(inv.clock)} · ${esc(label)}</span></div>${lines}`;
    }).reverse().join('');
    return `<section class="tcase"><div class="tch"><h3>${esc(caseLabel(cid))}</h3>${c ? `<span class="tag ${c.severity === 'Minor' ? 'ice' : 'red'}">${esc(c.severity)}</span><span class="tag">${esc(STAT_LABEL[c.status])}</span>` : ''}<span class="tag warn">SIMULATED</span></div>
      <div class="tmeta">Rules engine: ${engine} · E3 mode: ${esc(mode.replace('_', ' '))}${mode === 'unstable_only' ? ' <span class="tag e3">pending clinician review</span>' : ''}</div>${body}</section>`;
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
      <td>${c.casualties_reported}</td><td>${esc(c.sources_label)}</td><td>${c.rules_fired.map(rchip).join(' ')}</td>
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

// ---------- legend (bottom-left, collapsible) and the E3 info tip ----------
const LEG_KEY = 'crash.legend';
function paintLegend() {
  const open = localStorage.getItem(LEG_KEY) !== 'closed';
  const sym = (cls, g) => `<span class="lsym pin ${cls}"><i>${g}</i></span>`;
  $('#legend').innerHTML = `<button class="lhead" aria-expanded="${open}">Legend <span>${open ? '▾' : '▸'}</span></button>` + (open ? `<div class="lbody">
    <div>${sym('unit s-available', 'A')}Ambulance (NHAI)</div><div>${sym('unit s-available b108', '108')}108 ambulance</div>
    <div>${sym('unit s-available', 'P')}Patrol</div><div>${sym('unit s-available', 'C')}Crane</div><div>${sym('unit s-available', 'F')}Fire tender</div>
    <div>${sym('hosp', 'H')}Hospital</div><div>${sym('scene confirmed', '!')}Crash scene</div>
    <div><span class="lline"><i style="background:rgba(120,180,255,.95)"></i><i style="background:rgba(255,170,110,.95)"></i></span>Corridor: Pune-bound / Mumbai-bound</div>
    <div class="lnote">Unit colour = status: <b style="color:#5EE0A0">free</b> · <b style="color:#FFB340">en route</b> · <b style="color:#FF5C4D">on scene</b> · <b>to hospital</b></div></div>` : '');
}
$('#legend').addEventListener('click', (e) => { if (e.target.closest('.lhead')) { localStorage.setItem(LEG_KEY, localStorage.getItem(LEG_KEY) === 'closed' ? 'open' : 'closed'); paintLegend(); } });
paintLegend();
showTip($('.info'), '<b>E3 mode</b><br><span>Pending clinician review</span>');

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
