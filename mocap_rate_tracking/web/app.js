// mocap_rate_tracking web page: live view (server-sent events) and saved sessions.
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
           // follow: the time charts scroll with the newest data. After a shift+drag or a zoom
           // they stop: times are then shown from the moment of the stop (pausedAt), and panEnd
           // is the right edge of the window in those times. zoomed: the window is span seconds
           // wide (a range marked with the mouse) instead of the 30 s history.
           follow: true, pausedAt: 0, panEnd: 0, dragFrom: 0, ref: 0, zoomed: false, span: 0,
           // byPause: the auto-scroll stopped because the session was paused; wasStarted: the
           // last stats.started seen (to see the moment of Pause and Start)
           byPause: false, wasStarted: undefined,
           // body: the rigid body read now; savedFrames: scored frames of this session at the last Save
           // from this page (to warn before a switch drops frames that were not saved)
           body: "", savedFrames: 0};

function serverNow() { return L.msgNow + (performance.now() - L.msgLocal) / 1000; }

function hoverLive(t) { L.hover = t; }   // drawn at the next animation frame

const liveSpan = () => (L.zoomed ? L.span : L.history);   // width of the shown time window (s)

// Shift+drag on a time chart: stop the auto-scroll and move the time window.
function panLive(phase, dx) {
  if (phase !== "move") { L.dragFrom = L.panEnd; return; }
  if (L.follow) {
    L.follow = false; L.pausedAt = serverNow(); L.panEnd = L.dragFrom = 0;
    showFollow();
  }
  // Keep the window inside the data: not after the newest frame, not before the oldest.
  const newest = serverNow() - L.pausedAt;
  const first = Math.min(L.rate.length ? L.rate[0][0] : Infinity, L.log.length ? L.log[0][0] : Infinity);
  const oldest = isFinite(first) ? first - L.pausedAt + liveSpan() : newest;
  L.panEnd = Math.min(newest, Math.max(oldest, L.dragFrom - dx));
}
// A range [a, b] marked on a time chart: both charts show only it. This stops the auto-scroll.
function zoomLive(a, b) {
  if (L.follow) { L.follow = false; L.pausedAt = L.ref; showFollow(); }   // a, b are relative to L.ref
  L.zoomed = true; L.span = Math.max(0.05, b - a); L.panEnd = a + L.span; L.dragFrom = L.panEnd;
  showZoom();
}
function resetZoomLive() {
  if (!L.zoomed) return;
  L.zoomed = false; L.dragFrom = L.panEnd;
  showZoom();
}
function resumeFollow() {
  L.follow = true; L.panEnd = L.dragFrom = 0; L.zoomed = false; L.byPause = false;
  showFollow(); showZoom();
}
// "Reset zoom" buttons above the time charts of a tab, shown while those charts are zoomed.
function showZoom() {
  for (const b of document.querySelectorAll("#live button.reset-zoom")) b.hidden = !L.zoomed;
  for (const b of document.querySelectorAll("#saved button.reset-zoom")) b.hidden = !D.win;
}
function showFollow() {
  $("paused").hidden = L.follow;
  $("paused-text").textContent = L.byPause ? "Paused: the charts stop at the moment of Pause · shift+drag to move in time"
                                           : "Auto-scroll stopped · shift+drag to move in time";
  live.z.o.xLabel = L.follow ? "time (s, 0 = now)" : L.byPause ? "time (s, 0 = when Pause was pressed)" : "time (s, 0 = when you stopped the auto-scroll)";
}
// Pause stops the scrolling of the two time charts: they keep the last 30 s before Pause (the
// server still receives the frames). Start makes them scroll with the newest data again; the
// frames of the pause are then on the time axis as usual (gray: not scored). Pause or Start
// from any browser works the same, because every page sees stats.started.
function followStartState(on) {
  const was = L.wasStarted; L.wasStarted = on;
  if (was === undefined || was === on) return;   // the page just opened, or no change
  if (!on && L.follow) { L.follow = false; L.byPause = true; L.pausedAt = serverNow(); L.panEnd = L.dragFrom = 0; showFollow(); }
  else if (on && !L.follow) resumeFollow();
}
$("btn-follow").onclick = resumeFollow;

