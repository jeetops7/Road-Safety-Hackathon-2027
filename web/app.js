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

const STORE = 'crash.layers2';
const layers = Object.assign({open: true, done: true, ambulance: true, amb108: true, patrol: true, crane: true, fire_service: true, hospitals: true, scene: true, coverage: false},
  (() => { try { const v = JSON.parse(localStorage.getItem('crash.layers2')) || {}; return v; } catch { return {}; } })());
// Layers card rows: key, label, marker class, glyph
const LAYER_ROWS = [['ambulance', 'Ambulance', 'unit s-available', 'A'], ['amb108', '108 ambulance', 'unit s-available b108', '108'], ['patrol', 'Patrol', 'unit s-available', 'P'],
  ['crane', 'Crane', 'unit s-available', 'C'], ['fire_service', 'Fire', 'unit s-available', 'F'], ['hospitals', 'Hospital', 'hosp', 'H'], ['scene', 'Crash scene', 'scene confirmed', '!']];
let layersOpen = false;  // the Layers card starts collapsed
const DEV = new URLSearchParams(location.search).get('dev') === '1';  // ?dev=1 shows developer switches (report parser)
if (DEV) document.body.classList.add('dev');
const isOpen = (c) => c.status === 'provisional' || c.status === 'confirmed';
const caseKey = (c) => (isOpen(c) ? 'open' : 'done');
const unitKey = (u) => (is108(u) ? 'amb108' : u.type);
let S = null, picked = null, tab = 'incidents', fresh = false, busy = false, query = '', covData = null, covAsked = false;
const pins = new Map();
const BUSY = new Map([['dispatched', 'en route'], ['on_scene', 'on scene'], ['transporting', 'to hospital']]);
const is108 = (u) => !!u.backup_108 || u.unit_id === 'AMB-108';
const shortUnit = (u) => (u.backup_108 ? '108 ' + (u.name.split(', ')[1] || '').split(' (')[0] : u.unit_id === 'AMB-108' ? '108 ambulance' : u.name.split(' (')[0]);
const caseLabel = (id) => 'Case ' + String(id).replace(/^CASE-/, '');
const FAM = {T: 'Triage', P: 'Provisional', E: 'Escalation', H: 'Hospital', M: 'Merge'};
const rchip = (r) => `<span class="rchip f-${esc(String(r)[0])}" title="${esc(FAM[String(r)[0]] || 'Rule')}">${esc(r)}</span>`;
const plain = (t) => String(t ?? '').replace(/->/g, '→').replace(/CASE-(\d+)/g, 'Case $1');

// ---------- globe: starts over the expressway ----------
const HOME = {lat: 18.78, lng: 73.50, altitude: 0.0165};  // corridor zoom: the whole expressway across the map
const EARTH = {lat: 19.5, lng: 76.5, altitude: 2.2};      // globe view the app opens on, then flies in
const goHome = () => world.pointOfView(HOME, 2000);
const world = Globe({animateIn: false, rendererConfig: {antialias: true, alpha: true, powerPreference: 'high-performance'}})($('#globe'))
  .globeImageUrl('vendor/earth-blue-marble.jpg')
  .bumpImageUrl('vendor/earth-topology.png')
  // sharp slippy-map imagery streamed per zoom level; the bundled texture is the offline fallback
  .globeTileEngineUrl((x, y, l) => `https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/${l}/${y}/${x}`)
  .backgroundColor('rgba(0,0,0,0)')
  .atmosphereColor('#8DB8FF').atmosphereAltitude(0.08)
  .pointOfView(EARTH)
  .onGlobeReady(() => { sharpenTiles(); setTimeout(goHome, 300); })
  .htmlLat('lat').htmlLng('lng').htmlAltitude(0.0004).htmlElement((d) => d.el)
  .pathPoints('pts').pathPointLat((p) => p[0]).pathPointLng((p) => p[1]).pathPointAlt(0.0003).pathTransitionDuration(0)
  // path widths are in screen pixels in this globe.gl build (LineMaterial, worldUnits off)
  .pathColor((d) => d.color).pathStroke((d) => d.w).pathDashLength((d) => d.dash || 1).pathDashGap((d) => (d.dash ? d.dash : 0)).pathDashAnimateTime(0)
  .ringColor((d) => (t) => `rgba(${d.rgb},${(1 - t) * 0.85})`).ringAltitude(0.0004)
  .ringMaxRadius((d) => d.r).ringPropagationSpeed(0.25).ringRepeatPeriod((d) => d.period);
