// mocap_rate_tracking web page: live view (server-sent events) and saved surveys.
"use strict";

const $ = (id) => document.getElementById(id);
const api = async (path, body) => {
  const opts = body === undefined ? {} : {
    method: "POST", body: JSON.stringify(body),
    headers: {"Content-Type": "application/json", "X-Requested-By": "mocap_rate_web"}};
  const r = await fetch(path, opts);
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || r.statusText);
  return data;
};
function toast(text) {
  const t = $("toast");
  t.textContent = text;
  t.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove("show"), 3000);
}
const num = (v, d) => v.toFixed(d).replace("-", "−");

// ---------------------------------------------------------------- tabs
function showTab() {
  // The links use "#/saved", not "#saved": a hash equal to an element id would scroll the page.
  const tab = location.hash.endsWith("saved") ? "saved" : "live";
  for (const t of ["live", "saved"]) {
    $(t).classList.toggle("active", t === tab);
    $("tab-" + t).classList.toggle("active", t === tab);
  }
  if (tab === "saved") loadSaves();
  D.dirty = true;
}
window.addEventListener("hashchange", showTab);

// ---------------------------------------------------------------- live
const L = {epoch: 0, cursor: [0, 0, 0], log: [], gaps: [], rate: [], stats: null, fps: 120,
           history: 30, keep: 3600, msgNow: 0, msgLocal: 0, es: null, hover: null, mapsDrawn: 0,
           // follow: the time charts scroll with the newest data. After a drag they stop:
           // times are then shown from the moment of the stop (pausedAt), and panEnd is
           // the right edge of the window in those times.
           follow: true, pausedAt: 0, panEnd: 0, dragFrom: 0};

function serverNow() { return L.msgNow + (performance.now() - L.msgLocal) / 1000; }

function hoverLive(t) { L.hover = t; }   // drawn at the next animation frame

// Drag on a time chart: stop the auto-scroll and move the 30 s window in time.
function panLive(phase, dx) {
  if (phase !== "move") { L.dragFrom = L.panEnd; return; }
  if (L.follow) {
    L.follow = false; L.pausedAt = serverNow(); L.panEnd = L.dragFrom = 0;
    showFollow();
  }
  // Keep the window inside the data: not after the newest frame, not before the oldest.
  const newest = serverNow() - L.pausedAt;
  const first = Math.min(L.rate.length ? L.rate[0][0] : Infinity, L.log.length ? L.log[0][0] : Infinity);
  const oldest = isFinite(first) ? first - L.pausedAt + L.history : newest;
  L.panEnd = Math.min(newest, Math.max(oldest, L.dragFrom - dx));
}
function resumeFollow() {
  L.follow = true; L.panEnd = L.dragFrom = 0;
  showFollow();
}
function showFollow() {
  $("paused").hidden = L.follow;
  live.z.o.xLabel = L.follow ? "time (s, 0 = now)" : "time (s, 0 = when you stopped the auto-scroll)";
}
$("btn-follow").onclick = resumeFollow;

// Map points are kept per view and only appended to, so a map draws only the new points.
const MAPS = [["xy", 1, 2], ["yz", 2, 3], ["xz", 1, 3]];
function newMapStore() {
  const st = {};
  for (const [k] of MAPS) st[k] = {pts: [], cr: [], b: [Infinity, -Infinity, Infinity, -Infinity]};
  return st;
}
function addToMaps(st, log, gaps) {
  for (const [k, i, j] of MAPS) {
    const m = st[k], b = m.b;
    const grow = (x, y) => {
      if (x < b[0]) b[0] = x; if (x > b[1]) b[1] = x;
      if (y < b[2]) b[2] = y; if (y > b[3]) b[3] = y;
    };
    for (const q of log) { m.pts.push([q[i], q[j], q[4]]); grow(q[i], q[j]); }
    for (const q of gaps) { m.cr.push([q[i], q[j], q[4]]); grow(q[i], q[j]); }
  }
}
let LM = newMapStore();
const live = {
  rate: new Chart($("c-rate"), {xRange: [-30, 0], onHover: hoverLive, onPan: panLive}),
  z: new Chart($("c-z"), {xRange: [-30, 0], yMin: 0, yMaxAtLeast: 2, xLabel: "time (s, 0 = now)", onHover: hoverLive, onPan: panLive}),
  xy: new Chart($("c-xy"), {equal: true, cachePoints: true}),
  yz: new Chart($("c-yz"), {equal: true, cachePoints: true}),
  xz: new Chart($("c-xz"), {equal: true, cachePoints: true}),
};