// Map points are kept per view and only appended to, so a map draws only the new points.
const MAPS = [["xy", 1, 2], ["yz", 2, 3], ["xz", 1, 3]];
function newMapStore() {
  const st = {};
  for (const [k] of MAPS) st[k] = {pts: [], cr: [], gl: [], b: [Infinity, -Infinity, Infinity, -Infinity]};
  return st;
}
// Same test as in_zone in core.py: inside the four-sided area and the z range (no zone: everywhere).
function inZone(zone, x, y, z) {
  if (!zone) return true;
  const [lo, hi] = zone.z || [null, null];
  if ((lo !== null && z < lo) || (hi !== null && z > hi)) return false;
  const q = zone.quad;
  if (!q) return true;
  let inside = false;   // ray casting: count the edges crossed by a ray from the point to +x
  for (let a = 0, c = q.length - 1; a < q.length; c = a++) {
    const [x1, y1] = q[a], [x2, y2] = q[c];
    if ((y1 > y) !== (y2 > y) && x < x1 + (y - y1) * (x2 - x1) / (y2 - y1)) inside = !inside;
  }
  return inside;
}
const MAX_FILL = 0.5;   // s: as in core.py, shorter gaps are filled with estimated points
// Colour index of a row [t, x, y, z, colour, interpolated, scored]: gray (3) when the server did
// not score it (paused, or outside the zone while "Score only inside the scoring zone" is on).
const colourOf = (q) => (q[6] === 0 ? 3 : q[4]);

// Start / Pause (stats.started, the same for every browser): a frame is scored only while
// started and inside the zone (or anywhere when the zone is not used). The page opens paused.
// Only the computer that runs the tool may press it (as Save and Clear).
$("btn-start").onclick = async () => {
  const on = !(L.stats && L.stats.started);
  try { const r = await api("/api/start", {started: on}); L.stats = Object.assign({}, L.stats, {started: r.started}); showStart(); }
  catch (e) { toast("Not changed: " + e.message); }
};
const SCORING_TEXT = {paused: "Paused: not scoring", waiting: "Started: waiting for the box to enter the zone", scoring: "Scoring"};
function showStart() {
  const s = L.stats || {}, on = !!s.started;
  if (L.stats) followStartState(on);
  const state = s.scoring || (on ? "scoring" : "paused");
  $("btn-start").innerHTML = (on ? "❚❚ Pause" : "▶ Start") + " <kbd>p</kbd>";
  // Always filled, as in time trackers (Clockify: START blue, STOP red): blue Start, red Pause
  $("btn-start").classList.toggle("primary", !on);
  $("btn-start").classList.toggle("stop", on);
  $("s-scoring-text").textContent = SCORING_TEXT[state] || state;
  $("s-scoring").className = "pill scoring-pill " + ({paused: "wait", waiting: "low", scoring: "ok"}[state] || "wait");
}