window.world = world;
// Sharper imagery up close: globe.gl picks tile level L when altitude <= 8 / 2^L, which leaves the corridor (altitude ~0.017)
// on level 9 (~290 m per tile pixel, about 3x coarser than the screen). From level 6 down (altitude < 0.5) ask for two more
// levels, so the corridor loads level 11; the globe and continent views keep the default and stay light on requests.
// The tile engine is created lazily, so it is looked up on camera changes until found, and patched again if it is reset.
let tileEng = null;
const SHARP = Array.from({length: 30}, (_, t) => (8 / 2 ** t) * (t >= 6 ? 4 : 1));
function sharpenTiles() {
  if (!tileEng) world.scene().traverse((o) => { if (!tileEng && Array.isArray(o.thresholds) && 'maxLevel' in o) tileEng = o; });
  if (tileEng && tileEng.thresholds[8] !== SHARP[8]) tileEng.thresholds = SHARP.slice();
}
const mat = world.globeMaterial();
mat.bumpScale = 0.5; mat.shininess = 8;
const ctl = world.controls();
ctl.autoRotate = false; ctl.enableDamping = true; ctl.minDistance = 100.25; ctl.zoomSpeed = 0.8; ctl.rotateSpeed = 0.35;
ctl.addEventListener('change', () => { sharpenTiles(); const a = world.pointOfView().altitude; document.body.classList.toggle('near', a < 0.12); document.body.classList.toggle('mid', a < 0.4); document.body.classList.toggle('far', a > 0.2); });
world.renderer().setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
const fit = () => world.width(Math.round(innerWidth * 1.09)).height(innerHeight);
// panels sit under the header, which can wrap to two lines on narrow screens
// the right panel stops above the dock: reserve the dock's height
const dockObs = new ResizeObserver(() => document.documentElement.style.setProperty('--dock', Math.round(innerHeight - $('#dock').getBoundingClientRect().top) + 'px'));
dockObs.observe($('#dock')); addEventListener('resize', () => dockObs.observe($('#dock')));  // the globe is shifted 9vw left (CSS); widen it so no strip is left uncovered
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
    if (!isOpen(c) || !layers.scene || !layers.open) continue;
    const o = pin('c' + c.case_id, `pin scene ${c.status} keep`); o.lat = c.lat; o.lng = c.lon; o.prio = 0;
    o.el.innerHTML = `<i>!</i><span class="lab">${esc(caseLabel(c.case_id))}</span>`;
    showTip(o.el.querySelector('i'), `<b>${esc(caseLabel(c.case_id))}</b><br><span>${esc(STAT_LABEL[c.status])} · ${esc(c.severity)}<br>km ${c.chainage_km.toFixed(1)} ${esc(CW[c.carriageway])}</span>`);
    out.push(o);
  }
  for (const u of S.units) {
    if (!layers[unitKey(u)]) continue;
    const engaged = BUSY.has(u.status);
    const o = pin('u' + u.unit_id, `pin unit s-${u.status}${is108(u) ? ' b108' : ''}${engaged ? ' keep' : ''}`); o.lat = u.lat; o.lng = u.lon; o.prio = u.status === 'on_scene' ? 1 : u.status === 'transporting' ? 2 : u.type === 'ambulance' ? 3 : 4;
    o.el.innerHTML = `<i>${is108(u) ? '108' : UGLYPH[u.type]}</i><span class="lab">${esc(shortUnit(u))}${engaged ? ' · ' + BUSY.get(u.status) : ''}</span>`;
    showTip(o.el.querySelector('i'), `<b>${esc(u.name)}</b><br><span>${esc(u.status.replace('_', ' '))}${u.case_id ? ' · ' + esc(u.case_id) : ''}${u.eta_remaining_min != null ? ' · ' + u.eta_remaining_min + ' min left' : ''}<br>km ${u.chainage_km.toFixed(1)} ${esc(CW[u.carriageway])}<br>Base site assumed</span>`);
    out.push(o);
  }
  return out;
}