async function connect() {
  if (L.es) L.es.close();
  let s;
  try { s = await api("/api/snapshot"); } catch (e) { return setTimeout(connect, 2000); }
  const newSurvey = s.epoch !== L.epoch;
  Object.assign(L, {epoch: s.epoch, cursor: s.cursor, log: s.log, gaps: s.gaps, rate: s.rate, stats: s.stats,
                    fps: s.fps, history: s.history, keep: s.keep, msgNow: s.now, msgLocal: performance.now()});
  if (newSurvey) resumeFollow();   // a new survey (after Clear) starts with the auto-scroll on
  LM = newMapStore();
  addToMaps(LM, s.log, s.gaps);
  $("source").textContent = `${s.body} @ ${s.server}`;
  live.rate.o.yRange = [0, s.fps * 1.25];
  const [li, gi, rt] = L.cursor;
  L.es = new EventSource(`/api/events?epoch=${L.epoch}&li=${li}&gi=${gi}&rt=${rt}`);
  L.es.onmessage = (e) => {
    const m = JSON.parse(e.data);
    if (m.reset) { L.es.close(); return connect(); }
    for (const p of m.log) L.log.push(p);
    for (const p of m.gaps) L.gaps.push(p);
    for (const p of m.rate) L.rate.push(p);
    addToMaps(LM, m.log, m.gaps);
    L.stats = m.stats; L.msgNow = m.now; L.msgLocal = performance.now();
    if (L.rate.length && L.rate[0][0] < m.now - L.keep - 60) L.rate = L.rate.filter((p) => p[0] >= m.now - L.keep);
  };
  L.es.onerror = () => { L.es.close(); setPill("bad", "Disconnected"); setTimeout(connect, 2000); };
}

function setPill(kind, text) {
  $("pill").className = "pill " + kind;
  $("pill-text").textContent = text;
}

function updateStats() {
  const s = L.stats;
  if (!s) return;
  const kinds = {"OK": "ok", "LOW RATE": "low", "NO DATA": "bad", "WAITING": "wait"};
  let text = s.status === "NO DATA" ? `NO DATA for ${s.since_last.toFixed(1)} s` : s.status === "WAITING" ? "Waiting for frames" : s.status;
  if (s.status === "OK" || s.status === "LOW RATE") text += ` · ${s.hz.toFixed(0)} Hz`;
  setPill(kinds[s.status], text);
  $("s-rate").innerHTML = `${s.hz.toFixed(1)} <small>Hz</small>`;
  $("s-lost").innerHTML = `${s.lost_percent.toFixed(1)}% <small>(${s.lost})</small>`;
  $("s-frames").textContent = s.frames;
  $("s-gaps").textContent = s.gaps;
  $("s-pos").textContent = s.last ? `x ${num(s.last[0], 2)}   y ${num(s.last[1], 2)}   z ${num(s.last[2], 2)}` : "–";
}

function timeReadouts(t, rate, zpts) {
  if (t === null) return ["", ""];
  const r = nearest(rate, t, 0.3);
  const z = nearest(zpts, t, 0.02);
  const ts = `t ${num(t, 2)} s`;
  return [`${ts}   rate ${r ? r[1].toFixed(1) + " Hz" : "no data"}`, `${ts}   z ${z ? num(z[1], 2) + " m" : "no frame"}`];
}

function drawLive() {
  if (!$("live").classList.contains("active")) return;
  // Times on the x axis are relative to ref: now, or the moment the auto-scroll stopped.
  const ref = L.follow ? serverNow() : L.pausedAt;
  const hi = L.follow ? 0 : L.panEnd, lo = hi - L.history;
  live.rate.o.xRange = live.z.o.xRange = [lo, hi];
  const a0 = ref + lo - 1, a1 = ref + hi + 1;
  const rate = [], zpts = [];
  for (let i = Math.max(0, firstAtOrAfter(L.rate, a0) - 1); i < L.rate.length && L.rate[i][0] <= a1; i++) {
    rate.push([L.rate[i][0] - ref, L.rate[i][1]]);
  }
  for (let i = firstAtOrAfter(L.log, a0); i < L.log.length && L.log[i][0] <= a1; i++) {
    const p = L.log[i];
    zpts.push([p[0] - ref, p[3], p[4]]);
  }
  const [rr, zr] = timeReadouts(L.hover, rate, zpts);
  live.rate.set({dots: rateDots(rate), hline: {y: L.fps, label: `expected ${L.fps} Hz`}, readout: rr});
  live.z.set({points: zpts, readout: zr});
  live.rate.cursor = live.z.cursor = L.hover;
  live.rate.draw(); live.z.draw();
  drawMaps(live, LM, L.log.length ? L.log[L.log.length - 1] : null);
}