function addToMaps(st, log, gaps) {
  for (const [k, i, j] of MAPS) {
    const m = st[k], b = m.b;
    const grow = (x, y) => {
      if (x < b[0]) b[0] = x; if (x > b[1]) b[1] = x;
      if (y < b[2]) b[2] = y; if (y > b[3]) b[3] = y;
    };
    for (const q of log) { m.pts.push([q[i], q[j], colourOf(q), q[5] || 0]); grow(q[i], q[j]); }
    for (const q of gaps) {   // [t, x, y, z, lost, x2, y2, z2, scored]
      m.cr.push([q[i], q[j], q[4]]); grow(q[i], q[j]);
      // a gap longer than MAX_FILL (core.py) has no estimated points: a dashed red line across it
      if (q.length > 7 && (q[4] + 1) / L.fps > MAX_FILL + 1e-9) m.gl.push([[q[i], q[j]], [q[i + 4], q[j + 4]]]);
    }
  }
}
let LM = newMapStore();
// A map zoomed or moved with the mouse shows its "Reset view" button (sec: "live" or "saved").
const onView = (sec, k) => (zoomed) => {
  $(sec).querySelector(`button.reset-view[data-map="${k}"]`).hidden = !zoomed;
  D.dirty = true;
};
const mapOpts = (sec, k, xl, yl) => ({equal: true, cachePoints: true, zoom: true, onView: onView(sec, k), xLabel: xl, yLabel: yl});
const live = {
  rate: new Chart($("c-rate"), {xRange: [-30, 0], onHover: hoverLive, onPan: panLive, onSelect: zoomLive, onReset: resetZoomLive}),
  z: new Chart($("c-z"), {xRange: [-30, 0], yMin: 0, yMaxAtLeast: 2, xLabel: "time (s, 0 = now)", onHover: hoverLive,
                          onPan: panLive, onSelect: zoomLive, onReset: resetZoomLive}),
  xy: new Chart($("c-xy"), mapOpts("live", "xy", "x (m)", "y (m)")),
  yz: new Chart($("c-yz"), mapOpts("live", "yz", "y (m)", "z (m)")),
  xz: new Chart($("c-xz"), mapOpts("live", "xz", "x (m)", "z (m)")),
};

async function connect() {
  if (L.es) L.es.close();
  let s;
  try { s = await api("/api/snapshot"); } catch (e) { return setTimeout(connect, 2000); }
  const newSession = s.epoch !== L.epoch;
  Object.assign(L, {epoch: s.epoch, cursor: s.cursor, log: s.log, gaps: s.gaps, rate: s.rate, stats: s.stats,
                    fps: s.fps, history: s.history, keep: s.keep, msgNow: s.now, msgLocal: performance.now()});
  if (newSession) resumeFollow();   // a new session (after Clear) starts with the auto-scroll on
  if (newSession) L.savedFrames = 0;
  L.body = s.body;
  if (document.activeElement !== $("body-name")) $("body-name").value = s.body;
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
  showZone(s.zone, s.zone_only, s.zone_locked);
  $("s-rate").innerHTML = `${s.hz.toFixed(1)} <small>Hz</small>`;
  $("s-lost").innerHTML = `${s.lost_percent.toFixed(1)}% <small>(${s.lost})</small>`;
  $("s-late").innerHTML = lateText(s);
  showStart();
  $("s-frames").textContent = s.frames;
  $("s-gaps").textContent = s.gaps;
  $("s-pos").textContent = s.last ? `x ${num(s.last[0], 2)}   y ${num(s.last[1], 2)}   z ${num(s.last[2], 2)}`
    + (ZONE && ZONE_ONLY && !inZone(ZONE, ...s.last) ? "   · outside the zone" : "") : "–";
}

// Late frames (network): "0.1% (13), max 9.7 ms"; "–" when the server does not count them.
function lateText(s) {
  if (s.late === undefined) return "–";
  return `${s.late_percent.toFixed(1)}% <small>(${s.late})${s.late ? `, max ${s.late_max_ms.toFixed(1)} ms` : ""}</small>`;
}

function timeReadouts(t, rate, zpts) {
  if (t === null) return ["", ""];
  const r = nearest(rate, t, 0.3);
  const z = nearest(zpts, t, 0.02);
  const ts = `t ${num(t, 2)} s`;
  return [`${ts}   rate ${r ? r[1].toFixed(1) + " Hz" : "no data"}`,
          `${ts}   z ${z ? num(z[1], 2) + " m" + (z[3] ? " (estimated)" : "") : "no frame"}`];
}