// Keep only non-overlapping labels: scene first, then on-scene, transporting, en-route units. Others show on hover.
function declutter() {
  const marks = [...document.querySelectorAll('.pin.scene i')].map((i) => ({r: i.getBoundingClientRect(), pin: i.parentElement})).filter((m) => m.r.width);  // never cover a crash scene
  const shown = [];
  const els = [...pins.values()].filter((o) => o.el.isConnected && o.el.classList.contains('keep')).sort((a, b) => (a.prio ?? 9) - (b.prio ?? 9));
  for (const o of els) {
    const lab = o.el.querySelector('.lab'); if (!lab) continue;
    const near = (r, q) => !(r.right + 4 < q.left || r.left - 4 > q.right || r.bottom + 2 < q.top || r.top - 2 > q.bottom);
    const clash = (r) => shown.some((q) => near(r, q)) || marks.some((m) => m.pin !== o.el && near(r, m.r));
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
  for (const u of S.units) if (u.route && u.route.length > 1 && layers[unitKey(u)]) paths.push({pts: u.route, color: u.type === 'ambulance' ? 'rgba(255,255,255,.95)' : 'rgba(255,179,64,.9)', w: 4, dash: u.status === 'dispatched' ? 0.02 : 0});
  world.pathsData(paths);
  pinEls = pinData(); setHtml(); schedulePlaces();
  const vis = S.cases.filter((c) => layers[caseKey(c)]);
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
    if (path === 'reset') { tab = 'incidents'; goHome(); }
  } finally { setBusy(false); render(); if (dash.open) renderDash(); }
}
function setBusy(b) {
  busy = b;
  document.querySelectorAll('.dock button').forEach((el) => (el.disabled = b && el.id !== 'btn-auto'));
  $('#btn-tick').textContent = b ? 'Working…' : 'Advance 1 min';
}

// ---------- render ----------
function render() {
  $('#tick').textContent = `${S.clock_hm} IST${S.night ? ' · night' : ''}`;
  const k = S.kpis;
  const dash = (v, unit) => (v == null ? '–' : v + unit);
  $('#stats').innerHTML = [
    ['Active cases', k.active_cases, k.active_cases ? 'hot' : ''], ['Units free', `${k.units_free} / ${k.units_total}`, ''],
    ['Median time to scene', dash(k.median_time_to_scene, ' min'), ''], ['Median crash to care', dash(k.median_crash_to_care, ' min'), ''],
  ].map(([l, n, c]) => `<div class="srow ${c}"><span>${l}</span><b>${n}</b></div>`).join('');
  if (!S.scenarios.some((e) => e.event_id === picked)) picked = S.scenarios.length ? S.scenarios[0].event_id : null;
  paintMenu();
  $('#btn-inject').disabled = busy || !S.scenarios.length;
  const st = S.settings;
  $('#e3mode').innerHTML = st.e3_modes.map((m) => `<button data-m="${m}" class="${m === st.e3_mode ? 'on' : ''}" title="${esc(st.e3_mode_labels[m].replace(/\s*\(pending clinician review\)/i, ''))}">${m === 'unstable_only' ? 'unstable only' : m}</button>`).join('');
  $('#engine').innerHTML = S.engines.map((e) => `<button data-e="${e}" class="${e === S.engine ? 'on' : ''}">${ENGINE_LABEL[e]}</button>`).join('');
  document.querySelectorAll('#tabs button').forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
  paintLayers(); paintGlobe(); pane();
}