function drawMaps(charts, st, last) {
  for (const [k, i, j] of MAPS) {
    charts[k].set({points: st[k].pts, crosses: st[k].cr, bounds: st[k].b, ring: last ? [last[i], last[j]] : null});
    charts[k].draw();
  }
}

// Every animation frame: the live charts scroll smoothly and the ring follows the body.
// Numbers are updated 10 times per second.
let frame = 0;
function loop() {
  frame++;
  if ($("live").classList.contains("active")) {
    drawLive();
    if (frame % 6 === 0) updateStats();
  } else if (D.dirty) {
    D.dirty = false;
    drawDetail();
  }
  requestAnimationFrame(loop);
}

$("btn-clear").onclick = async () => {
  await api("/api/clear", {});
  toast("Cleared. A new survey starts now.");
};
$("btn-save").onclick = async () => {
  try {
    const r = await api("/api/save", {name: $("save-name").value.trim()});
    $("save-name").value = "";
    toast(`Saved ${r.frames} frames as "${r.name}".`);
  } catch (e) { toast("Not saved: " + e.message); }
};
document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" || e.ctrlKey || e.altKey || e.metaKey) return;
  if (document.body.classList.contains("view-only")) return;
  if (!$("live").classList.contains("active")) return;
  if (e.key === "s") $("btn-save").click();
  if (e.key === "c") $("btn-clear").click();
});
// Only the computer that runs the tool may change data; other computers only view.
api("/api/role").then((r) => document.body.classList.toggle("view-only", !r.can_change));

// ---------------------------------------------------------------- map axis ranges
// Each map can have fixed axis ranges (Axes button), kept on the server for every computer.
const AXES = {xy: ["x", "y"], yz: ["y", "z"], xz: ["x", "z"]};
let RANGES = {};
function applyRanges() {
  for (const k of Object.keys(AXES)) {
    const f = RANGES[k] || null;
    live[k].o.fixed = detail[k].o.fixed = f;
  }
  D.dirty = true;
}
api("/api/map_ranges").then((r) => { RANGES = r; applyRanges(); }).catch(() => {});
let axMap = null;
for (const b of document.querySelectorAll("button.axes")) {
  b.onclick = (e) => {
    e.stopPropagation();
    axMap = b.dataset.map;
    const [h, v] = AXES[axMap], f = RANGES[axMap] || [null, null, null, null];
    $("ax-title").textContent = `Axis ranges of the map ${h}-${v}`;
    $("ax-h").textContent = h; $("ax-v").textContent = v;
    for (let i = 0; i < 4; i++) $("ax-" + i).value = f[i] ?? "";
    const pop = $("axes-pop"), r = b.getBoundingClientRect();
    pop.hidden = false;
    pop.style.top = r.bottom + window.scrollY + 6 + "px";
    pop.style.left = Math.max(8, Math.min(r.right - pop.offsetWidth, window.innerWidth - pop.offsetWidth - 8)) + window.scrollX + "px";
    $("ax-0").focus();
  };
}
async function saveRange(vals) {
  try {
    RANGES = await api("/api/map_ranges", {map: axMap, range: vals});
    applyRanges(); $("axes-pop").hidden = true;
    toast(vals.every((v) => v === null) ? "Automatic axis ranges." : "Axis ranges saved.");
  } catch (e) { toast("Not saved: " + e.message); }
}
$("ax-save").onclick = () => saveRange([0, 1, 2, 3].map((i) => {
  const t = $("ax-" + i).value.trim(); return t === "" ? null : Number(t);
}));
$("ax-auto").onclick = () => saveRange([null, null, null, null]);
$("ax-cancel").onclick = () => { $("axes-pop").hidden = true; };
$("axes-pop").addEventListener("keydown", (e) => {
  if (e.key === "Enter") $("ax-save").click();
  if (e.key === "Escape") $("ax-cancel").click();
});
document.addEventListener("mousedown", (e) => {
  if (!$("axes-pop").hidden && !e.target.closest("#axes-pop, button.axes")) $("axes-pop").hidden = true;
});

// ---------------------------------------------------------------- saved surveys
const D = {name: null, data: null, hover: null, maps: newMapStore(), dirty: true};
function hoverDetail(t) { D.hover = t; D.dirty = true; }
const detail = {
  rate: new Chart($("d-rate"), {onHover: hoverDetail, yMin: 0}),
  z: new Chart($("d-z"), {yMin: 0, yMaxAtLeast: 2, xLabel: "time from the start (s)", onHover: hoverDetail}),
  xy: new Chart($("d-xy"), {equal: true, cachePoints: true}),
  yz: new Chart($("d-yz"), {equal: true, cachePoints: true}),
  xz: new Chart($("d-xz"), {equal: true, cachePoints: true}),
};