function drawLive() {
  if (!$("live").classList.contains("active")) return;
  // Times on the x axis are relative to ref: now, or the moment the auto-scroll stopped.
  const ref = L.ref = L.follow ? serverNow() : L.pausedAt;
  const hi = L.follow ? 0 : L.panEnd, lo = hi - liveSpan();
  live.rate.o.xRange = live.z.o.xRange = [lo, hi];
  const a0 = ref + lo - 1, a1 = ref + hi + 1;
  const rate = [], zpts = [];
  for (let i = Math.max(0, firstAtOrAfter(L.rate, a0) - 1); i < L.rate.length && L.rate[i][0] <= a1; i++) {
    rate.push([L.rate[i][0] - ref, L.rate[i][1]]);
  }
  for (let i = firstAtOrAfter(L.log, a0); i < L.log.length && L.log[i][0] <= a1; i++) {
    const p = L.log[i];
    zpts.push([p[0] - ref, p[3], colourOf(p), p[5] || 0]);
  }
  const [rr, zr] = timeReadouts(L.hover, rate, zpts);
  live.rate.set({dots: rateDots(rate, zpts), hline: {y: L.fps, label: `expected ${L.fps} Hz`}, readout: rr});
  live.z.set({points: zpts, readout: zr});
  live.rate.cursor = live.z.cursor = L.hover;
  live.rate.draw(); live.z.draw();
  drawMaps(live, LM, L.log.length ? L.log[L.log.length - 1] : null, hoverFrame(L.hover, L.log, ref), ZONE_ONLY ? ZONE : null);
  drawZoneMap();
}

// The frame at the time under the mouse on a time chart (t is relative to ref), for the maps.
// Returns null when the mouse is not on a time chart, {t, row: null} when no frame is that close.
function hoverFrame(t, log, ref) {
  if (t === null) return null;
  return {t, row: nearest(log, ref + t, 0.02)};
}

const AXIS_NAME = ["t", "x", "y", "z"];
// zone: the scoring zone to draw (null: none, or not used for scoring)
function drawMaps(charts, st, last, hover, zone) {
  for (const [k, i, j] of MAPS) {
    // the scoring zone: the quad on the top view; on a side view the quad's extent and the z limits
    let poly = null, rect = null;
    if (zone) {
      const q = zone.quad, z = zone.z || [null, null];
      const ext = (n) => q ? [Math.min(...q.map((p) => p[n])), Math.max(...q.map((p) => p[n]))] : [null, null];
      if (k === "xy") poly = q || null; else rect = [...ext(i - 1), ...z];
    }
    // the map's range also takes in the zone, so the whole zone is seen
    const b = st[k].b.slice(), grow = (x, y) => {
      if (x != null) { b[0] = Math.min(b[0], x); b[1] = Math.max(b[1], x); }
      if (y != null) { b[2] = Math.min(b[2], y); b[3] = Math.max(b[3], y); } };
    (poly || []).forEach((p) => grow(p[0], p[1]));
    if (rect) { grow(rect[0], rect[2]); grow(rect[1], rect[3]); }
    // the time under the mouse on a time chart: its point, and its two coordinates at the bottom left
    let pick = null, readout = "";
    if (hover) {
      const r = hover.row;
      if (r) pick = [r[i], r[j]];
      readout = `t ${num(hover.t, 2)} s   ` + (r ? `${AXIS_NAME[i]} ${num(r[i], 2)}  ${AXIS_NAME[j]} ${num(r[j], 2)} m` + (r[5] ? " (estimated)" : "") : "no frame");
    }
    charts[k].set({points: st[k].pts, crosses: st[k].cr, gapLines: st[k].gl, bounds: b, ring: last ? [last[i], last[j]] : null, poly, rect,
                   ringColor: last && last[6] === 0 ? POINT_COLORS[3] : null,
                   pick, readout, showReadout: !!hover});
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
  toast("Cleared. A new session starts now.");
};
$("btn-save").onclick = async () => {
  try {
    const r = await api("/api/save", {name: $("save-name").value.trim()});
    $("save-name").value = "";
    L.savedFrames = r.frames;
    toast(`Saved ${r.frames} frames as "${r.name}".`);
  } catch (e) { toast("Not saved: " + e.message); }
};
// Change object: read another rigid body. The server clears the live session and pauses, so
// ask first when it has scored frames that were not saved from this page.
$("btn-body").onclick = async () => {
  const name = $("body-name").value.trim();
  if (!name) { toast("Type the rigid body name first."); return; }
  if (name === L.body) { toast(`Already reading "${name}".`); return; }
  const frames = L.stats ? L.stats.frames : 0;
  const unsaved = frames - L.savedFrames;
  if (unsaved > 0 && !confirm(`Switching to "${name}" clears the live session: ${unsaved} scored frames are not saved.\n\n`
      + "Press Cancel, then Save data, to keep them. Press OK to switch now.")) return;
  try {
    const r = await api("/api/body", {body: name});
    L.body = r.body; $("body-name").value = r.body; $("body-name").blur();
    toast(`Now reading "${r.body}". A new session starts, paused.`);
  } catch (e) { toast("Not changed: " + e.message); }
};
$("body-name").addEventListener("keydown", (e) => {
  if (e.key === "Enter") $("btn-body").click();
  if (e.key === "Escape") { $("body-name").value = L.body; $("body-name").blur(); }
});

document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT" || e.ctrlKey || e.altKey || e.metaKey) return;
  if (!$("live").classList.contains("active")) return;
  if (document.body.classList.contains("view-only")) return;
  if (e.key === "p") $("btn-start").click();
  if (e.key === "s") $("btn-save").click();
  if (e.key === "c") $("btn-clear").click();
});
// Only the computer that runs the tool may change data; other computers only view.
api("/api/role").then((r) => document.body.classList.toggle("view-only", !r.can_change));