function paintLayers() {
  const n = (k) => k === 'hospitals' ? S.hospitals.length : k === 'scene' ? S.cases.filter(isOpen).length : S.units.filter((u) => unitKey(u) === k).length;
  const box = (k) => `<input type="checkbox" data-k="${k}" ${layers[k] ? 'checked' : ''} aria-label="Show ${k}">`;
  const head = `<button class="lhead" aria-expanded="${layersOpen}">Layers <span>${layersOpen ? '▾' : '▸'}</span></button>`;
  if (!layersOpen) { $('#layers').innerHTML = head; return; }
  $('#layers').innerHTML = head + `<div class="lbody">
    ${LAYER_ROWS.map(([k, label, cls, g]) => `<label class="lrow"><span class="lsym pin ${cls}"><i>${g}</i></span><span class="lname">${label}</span><span class="lcount">${n(k)}</span>${box(k)}</label>`).join('')}
    <div class="lrow cases"><span class="lname">Cases</span><label>${box('open')} Open</label><label>${box('done')} Closed</label></div>
    <label class="lrow"><span class="lname">Coverage</span>${box('coverage')}</label>
    ${layers.coverage ? '<div class="lscale"><span><i style="background:var(--green)"></i>≤ 10 min</span><span><i style="background:var(--amber)"></i>10–20</span><span><i style="background:var(--red)"></i>&gt; 20</span></div>' : ''}
    <div class="lkey"><span><i style="background:var(--green)"></i>free</span><span><i style="background:var(--amber)"></i>en route</span><span><i style="background:var(--red)"></i>on scene</span><span><i style="background:var(--white)"></i>to hospital</span></div>
  </div>`;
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
const DOT = {provisional: 'var(--amber)', confirmed: 'var(--red)', false_alarm: 'var(--grey)', closed: 'var(--grey)'};
function caseCard(c) {
  const col = SEV[c.severity.toUpperCase()] || SEV.CRITICAL, open = isOpen(c);
  const n = c.casualties_reported;
  const extra = [c.carriageway_unconfirmed ? 'carriageway unconfirmed' : '', c.possible_duplicate ? 'possible duplicate' : '', c.trust_flag ? 'low trust' : ''].filter(Boolean);
  return `<div class="inc ${open ? '' : 'done'}" data-fly="${c.lat},${c.lon}">
      <div class="row"><span class="sev" style="background:${DOT[c.status]}" title="${esc(STAT_LABEL[c.status])}"></span><h4>${esc(caseLabel(c.case_id))} · ${esc(cap(c.crash_type.replace('_', '-')))}</h4>
        <span class="sevtxt" style="color:${open ? col : 'var(--text-2)'}">${esc(c.severity)}<em>${esc(STAT_LABEL[c.status])}</em></span></div>
      <div class="meta">km ${c.chainage_km.toFixed(1)} ${esc(CW[c.carriageway])} · ${n} casualt${n === 1 ? 'y' : 'ies'} · ${esc(c.sources_label)}${extra.length ? ` · <span class="warn">${esc(extra.join(' · '))}</span>` : ''}</div>
      ${open ? `<div class="meta eta">${goldenHtml(c)}${c.target_hospital_name ? ' → ' + esc(c.target_hospital_name) : ''}</div>` : ''}
      <div class="rules">${c.rules_fired.map(rchip).join('')}</div></div>`;
}
const cap = (t) => String(t).replace(/^./, (ch) => ch.toUpperCase());
function incidents() {
  if (!S.cases.length) return `<div class="empty"><b>No cases yet</b>Press ▶ Demo, inject a scenario, or post a call from Intake.</div>`;
  const open = S.cases.filter(isOpen).reverse();
  const closed = S.cases.filter((c) => !isOpen(c)).reverse();
  const ops = S.operator_queue.length ? S.operator_queue.slice(-4).reverse().map((q) => `<div class="log"><span class="tag warn">Operator</span><span>${esc(plain(q.reason))}</span></div>`).join('') : '';
  const log = S.audit.length ? S.audit.slice(0, 8).map((a) => `<div class="log au"><span class="tag">${esc(a.action.replace(/_/g, ' '))}</span><b>${esc(a.time)} ${esc(caseLabel(a.case_id))}</b><span>${esc(plain(a.details))}</span></div>`).join('') : '';
  return (layers.open ? `<div class="eyebrow">Open (${open.length})</div>${open.length ? open.map(caseCard).join('') : '<div class="none">No open cases.</div>'}` : '') +
    (layers.done ? `<div class="eyebrow">Closed (${closed.length})</div>${closed.length ? closed.map(caseCard).join('') : '<div class="none">None closed yet.</div>'}` : '') +
    `${ops ? `<div class="eyebrow">Needs a human</div>${ops}` : ''}${log ? `<div class="eyebrow">Audit log</div>${log}` : ''}`;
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
    case 'notify_caller': return {text: `Caller message logged (no SMS sent): “${plain(a.message || '').slice(0, 90)}”`};
    case 'request_corridor': return {text: `Lane-clear request to traffic control logged for km ${Number(a.chainage_km).toFixed(0)} (not sent)`};
    case 'alert_volunteers': return {text: `Volunteer alert logged for trained volunteers within ${a.radius_km ?? o.radius_km} km ahead of the scene (not sent)`};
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
    const dup = because && s2.text.toLowerCase().includes(because.toLowerCase().slice(0, 30));  // the sentence already says why
    out.push({rules: [rid || (st.tool === 'merge_case' ? 'M1' : null)].filter(Boolean), kind: TOOL_KIND[st.tool] || 'rule', text: s2.text, sim: s2.sim, err: s2.err,
      because: dup ? '' : because, details: [...(rid && why[rid] ? [why[rid]] : []), ...pend, st]});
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
  const engine = S.rules_engine === 'zen' ? 'ZEN' : 'fallback';
  const order = [], byCase = new Map();
  for (const inv of S.investigations) { const id = inv.event.case_id; if (!byCase.has(id)) { byCase.set(id, []); order.push(id); } byCase.get(id).push(inv); }
  const newest = S.investigations[0];
  return order.map((cid) => {
    const invs = byCase.get(cid), c = S.cases.find((k) => k.case_id === cid), x = traceCtx();
    const mode = invs[0].e3_mode || S.settings.e3_mode;
    // build oldest first so a unit's first mention carries its id, then show newest first
    const body = [...invs].reverse().map((inv) => {
      const trig = (inv.event.type.split(' · ')[1] || '').split(' ');
      const label = TRIGGER[trig[0]] || TRIGGER[trig.join(' ')] || plain(trig.join(' '));
      const lines = decisions(inv, x).map((d, i) => `<div class="dl ${d.err ? 'err' : ''} ${fresh && inv === newest ? 'new' : ''}" style="${fresh && inv === newest ? `animation-delay:${i * 80}ms` : ''}">
          <span class="dic k-${d.kind}">${ICON[d.kind] || ICON.rule}</span>
          <div class="dm"><div class="dh">${d.rules.map(rchip).join('')}<span class="dt">${esc(inv.clock)}</span></div>
          <div class="dx">${esc(d.text)}</div>${d.because ? `<div class="db">${esc(d.because)}</div>` : ''}${detailsHtml(d.details)}</div></div>`).join('');
      return `<div class="tev"><span>${esc(inv.clock)} · ${esc(label)}</span></div>${lines}`;
    }).reverse().join('');
    return `<section class="tcase"><h3 class="tch">${esc([caseLabel(cid), ...(c ? [c.severity, STAT_LABEL[c.status]] : [])].join(' · '))}</h3>
      <div class="tmeta">Rules engine: ${engine} · E3: ${esc(mode.replace('_', ' '))}</div>${body}</section>`;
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
  $('#dhead').innerHTML = `<div class="t"><div class="kind">Case table · one row per case · simulated clock ${esc(S.clock_hm)}</div><h2>Cases</h2><div class="sub">${cs.length} total · expand a row for the full timeline with the rule behind each step</div></div><button class="btn xbtn" id="dash-x" aria-label="Close">×</button>`;
  const n = (f) => cs.filter(f).length;
  $('#dkpis').innerHTML = [['Open', n((c) => ['provisional','confirmed'].includes(c.status)), ''], ['Provisional', n((c) => c.status === 'provisional'), ''], ['Confirmed', n((c) => c.status === 'confirmed'), ''],
    ['Mass casualty', n((c) => c.severity === 'Mass casualty'), 'hot'], ['False alarms', n((c) => c.status === 'false_alarm'), ''], ['Closed', n((c) => c.status === 'closed'), '']]
    .map(([l, v, c]) => `<div class="dk ${c}"><div class="n">${v}</div><div class="l">${l}</div></div>`).join('');
  $('#dtools').innerHTML = `<label class="dsearch"><input id="dq" class="input" placeholder="Search case, rule, hospital…" value="${esc(dash.q)}" autocomplete="off"></label>
    <div class="seg" id="dstatus">${[['all','All'],['provisional','Provisional'],['confirmed','Confirmed'],['false_alarm','False alarm'],['closed','Closed']].map(([v, l]) => `<button data-v="${v}" class="${dash.status === v ? 'on' : ''}">${l}</button>`).join('')}</div><span class="cnt" id="dcnt"></span>`;
  renderTable();
}
function renderTable() {
  const q = dash.q.trim().toLowerCase();
  const rows = S.cases.filter((c) => (dash.status === 'all' || c.status === dash.status) && (!q || `${c.case_id} ${c.rules_fired.join(' ')} ${c.target_hospital_name || ''} ${c.crash_type}`.toLowerCase().includes(q)));
  const head = ['Case', 'Status', 'Severity', 'Crash', 'Location', 'Cas.', 'Sources', 'Rules fired', 'Hospital', 'Crash→care', 'Units'].map((h) => `<th>${h}</th>`).join('');
  const body = rows.map((c) => {
    const open = dash.expanded.has(c.case_id);
    const tl = open ? `<tr class="xrow"><td colspan="11"><div class="tlwrap">${c.timeline.map((t) => `<div class="tlrow"><b>${esc(clk(t.t))}</b><span>${esc(t.text)}${t.rule ? `<em>${esc(t.rule)}</em>` : ''}</span></div>`).join('')}</div></td></tr>` : '';
    return `<tr class="row ${open ? 'open' : ''}" data-id="${c.case_id}"><td class="id">${esc(c.case_id)}</td><td>${c.provisional ? '<span class="tag warn">Provisional</span>' : esc(STAT_LABEL[c.status])}${c.possible_duplicate ? ' <span class="tag warn">dup?</span>' : ''}</td>
      <td>${esc(c.severity)}</td><td>${esc(c.crash_type.replace('_', ' '))}</td><td>km ${c.chainage_km.toFixed(1)} ${esc(CW[c.carriageway])}<small style="display:block;color:var(--text-3)">${esc(c.digipin)} · ${esc(c.location_method.replace('_', ' '))} ±${Math.round(c.accuracy_m)} m</small></td>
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
$('#layers').addEventListener('click', (e) => { if (e.target.closest('.lhead')) { layersOpen = !layersOpen; paintLayers(); } });
$('#layers').addEventListener('change', async (e) => {
  const k = e.target.dataset.k; if (!k) return;
  layers[k] = e.target.checked;
  try { localStorage.setItem(STORE, JSON.stringify(layers)); } catch {}
  if (k === 'coverage' && layers.coverage && !covAsked) { covAsked = true; covData = await api('coverage'); }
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
      <span class="sev" style="background:var(--red)"></span><span class="mt">${esc(e.event_id)} · ${esc(e.type)}</span><span class="mr">${esc(e.location)}</span></button>`).join('')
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

// ---------- E3 info tip ----------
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
  b.hidden = !text; b.innerHTML = text ? `<b>Demo</b><span>${esc(text)}</span>` : '';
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

// ---------- places: header search and level-of-detail labels (data/places.json, offline) ----------
let PLACES = [];
const ALT = {country: 1.6, state: 0.5, city: 0.12, town: 0.035, village: 0.016, landmark: 0.008, km: 0.006, case: 0.006, unit: 0.006};
const TYPE_LABEL = {country: 'Country', state: 'State', city: 'City', town: 'Town', village: 'Village', landmark: 'Landmark', km: 'Chainage', case: 'Case', unit: 'Unit'};
fetch('/api/places').then((r) => (r.ok ? r.json() : {places: []})).then((d) => {
  PLACES = d.places.map((p, i) => Object.assign(p, {i, n: p.name.toLowerCase()}));
  schedulePlaces();
}).catch(() => {});

// level of detail by camera altitude (globe radii above the surface)
function lodLevel(a) { return a > 1.1 ? 'far' : a > 0.3 ? 'mid' : a > 0.05 ? 'regional' : 'corridor'; }
function lodWants(p, lvl) {
  if (lvl === 'far') return p.type === 'country' && p.rank <= 5;
  if (lvl === 'mid') return (p.type === 'state' && p.ctx === 'India') || (p.type === 'city' && p.rank <= 1) || (p.type === 'country' && p.rank <= 3);
  if (lvl === 'regional') return p.type === 'city' || (p.type === 'state' && p.ctx === 'India') || (p.type === 'town' && p.rank <= 4);
  return p.type === 'town' || p.type === 'village' || p.type === 'landmark' || p.type === 'city';
}
const LOD_FONT = {country: 16, state: 14, city: 14, town: 12, village: 12, landmark: 12};
const placeObjs = new Map();   // place index -> {lat, lng, el, place, dying}
let placeTimer = 0;
function schedulePlaces() { clearTimeout(placeTimer); placeTimer = setTimeout(updatePlaces, 160); }
ctl.addEventListener('change', schedulePlaces);
addEventListener('resize', schedulePlaces);

function angDeg(lat1, lon1, lat2, lon2) {
  const r = Math.PI / 180, c = Math.sin(lat1 * r) * Math.sin(lat2 * r) + Math.cos(lat1 * r) * Math.cos(lat2 * r) * Math.cos((lon2 - lon1) * r);
  return Math.acos(Math.max(-1, Math.min(1, c))) / r;
}
function updatePlaces() {
  if (!PLACES.length || !S) return;
  const pov = world.pointOfView(), lvl = lodLevel(pov.altitude);
  document.body.dataset.lod = lvl;
  // never cover a marker or a visible marker label; keep clear of the panels
  const blocked = [...document.querySelectorAll('.pin i, .pin.keep:not(.hidelab) .lab')].map((e) => e.getBoundingClientRect()).filter((r) => r.width);
  for (const sel of ['#hbar', '#leftcol > *', '#sheet', '#dock', '#demobar:not([hidden])']) document.querySelectorAll(sel).forEach((e) => { const r = e.getBoundingClientRect(); if (r.width) blocked.push(r); });
  const horizon = Math.min(85, Math.acos(1 / (1 + pov.altitude)) * 180 / Math.PI) - 2;   // visible cap of the sphere
  const reach = Math.min(horizon, pov.altitude * 70 + 1.5);                                     // pre-filter radius in degrees
  const box = world.renderer().domElement.getBoundingClientRect();
  const placed = [], keep = new Set(), offs = new Map();
  const cap = {far: 150, mid: 150, regional: 110, corridor: 55}[lvl], pad = lvl === 'corridor' ? 14 : 6;
  // most important first; among equals, nearest the centre of the view (so villages fill in around what you are looking at)
  const cand = [];
  for (const p of PLACES) {
    if (!lodWants(p, lvl)) continue;
    const d = angDeg(pov.lat, pov.lng, p.lat, p.lon);
    if (d <= reach) cand.push([p.rank + 0.9 * d / reach, p]);
  }
  cand.sort((x, y) => x[0] - y[0]);
  for (const [, p] of cand) {
    if (placed.length >= cap) break;
    const s = world.getScreenCoords(p.lat, p.lon); if (!s) continue;
    const x = s.x + box.left, y = s.y + box.top;
    if (x < 0 || y < 0 || x > innerWidth || y > innerHeight) continue;
    const fs = LOD_FONT[p.type] || 12, upper = p.type === 'country' || p.type === 'state';
    const w = p.name.length * fs * (upper ? 0.68 : 0.56) + 8, h = fs * 1.4;
    // centred on the place; if that collides, try just above, below, right and left of it
    let spot = null;
    for (const [dx, dy] of [[0, 0], [0, -h], [0, h], [w / 2 + 6, 0], [-w / 2 - 6, 0]]) {
      const r = {left: x + dx - w / 2, right: x + dx + w / 2, top: y + dy - h / 2, bottom: y + dy + h / 2};
      const hit = (q) => !(r.right + pad < q.left || r.left - pad > q.right || r.bottom + pad / 2 < q.top || r.top - pad / 2 > q.bottom);
      if (!blocked.some(hit) && !placed.some(hit)) { spot = [r, dx, dy]; break; }
    }
    if (!spot) continue;
    placed.push(spot[0]); keep.add(p.i); offs.set(p.i, [Math.round(spot[1]), Math.round(spot[2])]);
  }
  const now = performance.now();
  for (const i of keep) {
    let o = placeObjs.get(i);
    if (!o) {
      const p = PLACES[i];
      o = {lat: p.lat, lng: p.lon, place: p, el: document.createElement('div')};
      o.el.className = `place ${p.type}`; o.el.setAttribute("aria-hidden", "true"); o.el.innerHTML = `<span>${esc(p.name)}</span>`;
      placeObjs.set(i, o); requestAnimationFrame(() => requestAnimationFrame(() => o.el.classList.add('in')));
    } else if (o.dying) { o.dying = 0; o.el.classList.add('in'); }
    const [dx, dy] = offs.get(i); o.el.firstChild.style.translate = `${dx}px ${dy}px`;
  }
  for (const [i, o] of placeObjs) {
    if (keep.has(i)) continue;
    if (!o.dying) { o.dying = now; o.el.classList.remove('in'); }
    else if (now - o.dying > 400) placeObjs.delete(i);
  }
  setHtml();
  if ([...placeObjs.values()].some((o) => o.dying)) { clearTimeout(placeTimer); placeTimer = setTimeout(updatePlaces, 450); }
}
let pinEls = [];
function setHtml() { world.htmlElementsData(pinEls.concat([...placeObjs.values()])); }

// header search: places, "km 34", "CASE-001", units; Nominatim only as an online fallback
const gq = $('#gq'), gres = $('#gresults'), gbox = gq.closest('.gsearch');
let gItems = [], gOn = -1, gSeq = 0, gTimer = 0;
function kmItems(q) {
  const m = q.match(/^km\s*(\d+(?:\.\d+)?)$/i); if (!m || !S) return [];
  const km = +m[1], len = S.corridor.lines.pune_bound.length;
  if (km > (len - 1) * 0.5) return [{name: `km ${km} is past the end of the corridor (${((len - 1) * 0.5).toFixed(1)} km)`, type: 'km', none: true}];
  return ['pune_bound', 'mumbai_bound'].map((cw) => { const pt = S.corridor.lines[cw][Math.round(km / 0.5)]; return {name: `km ${km} · ${CW[cw]}`, type: 'km', lat: pt[0], lon: pt[1], ctx: 'Mumbai–Pune Expressway chainage (not the official km marker)'}; });
}
function caseItems(q) {
  const m = q.match(/^(?:case)[-\s]*0*(\d+)$/i); if (!m || !S) return [];
  const id = 'CASE-' + m[1].padStart(3, '0'), c = S.cases.find((x) => x.case_id === id);
  return [c ? {name: caseLabel(id), type: 'case', lat: c.lat, lon: c.lon, ctx: `${STAT_LABEL[c.status]} · km ${c.chainage_km.toFixed(1)} ${CW[c.carriageway]}`}
           : {name: `${caseLabel(id)} is not in this session`, type: 'case', none: true}];
}
function localItems(q) {
  const n = q.toLowerCase(); if (n.length < 2) return [];
  const units = (S ? S.units : []).filter((u) => u.name.toLowerCase().includes(n) || u.unit_id.toLowerCase().includes(n))
    .slice(0, 3).map((u) => ({name: u.name, type: 'unit', lat: u.lat, lon: u.lon, ctx: `${u.status.replace('_', ' ')} · km ${u.chainage_km.toFixed(1)}`}));
  const scored = [];
  for (const p of PLACES) {
    const at = p.n.indexOf(n); if (at < 0) continue;
    const score = (at === 0 ? 0 : p.n[at - 1] === ' ' || p.n[at - 1] === '-' ? 1 : 2) * 100 + p.rank * 4 + (p.n.length === n.length ? -50 : 0) + (p.type === 'landmark' || p.ctx === 'near the expressway' ? -8 : 0);
    scored.push([score, p]);
  }
  scored.sort((a, b) => a[0] - b[0]);
  return units.concat(scored.slice(0, 8 - units.length).map((x) => x[1]));
}
function paintResults(items, note) {
  gItems = items; gOn = items.findIndex((x) => !x.none);
  gres.innerHTML = items.length ? items.map((x, i) => `<button type="button" class="gres ${i === gOn ? 'on' : ''}" role="option" id="gopt${i}" data-i="${i}" ${x.none ? 'disabled' : ''}>
      <span class="gn">${esc(x.name)}${x.ctx ? ` <span class="gt">· ${esc(x.ctx)}${x.km != null && x.type === 'landmark' ? ' · km ' + x.km : ''}</span>` : ''}</span><span class="gt">${esc(TYPE_LABEL[x.type] || x.type)}${x.source === 'nominatim' ? ' · online' : ''}</span></button>`).join('')
    : `<div class="gnone">${esc(note || 'No match in the offline index')}</div>`;
  gres.hidden = false; gbox.setAttribute('aria-expanded', 'true');
  if (gOn >= 0) gq.setAttribute('aria-activedescendant', 'gopt' + gOn);
}
function closeResults() { gres.hidden = true; gbox.setAttribute('aria-expanded', 'false'); gq.removeAttribute('aria-activedescendant'); }
function goTo(x) {
  if (!x || x.none) return;
  closeResults(); gq.value = x.name; gq.blur();
  world.pointOfView({lat: x.lat, lng: x.lon, altitude: ALT[x.type] || 0.02}, 1800);
}
gq.addEventListener('input', () => {
  const q = gq.value.trim(), seq = ++gSeq; clearTimeout(gTimer);
  if (!q) { closeResults(); return; }
  const special = kmItems(q).concat(caseItems(q));
  if (special.length) { paintResults(special); return; }
  const local = localItems(q);
  paintResults(local, q.length < 2 ? 'Type at least 2 letters' : null);
  if (local.length < 3 && q.length >= 3) gTimer = setTimeout(async () => {   // online fallback, optional
    try {
      const r = await (await fetch('/api/geocode?q=' + encodeURIComponent(q))).json();
      if (seq !== gSeq || !r.results || !r.results.length) return;
      const seen = new Set(local.map((x) => x.name.toLowerCase()));
      paintResults(local.concat(r.results.filter((x) => !seen.has(x.name.toLowerCase()))).slice(0, 8));
    } catch { /* offline: the local results stay */ }
  }, 450);
});
gq.addEventListener('keydown', (e) => {
  const ok = gItems.map((x, i) => (x.none ? -1 : i)).filter((i) => i >= 0);
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault(); if (gres.hidden) { gq.dispatchEvent(new Event('input')); return; }
    if (!ok.length) return;
    const k = ok.indexOf(gOn), nk = e.key === 'ArrowDown' ? (k + 1) % ok.length : (k - 1 + ok.length) % ok.length;
    gOn = ok[nk];
    gres.querySelectorAll('.gres').forEach((b, i) => b.classList.toggle('on', i === gOn));
    gres.querySelector('#gopt' + gOn)?.scrollIntoView({block: 'nearest'}); gq.setAttribute('aria-activedescendant', 'gopt' + gOn);
  } else if (e.key === 'Enter') { e.preventDefault(); goTo(gItems[gOn]); }
  else if (e.key === 'Escape') { e.stopPropagation(); closeResults(); gq.blur(); }
});
gres.addEventListener('mousedown', (e) => { const b = e.target.closest('.gres'); if (b) { e.preventDefault(); goTo(gItems[+b.dataset.i]); } });
gq.addEventListener('blur', () => setTimeout(closeResults, 120));
gq.addEventListener('focus', () => { if (gq.value.trim()) gq.dispatchEvent(new Event('input')); });

api('state').then(async (s) => {
  // a page load starts from the configured E3 default (the switch is process-wide on the server)
  if (s.settings.e3_mode_default && s.settings.e3_mode !== s.settings.e3_mode_default) s = await api('settings', {e3_mode: s.settings.e3_mode_default});
  S = s; if (layers.coverage) { covAsked = true; covData = await api('coverage'); } render(); if (new URLSearchParams(location.search).get('demo') === '1') runDemo(); });
})();