async function loadSaves() {
  const list = await api("/api/saves");
  const ul = $("save-list");
  ul.innerHTML = "";
  if (!list.length) ul.innerHTML = '<li class="empty">No saved survey yet.</li>';
  for (const s of list) {
    const li = document.createElement("li");
    li.dataset.name = s.name;
    li.className = s.name === D.name ? "active" : "";
    const meta = s.frames !== undefined
      ? `${s.saved.replace("T", " ")} · ${s.frames} frames · ${s.lost_percent}% lost · ${s.duration_s} s` : s.saved.replace("T", " ");
    li.innerHTML = `<div class="name"></div><div class="meta"></div>`;
    li.querySelector(".name").textContent = s.name;
    li.querySelector(".meta").textContent = meta;
    li.onclick = () => select(s.name);
    ul.appendChild(li);
  }
  if (D.name && !list.some((s) => s.name === D.name)) D.name = null;
  if (!D.name && list.length) select(list[0].name);
  if (!list.length) select(null);
}

async function select(name) {
  D.name = name; D.data = null; D.hover = null; D.dirty = true;
  for (const li of $("save-list").children) li.classList.toggle("active", li.dataset.name === name);
  $("btn-rename").disabled = $("btn-delete").disabled = !name;
  $("btn-download").style.display = name ? "" : "none";
  $("d-title").textContent = name || "Select a survey";
  $("d-stats").innerHTML = "";
  if (!name) return;
  $("btn-download").href = `/api/saves/${encodeURIComponent(name)}/data.csv`;
  const d = await api(`/api/saves/${encodeURIComponent(name)}`);
  if (D.name !== name) return;
  D.data = d;
  D.maps = newMapStore();
  addToMaps(D.maps, d.log, d.gaps);
  const s = d.stats, i = d.info;
  $("d-stats").innerHTML = `
    <div class="stat"><div class="label">Duration</div><div class="value">${(i.duration_s ?? 0).toFixed(1)} <small>s</small></div></div>
    <div class="stat"><div class="label">Lost frames</div><div class="value">${s.lost_percent.toFixed(1)}% <small>(${s.lost})</small></div></div>
    <div class="stat"><div class="label">Frames received</div><div class="value">${s.frames}</div></div>
    <div class="stat"><div class="label">Gaps</div><div class="value">${s.gaps}</div></div>`;
  detail.rate.o.yRange = [0, d.fps * 1.25];
  D.dirty = true;
}

function drawDetail() {
  if (!$("saved").classList.contains("active")) return;
  const d = D.data;
  if (!d) {
    for (const c of Object.values(detail)) { c.set({}); c.draw(); }
    return;
  }
  const t0 = d.t0, end = d.log.length ? d.log[d.log.length - 1][0] - t0 : 1;
  detail.rate.o.xRange = detail.z.o.xRange = [0, Math.max(end, 0.5)];
  const rate = d.rate.map((p) => [p[0] - t0, p[1]]);
  const zpts = d.log.map((p) => [p[0] - t0, p[3], p[4]]);
  const [rr, zr] = timeReadouts(D.hover, rate, zpts);
  detail.rate.set({dots: rateDots(rate), hline: {y: d.fps, label: `expected ${d.fps} Hz`}, readout: rr});
  detail.z.set({points: zpts, readout: zr});
  detail.rate.cursor = detail.z.cursor = D.hover;
  detail.rate.draw(); detail.z.draw();
  drawMaps(detail, D.maps, null);
}

$("btn-rename").onclick = async () => {
  const name = prompt("New name (letters, digits, '.', '_' or '-'):", D.name);
  if (!name || name === D.name) return;
  try {
    const r = await api(`/api/saves/${encodeURIComponent(D.name)}/rename`, {name});
    D.name = r.name; toast(`Renamed to "${r.name}".`); loadSaves(); select(r.name);
  } catch (e) { toast("Not renamed: " + e.message); }
};
$("btn-delete").onclick = async () => {
  if (!confirm(`Delete "${D.name}" and all its files? This cannot be undone.`)) return;
  try {
    await api(`/api/saves/${encodeURIComponent(D.name)}/delete`, {});
    toast(`Deleted "${D.name}".`); D.name = null; loadSaves();
  } catch (e) { toast("Not deleted: " + e.message); }
};

window.addEventListener("resize", () => { D.dirty = true; });
showTab();
connect();
loop();