// ---------------------------------------------------------------- scoring zone
// A four-sided area on the floor (and an optional z range). With "Score only inside the scoring zone"
// on, only frames inside it are scored (README 3). Edit it on its map (drag the corners) or in
// the table; Save sends it to the server, which keeps it for every computer. A session uses one
// zone: zone and switch change only before its first Start (ZLOCK, from stats.zone_locked).
const ZONE_LOCKED_TEXT = "A session uses one zone: save the session, press Pause and Clear, then change the zone.";
let ZONE_ONLY = true, ZLOCK = false;
let ZONE = null, zoneShown = "?", ZQ = null, ZZ = [null, null], zUnsaved = false, zDirty = true, zDrag = -1;
const zmap = new Chart($("z-map"), {equal: true, cachePoints: true, xLabel: "x (m)", yLabel: "y (m)"});
const r2 = (v) => Math.round(v * 100) / 100;
const zoneText = (z) => !z ? "whole space" : [z.quad ? "corners " + z.quad.map((p) => `(${r2(p[0])}, ${r2(p[1])})`).join(" ") : "",
  z.z ? `z ${z.z[0] ?? "…"} to ${z.z[1] ?? "…"}` : ""].filter(Boolean).join(", ");
function defaultQuad() {   // a first zone to drag: the area covered so far, or 2 m x 2 m
  const b = LM.xy.b;
  const [x0, x1, y0, y1] = isFinite(b[0]) && b[1] - b[0] > 0.2 && b[3] - b[2] > 0.2 ? b.map(r2) : [-1, 1, -1, 1];
  return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
}
for (let i = 0; i < 4; i++) {
  $("z-rows").insertAdjacentHTML("beforeend",
    `<tr><th>${i + 1}</th><td><input type="number" step="0.05" id="zq-${i}-0"></td><td><input type="number" step="0.05" id="zq-${i}-1"></td></tr>`);
}
function fillZoneInputs() {
  for (let i = 0; i < 4; i++) for (const n of [0, 1]) {
    const inp = $(`zq-${i}-${n}`); if (document.activeElement !== inp) inp.value = ZQ ? ZQ[i][n] : "";
  }
  for (const n of [0, 1]) { const inp = $(`z-z${n}`); if (document.activeElement !== inp) inp.value = ZZ[n] ?? ""; }
}
function setZoneState() {
  const st = $("z-state");
  st.className = "zstate" + (zUnsaved && !ZLOCK ? " unsaved" : "");
  st.textContent = ZLOCK ? "Locked for this session" : zUnsaved ? "Not saved yet"
    : !ZONE ? "No zone: the whole space is scored" : ZONE_ONLY ? "Saved" : "Saved, not used: the whole space is scored";
  $("z-lock-note").hidden = !ZLOCK; $("z-lock-note").textContent = ZONE_LOCKED_TEXT;
  $("z-only").checked = ZONE_ONLY;
  for (const el of document.querySelectorAll("table.zone input, #z-save, #z-only")) el.disabled = ZLOCK;
  $("z-only-label").title = ZLOCK ? ZONE_LOCKED_TEXT : "On: only frames inside the scoring zone are scored. Off: the whole space is scored (the zone is kept).";
}
// The zone of the live session (from the stats); the editor follows it unless edited.
function showZone(z, only = true, locked = false) {
  const key = JSON.stringify([z || null, !!only, !!locked]);
  if (key === zoneShown) return;
  zoneShown = key; ZONE = z || null; ZONE_ONLY = !!only; ZLOCK = !!locked; D.dirty = true;
  if (ZLOCK) zUnsaved = false;   // edits made before the Start are dropped
  $("s-where").textContent = "· " + (ZONE && ZONE_ONLY ? "in the scoring zone" : "whole space");
  if (!zUnsaved) {
    ZQ = ZONE && ZONE.quad ? ZONE.quad.map((p) => p.slice()) : null;
    ZZ = ZONE && ZONE.z ? ZONE.z.slice() : [null, null];
    fillZoneInputs(); zDirty = true;
  }
  setZoneState();
}
function zoneEdited() { zUnsaved = true; zDirty = true; setZoneState(); }
document.querySelector("table.zone").addEventListener("input", () => {
  const q = [0, 1, 2, 3].map((i) => [0, 1].map((n) => $(`zq-${i}-${n}`).value.trim()));
  if (q.every((p) => p.every((t) => t !== "" && isFinite(Number(t))))) ZQ = q.map((p) => p.map(Number));
  ZZ = [0, 1].map((n) => { const t = $(`z-z${n}`).value.trim(); return t === "" ? null : Number(t); });
  zoneEdited();
});
document.querySelector("table.zone").addEventListener("keydown", (e) => { if (e.key === "Enter") $("z-save").click(); });
async function saveZone(zone, only) {
  try {
    const r = await api("/api/zone", {zone, zone_only: only});
    zUnsaved = false; zoneShown = "?"; showZone(r.zone, r.zone_only, r.locked);
    toast(!r.zone ? "No scoring zone: the whole space is scored." : r.zone_only ? "Scoring zone saved." : "Zone saved, not used: the whole space is scored.");
  } catch (e) { toast("Not saved: " + e.message); zoneShown = "?"; setZoneState(); }
}
$("z-save").onclick = () => {
  if (!ZQ) ZQ = defaultQuad();
  saveZone({quad: ZQ, z: ZZ.some((v) => v !== null) ? ZZ : null}, $("z-only").checked);
};
// The switch keeps the zone and only says whether it is used.
$("z-only").onchange = () => saveZone(ZONE, $("z-only").checked);
// drag a corner (the map's ranges stay fixed while dragging)
const zc = $("z-map");
const zPx = (q) => [zmap.pad.l + (q[0] - zmap.x0) * zmap.sx, zmap.pad.t + zmap.ph - (q[1] - zmap.y0) * zmap.sy];
const zMouse = (e) => { const r = zc.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
const zHit = (m) => (ZQ || []).findIndex((q) => { const p = zPx(q); return Math.hypot(p[0] - m[0], p[1] - m[1]) < 12; });
zc.addEventListener("mousedown", (e) => {
  if (document.body.classList.contains("view-only") || ZLOCK || e.button !== 0) return;
  if (!ZQ) { ZQ = defaultQuad(); fillZoneInputs(); zoneEdited(); }
  zDrag = zHit(zMouse(e));
  if (zDrag >= 0) { zmap.o.frozen = zmap.r.slice(); e.preventDefault(); }
});
window.addEventListener("mousemove", (e) => {
  if (zDrag < 0) {
    if (e.target === zc) zc.style.cursor = !document.body.classList.contains("view-only") && !ZLOCK && zHit(zMouse(e)) >= 0 ? "grab" : "";
    return;
  }
  const m = zMouse(e);
  ZQ[zDrag] = [r2(zmap.x0 + (m[0] - zmap.pad.l) / zmap.sx), r2(zmap.y0 + (zmap.pad.t + zmap.ph - m[1]) / zmap.sy)];
  zc.style.cursor = "grabbing"; fillZoneInputs(); zoneEdited();
});
window.addEventListener("mouseup", () => {
  if (zDrag < 0) return;
  zDrag = -1; zmap.o.frozen = null; zc.style.cursor = ""; zDirty = true;
});
function drawZoneMap() {
  if (!zDirty && frame % 6) return;   // redraw on a change, else 10 times per second (new frames)
  zDirty = false;
  const q = ZQ, b = LM.xy.b.slice();
  for (const p of q || []) { b[0] = Math.min(b[0], p[0]); b[1] = Math.max(b[1], p[0]); b[2] = Math.min(b[2], p[1]); b[3] = Math.max(b[3], p[1]); }
  const center = q ? [q.reduce((a, p) => a + p[0], 0) / 4, q.reduce((a, p) => a + p[1], 0) / 4] : null;
  const last = L.log.length ? L.log[L.log.length - 1] : null;
  zmap.set({points: LM.xy.pts, bounds: b, poly: q, handles: q, center, ring: last ? [last[1], last[2]] : null,
            ringColor: last && last[6] === 0 ? POINT_COLORS[3] : null});
  zmap.draw();
}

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

// ---------------------------------------------------------------- saved sessions
// win: the time range [a, b] (s from the start) the time charts are zoomed to; null = all.
const D = {name: null, data: null, hover: null, maps: newMapStore(), dirty: true, win: null, panFrom: null};
function hoverDetail(t) { D.hover = t; D.dirty = true; }
const zoomDetail = (a, b) => { D.win = [a, Math.max(b, a + 0.05)]; D.dirty = true; showZoom(); };
const resetZoomDetail = () => { D.win = null; D.dirty = true; showZoom(); };
const detailEnd = () => { const d = D.data; return d && d.log.length ? Math.max(d.log[d.log.length - 1][0] - d.t0, 0.5) : 1; };
// Shift+drag on a zoomed time chart: move the zoomed range in time, inside the session.
function panDetail(phase, dx) {
  if (!D.win) return;
  if (phase !== "move") { D.panFrom = null; return; }
  if (!D.panFrom) D.panFrom = D.win.slice();
  const span = D.panFrom[1] - D.panFrom[0];
  const a = Math.max(0, Math.min(detailEnd() - span, D.panFrom[0] - dx));
  D.win = [a, a + span]; D.dirty = true;
}
const timeOpts = {onHover: hoverDetail, onSelect: zoomDetail, onReset: resetZoomDetail, onPan: panDetail};
const detail = {
  rate: new Chart($("d-rate"), Object.assign({yMin: 0}, timeOpts)),
  z: new Chart($("d-z"), Object.assign({yMin: 0, yMaxAtLeast: 2, xLabel: "time from the start (s)"}, timeOpts)),
  xy: new Chart($("d-xy"), mapOpts("saved", "xy", "x (m)", "y (m)")),
  yz: new Chart($("d-yz"), mapOpts("saved", "yz", "y (m)", "z (m)")),
  xz: new Chart($("d-xz"), mapOpts("saved", "xz", "x (m)", "z (m)")),
};

async function loadSaves() {
  const list = await api("/api/saves");
  const ul = $("save-list");
  ul.innerHTML = "";
  if (!list.length) ul.innerHTML = '<li class="empty">No saved session yet.</li>';
  for (const s of list) {
    const li = document.createElement("li");
    li.dataset.name = s.name;
    li.className = s.name === D.name ? "active" : "";
    const obj = s.body ? `${s.body} · ` : "";   // old saves have no body name
    const meta = obj + (s.frames !== undefined
      ? `${s.saved.replace("T", " ")} · ${s.frames} frames · ${s.lost_percent}% lost · ${s.duration_s} s` : s.saved.replace("T", " "));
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
  D.name = name; D.data = null; D.hover = null; D.dirty = true; D.win = null; showZoom();
  for (const li of $("save-list").children) li.classList.toggle("active", li.dataset.name === name);
  $("btn-rename").disabled = $("btn-delete").disabled = !name;
  $("btn-download").style.display = name ? "" : "none";
  $("d-title").textContent = name || "Select a session";
  $("d-stats").innerHTML = "";
  if (!name) return;
  $("btn-download").href = `/api/saves/${encodeURIComponent(name)}/data.csv`;
  const d = await api(`/api/saves/${encodeURIComponent(name)}`);
  if (D.name !== name) return;
  D.data = d;
  D.maps = newMapStore();
  addToMaps(D.maps, d.log, d.gaps);
  const s = d.stats, i = d.info;
  if (i.body) {   // the object of the save (old saves have none)
    const sub = document.createElement("span");
    sub.className = "sub"; sub.textContent = ` · object ${i.body}`;
    $("d-title").appendChild(sub);
  }
  // A save is scored with its own zone (d.zone, d.zone_only); old saves have none (whole space).
  const used = d.zone_saved && d.zone_only && d.zone;
  const where = !d.zone_saved ? "no zone saved: whole space" : !d.zone ? "whole space"
    : d.zone_only ? zoneText(d.zone) : `whole space <small>(zone kept, not used: ${zoneText(d.zone)})</small>`;
  $("d-stats").innerHTML = `
    <div class="stat"><div class="label">Duration</div><div class="value">${(i.duration_s ?? 0).toFixed(1)} <small>s</small></div></div>
    <div class="stat"><div class="label">Lost frames</div><div class="value">${s.lost_percent.toFixed(1)}% <small>(${s.lost})</small></div></div>
    <div class="stat"><div class="label">Frames scored</div><div class="value">${s.frames}</div></div>
    <div class="stat"><div class="label">Gaps</div><div class="value">${s.gaps}</div></div>
    <div class="stat wide"><div class="label" title="Not lost, but received more than 1.5 periods after the frame before (network delay)">Late frames</div><div class="value">${lateText(s)}</div></div>
    <div class="stat wide"><div class="label">Scored in</div><div class="value" style="font-size:18px">${where}${used ? ` <small>(all started frames: ${s.all.lost_percent.toFixed(1)}% lost${s.all.late !== undefined ? `, ${s.all.late_percent.toFixed(1)}% late` : ""}, ${s.all.frames} frames)</small>` : ""}</div></div>`;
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
  const t0 = d.t0;
  detail.rate.o.xRange = detail.z.o.xRange = D.win || [0, detailEnd()];
  const rate = d.rate.map((p) => [p[0] - t0, p[1]]);
  const zpts = d.log.map((p) => [p[0] - t0, p[3], colourOf(p), p[5] || 0]);
  const [rr, zr] = timeReadouts(D.hover, rate, zpts);
  detail.rate.set({dots: rateDots(rate, zpts), hline: {y: d.fps, label: `expected ${d.fps} Hz`}, readout: rr});
  detail.z.set({points: zpts, readout: zr});
  detail.rate.cursor = detail.z.cursor = D.hover;
  detail.rate.draw(); detail.z.draw();
  drawMaps(detail, D.maps, null, hoverFrame(D.hover, d.log, t0), d.zone_saved && d.zone_only ? d.zone : null);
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
// "Reset view": back to the automatic view (or the Axes ranges) of that map.
for (const b of document.querySelectorAll("button.reset-view")) {
  b.onclick = () => (b.closest("#saved") ? detail : live)[b.dataset.map].resetView();
}
// "Reset zoom": the time charts of that tab show their full time range again.
for (const b of document.querySelectorAll("button.reset-zoom")) {
  b.onclick = () => (b.closest("#saved") ? resetZoomDetail : resetZoomLive)();
}
showTab();
connect();
loop();
