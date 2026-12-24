// Small canvas charts for mocap_rate_tracking (no external library, works offline).
// A Chart draws: grid and axis ticks, lines, coloured points, gap lines, crosses, a ring marker,
// a dashed reference line, and a vertical mouse cursor with a value box.
"use strict";

const COLORS = {ink: "#191919", ink2: "#5c5c5c", grid: "#e9ebee", axis: "#b9bdc3",
                good: "#0aac23", low: "#fbb315", bad: "#dc3c3d", blue: "#1f6fd1",
                pick: "#8e3fd6"};
// point colours by index: 0 good, 1 low, 2 bad, 3 outside the scoring zone (gray)
const POINT_COLORS = [COLORS.good, COLORS.low, COLORS.bad, "#b4b8be"];
// points added while the maps were paused: faded gray, drawn below all other points
const PAUSED_COLOR = "rgba(150, 155, 162, 0.18)";

function niceStep(span, target) {
  const raw = span / Math.max(1, target);
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * mag >= raw) return m * mag;
  return 10 * mag;
}

function fmt(v, step) {
  const d = Math.max(0, -Math.floor(Math.log10(step) + 1e-9));
  return (Math.abs(v) < step / 1e6 ? 0 : v).toFixed(Math.min(d, 3)).replace("-", "−");
}

class Chart {
  // opts: {equal: bool (1:1 scale, for maps), xRange: [a, b] fixed, yMin, yMinSpan,
  //        xLabel, yLabel, onHover(x or null), fixed: [xmin, xmax, ymin, ymax] set by the user
  //        (null = automatic; a map with all four set shows exactly that range),
  //        onPan(phase, dx): mouse drag (shift+drag when onSelect is set); phase "move"
//        (dx in x units since the press) or "end",
//        onSelect(a, b): time charts: a drag marks an x range [a, b] to zoom into (as in W&B),
//        onReset(): double-click on a time chart (back to the full time range),
//        zoom: maps only: mouse wheel zooms around the mouse, drag moves, double-click goes back
//        to the automatic view; onView(zoomed) is called after each change}
  constructor(canvas, opts) {
    this.c = canvas;
    this.o = Object.assign({yMinSpan: 0.5}, opts || {});
    this.data = {};
    this.cursor = null;
    this.pad = {l: this.o.yLabel ? 74 : 56, r: 14, t: 10, b: this.o.xLabel ? 44 : 26};
    this.view = null;   // zoomed view {cx, cy, k}: centre (m) and metres per pixel; null = automatic
    this.sel = null;    // x range [a, b] being marked with the mouse (onSelect), drawn as a blue band
    if (this.o.zoom) this.addZoom(canvas);
    if (this.o.onHover) {
      canvas.addEventListener("mousemove", (e) => {
        const r = canvas.getBoundingClientRect();
        const px = e.clientX - r.left;
        if (px < this.pad.l || px > r.width - this.pad.r) return this.o.onHover(null);
        this.o.onHover(this.x0 + (px - this.pad.l) / this.sx);
      });
      canvas.addEventListener("mouseleave", () => this.o.onHover(null));
    }
    if (this.o.onPan || this.o.onSelect) {
      // A drag starts after the mouse moved 4 px with the button down; a plain click does nothing.
      // With onSelect, a drag marks an x range to zoom into and shift+drag moves in time (onPan).
      let from = null, mode = null, moved = false;
      const xAt = (clientX) => {   // x value under the mouse, kept inside the plot
        const r = canvas.getBoundingClientRect(), w = r.width - this.pad.l - this.pad.r;
        return this.x0 + Math.max(0, Math.min(w, clientX - r.left - this.pad.l)) / this.sx;
      };
      canvas.addEventListener("mousedown", (e) => {
        if (e.button !== 0 || !this.sx) return;
        mode = this.o.onSelect && !(e.shiftKey && this.o.onPan) ? "select" : this.o.onPan ? "pan" : null;
        if (!mode) return;
        from = e.clientX; moved = false; e.preventDefault();
        if (mode === "select") this.selFrom = xAt(e.clientX);
      });
      window.addEventListener("mousemove", (e) => {
        if (from === null || !this.sx) return;
        if (!moved && Math.abs(e.clientX - from) < 4) return;
        moved = true;
        if (mode === "pan") {
          canvas.classList.add("dragging");
          this.o.onPan("move", (e.clientX - from) / this.sx);
        } else {
          this.sel = [this.selFrom, xAt(e.clientX)];
          this.draw();
        }
      });
      window.addEventListener("mouseup", () => {
        if (from !== null && moved) {
          if (mode === "pan") this.o.onPan("end", 0);
          else if (this.sel) {
            const [a, b] = this.sel;
            this.sel = null;
            if (Math.abs(b - a) * this.sx >= 4) this.o.onSelect(Math.min(a, b), Math.max(a, b));
            this.draw();
          }
        }
        from = null; mode = null;
        canvas.classList.remove("dragging");
      });
      if (this.o.onReset) canvas.addEventListener("dblclick", () => this.o.onReset());
    }
  }

  addZoom(canvas) {
    const changed = () => { if (this.o.onView) this.o.onView(!!this.view); };
    const current = () => {   // the shown view as {cx, cy, k}, to start a zoom or a move from it
      const [x0, x1, y0, y1] = this.r;
      return this.view || {cx: (x0 + x1) / 2, cy: (y0 + y1) / 2, k: 1 / this.sx};
    };
    canvas.addEventListener("wheel", (e) => {
      if (!this.sx) return;
      e.preventDefault();
      const r = canvas.getBoundingClientRect(), v = current();
      const mx = this.x0 + (e.clientX - r.left - this.pad.l) / this.sx;
      const my = this.y0 + (this.pad.t + this.ph - (e.clientY - r.top)) / this.sy;
      const f = Math.exp(Math.max(-0.5, Math.min(0.5, e.deltaY * 0.0015)));   // > 1 zooms out
      this.view = {cx: mx - (mx - v.cx) * f, cy: my - (my - v.cy) * f, k: Math.max(1e-4, Math.min(1, v.k * f))};
      changed();
    }, {passive: false});
    let from = null;
    canvas.addEventListener("mousedown", (e) => {
      if (e.button !== 0 || !this.sx) return;
      from = {x: e.clientX, y: e.clientY, v: current()};
      e.preventDefault();
    });
    window.addEventListener("mousemove", (e) => {
      if (!from) return;
      const dx = e.clientX - from.x, dy = e.clientY - from.y;
      if (!this.view && Math.hypot(dx, dy) < 4) return;   // a plain click does not move the map
      canvas.classList.add("dragging");
      this.view = {cx: from.v.cx - dx * from.v.k, cy: from.v.cy + dy * from.v.k, k: from.v.k};
      changed();
    });
    window.addEventListener("mouseup", () => { from = null; canvas.classList.remove("dragging"); });
    canvas.addEventListener("dblclick", () => this.resetView());
  }

  resetView() {
    this.view = null;
    if (this.o.onView) this.o.onView(false);
  }

  // data: {lines: [{pts: [[x, y]], color, width}], dots: [[x, y, color]], points: [[x, y, colourIndex]],
  //        points: a 4th value 1 draws the point hollow (estimated, for a lost frame),
//        crosses: [[x, y, size]], gapLines: [[[x, y], [x, y]]] (dashed red, above the points), underPoints: [[x, y]], ring: [x, y], ringColor, pick: [x, y], showReadout, hline: {y, label}, readout: "text"}
  set(data) { this.data = data; }

  ranges(w, h) {
    const d = this.data;
    if (this.o.frozen) return this.o.frozen;   // kept while a corner of the zone is dragged
    if (this.view) {   // zoomed or moved by the user (maps)
      const {cx, cy, k} = this.view;
      return [cx - (k * w) / 2, cx + (k * w) / 2, cy - (k * h) / 2, cy + (k * h) / 2];
    }
    if (d.bounds) {   // [xmin, xmax, ymin, ymax] given by the caller: no scan of all points
      let [x0, x1, y0, y1] = d.bounds;
      if (!isFinite(x0)) { x0 = 0; x1 = 1; y0 = 0; y1 = 1; }
      return this.fit(x0, x1, y0, y1, w, h);
    }
    let xs = [], ys = [];
    const take = (x, y) => { xs.push(x); ys.push(y); };
    (d.lines || []).forEach((l) => l.pts.forEach((p) => take(p[0], p[1])));
    (d.points || []).forEach((p) => take(p[0], p[1]));
    (d.crosses || []).forEach((p) => take(p[0], p[1]));
    let x0, x1, y0, y1;
    const min = (a) => a.reduce((m, v) => (v < m ? v : m), Infinity);
    const max = (a) => a.reduce((m, v) => (v > m ? v : m), -Infinity);
    if (this.o.xRange) [x0, x1] = this.o.xRange;
    else if (xs.length) { x0 = min(xs); x1 = max(xs); } else { x0 = 0; x1 = 1; }
    if (this.o.yRange) [y0, y1] = this.o.yRange;
    else if (ys.length) { y0 = min(ys); y1 = max(ys); } else { y0 = 0; y1 = 1; }
    return this.fit(x0, x1, y0, y1, w, h);
  }

  fit(x0, x1, y0, y1, w, h) {
    if (this.o.yMin !== undefined) y0 = Math.min(this.o.yMin, y0);
    if (this.o.yMaxAtLeast !== undefined) y1 = Math.max(this.o.yMaxAtLeast, y1);
    if (this.o.equal) {
      // 1:1 scale: pad the data by 0.3 m, then widen one axis to fit the box shape.
      x0 -= 0.3; x1 += 0.3; y0 -= 0.3; y1 += 0.3;
      const k = Math.max((x1 - x0) / w, (y1 - y0) / h);
      const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
      x0 = cx - (k * w) / 2; x1 = cx + (k * w) / 2;
      y0 = cy - (k * h) / 2; y1 = cy + (k * h) / 2;
    } else if (!this.o.yRange) {
      if (y1 - y0 < this.o.yMinSpan) { const c = (y0 + y1) / 2; y0 = c - this.o.yMinSpan / 2; y1 = c + this.o.yMinSpan / 2; }
      const m = (y1 - y0) * 0.06; y1 += m; if (this.o.yMin === undefined) y0 -= m;
    }
    const f = this.o.fixed;
    if (f) {
      if (f[0] != null) x0 = f[0]; if (f[1] != null) x1 = f[1];
      if (f[2] != null) y0 = f[2]; if (f[3] != null) y1 = f[3];
      if (y1 - y0 < 1e-9) y1 = y0 + 1;
    }
    if (x1 - x0 < 1e-9) x1 = x0 + 1;
    return [x0, x1, y0, y1];
  }

  draw() {
    const c = this.c, dpr = window.devicePixelRatio || 1;
    const W = c.clientWidth, H = c.clientHeight;
    if (!W || !H) return;
    if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) {
      c.width = Math.round(W * dpr); c.height = Math.round(H * dpr);
    }
    const g = c.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, W, H);
    const p = this.pad, w = W - p.l - p.r, h = H - p.t - p.b;
    const [x0, x1, y0, y1] = this.ranges(w, h);
    this.x0 = x0; this.sx = w / (x1 - x0);
    this.y0 = y0; this.sy = h / (y1 - y0); this.ph = h; this.r = [x0, x1, y0, y1];
    const X = (x) => p.l + (x - x0) * this.sx;
    const Y = (y) => p.t + h - (y - y0) * (h / (y1 - y0));
    const font = Chart.font || (Chart.font = getComputedStyle(document.body).fontFamily);

    // grid and tick labels
    g.font = `14px ${font}`;
    g.fillStyle = COLORS.ink2;
    g.strokeStyle = COLORS.grid;
    g.lineWidth = 1;
    const sxStep = niceStep(x1 - x0, Math.max(3, Math.floor(w / 90)));
    g.textAlign = "center"; g.textBaseline = "top";
    for (let v = Math.ceil(x0 / sxStep) * sxStep; v <= x1 + 1e-9; v += sxStep) {
      const px = Math.round(X(v)) + 0.5;
      g.beginPath(); g.moveTo(px, p.t); g.lineTo(px, p.t + h); g.stroke();
      g.fillText(fmt(v, sxStep), px, p.t + h + 6);
    }
    const syStep = niceStep(y1 - y0, Math.max(3, Math.floor(h / 50)));
    g.textAlign = "right"; g.textBaseline = "middle";
    for (let v = Math.ceil(y0 / syStep) * syStep; v <= y1 + 1e-9; v += syStep) {
      const py = Math.round(Y(v)) + 0.5;
      g.beginPath(); g.moveTo(p.l, py); g.lineTo(p.l + w, py); g.stroke();
      g.fillText(fmt(v, syStep), p.l - 8, py);
    }
    g.strokeStyle = COLORS.axis;
    g.beginPath(); g.moveTo(p.l + 0.5, p.t); g.lineTo(p.l + 0.5, p.t + h + 0.5); g.lineTo(p.l + w, p.t + h + 0.5); g.stroke();
    if (this.o.xLabel) {
      g.textAlign = "center"; g.textBaseline = "bottom"; g.fillStyle = COLORS.ink;
      g.fillText(this.o.xLabel, p.l + w / 2, H - 2);
    }
    if (this.o.yLabel) {   // name of the vertical axis, turned to read upwards
      g.save(); g.translate(4, p.t + h / 2); g.rotate(-Math.PI / 2);
      g.textAlign = "center"; g.textBaseline = "top"; g.fillStyle = COLORS.ink;
      g.fillText(this.o.yLabel, 0, 0); g.restore();
    }

    g.save();
    g.beginPath(); g.rect(p.l, p.t - 2, w + 2, h + 4); g.clip();
    const d = this.data;
    if (d.hline) {
      g.setLineDash([5, 4]); g.strokeStyle = COLORS.ink2; g.lineWidth = 1;
      g.beginPath(); g.moveTo(p.l, Y(d.hline.y)); g.lineTo(p.l + w, Y(d.hline.y)); g.stroke();
      g.setLineDash([]);
      g.fillStyle = COLORS.ink2; g.textAlign = "left"; g.textBaseline = "bottom";
      g.fillText(d.hline.label, p.l + 6, Y(d.hline.y) - 3);
    }
    // the scoring zone: poly = closed polygon, rect = [x0, x1, y0, y1] (null = no limit)
    g.setLineDash([6, 4]); g.strokeStyle = COLORS.blue; g.lineWidth = 1.8;
    if (d.poly) {
      g.beginPath(); d.poly.forEach((q, i) => (i ? g.lineTo(X(q[0]), Y(q[1])) : g.moveTo(X(q[0]), Y(q[1])))); g.closePath(); g.stroke();
    }
    if (d.rect) {
      const [a, b, c2, e] = d.rect;
      const rx0 = a == null ? x0 - 1 : a, rx1 = b == null ? x1 + 1 : b, ry0 = c2 == null ? y0 - 1 : c2, ry1 = e == null ? y1 + 1 : e;
      g.strokeRect(X(rx0), Y(ry1), X(rx1) - X(rx0), Y(ry0) - Y(ry1));
    }
    g.setLineDash([]);
    for (const l of d.lines || []) {
      g.strokeStyle = l.color; g.lineWidth = l.width || 2; g.lineJoin = "round";
      g.beginPath();
      l.pts.forEach((q, i) => (i ? g.lineTo(X(q[0]), Y(q[1])) : g.moveTo(X(q[0]), Y(q[1]))));
      g.stroke();
    }
    for (const q of d.dots || []) {
      g.fillStyle = q[2];
      g.beginPath(); g.arc(X(q[0]), Y(q[1]), 2.5, 0, 2 * Math.PI); g.fill();
    }
    const r = this.o.pointSize || 2.2;
    const pts = d.points || [], under = d.underPoints || [];
    if (this.o.cachePoints) {
      // Points are kept on second canvases, one per list: "under" (points added while the maps
      // were paused, faded gray) below "main". Only new points are drawn, unless the axes, the
      // size or the list changed. The caller appends to the same arrays.
      const key = [c.width, c.height, x0, x1, y0, y1].join(",");
      this.layers = this.layers || {};
      g.setTransform(1, 0, 0, 1, 0, 0);
      for (const [name, list, style] of [["under", under, PAUSED_COLOR], ["main", pts, null]]) {
        const ly = this.layers[name] || (this.layers[name] = {cv: document.createElement("canvas")});
        if (ly.key !== key || ly.pts !== list || ly.drawn > list.length) {
          ly.cv.width = c.width; ly.cv.height = c.height;
          ly.key = key; ly.pts = list; ly.drawn = 0;
        }
        const lg = ly.cv.getContext("2d");
        lg.setTransform(dpr, 0, 0, dpr, 0, 0);
        let ci = -1;
        if (style) lg.fillStyle = style;
        lg.lineWidth = 1.3;
        for (let k = ly.drawn; k < list.length; k++) {
          const q = list[k];
          if (!style && q[2] !== ci) { ci = q[2]; lg.fillStyle = lg.strokeStyle = POINT_COLORS[ci]; }
          if (q[3]) lg.strokeRect(X(q[0]) - r - 0.5, Y(q[1]) - r - 0.5, 2 * r + 1, 2 * r + 1);   // estimated: hollow
          else lg.fillRect(X(q[0]) - r, Y(q[1]) - r, 2 * r, 2 * r);
        }
        ly.drawn = list.length;
        if (list.length) g.drawImage(ly.cv, 0, 0);
      }
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
    } else {
      g.fillStyle = PAUSED_COLOR;
      for (const q of under) g.fillRect(X(q[0]) - r, Y(q[1]) - r, 2 * r, 2 * r);
      g.lineWidth = 1.3;
      for (const ci of [3, 0, 1, 2]) {   // outside the zone first, then good; bad last (on top)
        g.fillStyle = g.strokeStyle = POINT_COLORS[ci];
        for (const q of pts) {
          if (q[2] !== ci) continue;
          if (q[3]) g.strokeRect(X(q[0]) - r - 0.5, Y(q[1]) - r - 0.5, 2 * r + 1, 2 * r + 1);   // estimated: hollow
          else g.fillRect(X(q[0]) - r, Y(q[1]) - r, 2 * r, 2 * r);
        }
      }
    }
    g.strokeStyle = COLORS.bad; g.lineWidth = 2.5; g.setLineDash([6, 4]);
    g.beginPath();
    for (const [a, b] of d.gapLines || []) { g.moveTo(X(a[0]), Y(a[1])); g.lineTo(X(b[0]), Y(b[1])); }
    g.stroke();
    g.setLineDash([]); g.lineWidth = 2;
    for (const q of d.crosses || []) {
      const s = 4 + Math.min(q[2], 100) * 0.08, cx = X(q[0]), cy = Y(q[1]);
      g.beginPath(); g.moveTo(cx - s, cy - s); g.lineTo(cx + s, cy + s); g.moveTo(cx - s, cy + s); g.lineTo(cx + s, cy - s); g.stroke();
    }
    if (d.handles) {   // corners of the zone that can be dragged, numbered 1-4
      d.handles.forEach((q, i) => {
        g.fillStyle = "#fff"; g.strokeStyle = COLORS.blue; g.lineWidth = 2.5;
        g.beginPath(); g.arc(X(q[0]), Y(q[1]), 8, 0, 2 * Math.PI); g.fill(); g.stroke();
        g.fillStyle = COLORS.blue; g.font = `bold 11px ${font}`; g.textAlign = "center"; g.textBaseline = "middle";
        g.fillText(String(i + 1), X(q[0]), Y(q[1]) + 0.5);
      });
    }
    if (d.center) {   // centre of the zone: a small x-y frame (x red, y green, as in RViz)
      const cx = X(d.center[0]), cy = Y(d.center[1]), L = 30;
      const arrow = (dx, dy, color, name) => {
        const ex = cx + dx * L, ey = cy + dy * L;
        for (const [w, c] of [[6, "#fff"], [3, color]]) {   // white edge first, so it shows on points
          g.strokeStyle = c; g.fillStyle = c; g.lineWidth = w; g.lineCap = "round";
          g.beginPath(); g.moveTo(cx, cy); g.lineTo(ex - dx * 6, ey - dy * 6); g.stroke();
          g.beginPath();   // arrow head
          g.moveTo(ex + dx * (w - 3), ey + dy * (w - 3));
          g.lineTo(ex - dx * 9 - dy * (5 + w / 3), ey - dy * 9 + dx * (5 + w / 3));
          g.lineTo(ex - dx * 9 + dy * (5 + w / 3), ey - dy * 9 - dx * (5 + w / 3));
          g.closePath(); if (c === "#fff") g.stroke(); g.fill();
        }
        g.font = `bold 13px ${font}`; g.textAlign = "center"; g.textBaseline = "middle";
        g.lineWidth = 4; g.strokeStyle = "#fff"; g.fillStyle = color;
        const lx = ex + dx * 10 + dy * 10, ly = ey + dy * 10 - dx * 10;
        g.strokeText(name, lx, ly); g.fillText(name, lx, ly);
      };
      arrow(1, 0, "#c62828", "x");    // +x to the right
      arrow(0, -1, "#1b7f2a", "y");   // +y up (screen y goes down)
      g.lineCap = "butt";
      g.fillStyle = COLORS.ink;
      g.beginPath(); g.arc(cx, cy, 3, 0, 2 * Math.PI); g.fill();
    }
    if (d.ring) {   // the body now: a dot in a small ring, drawn last over a white disc,
                    // so old points never cover it
      const cx = X(d.ring[0]), cy = Y(d.ring[1]);
      g.fillStyle = "#fff";
      g.beginPath(); g.arc(cx, cy, 10.5, 0, 2 * Math.PI); g.fill();
      g.strokeStyle = d.ringColor || COLORS.ink; g.lineWidth = 2;
      g.beginPath(); g.arc(cx, cy, 8, 0, 2 * Math.PI); g.stroke();
      g.fillStyle = d.ringColor || COLORS.ink;
      g.beginPath(); g.arc(cx, cy, 3.5, 0, 2 * Math.PI); g.fill();
    }
    if (d.pick) {   // the frame at the time under the mouse (time charts): a purple dot, on top
      const cx = X(d.pick[0]), cy = Y(d.pick[1]);
      g.fillStyle = "#fff";
      g.beginPath(); g.arc(cx, cy, 8.5, 0, 2 * Math.PI); g.fill();
      g.fillStyle = COLORS.pick;
      g.beginPath(); g.arc(cx, cy, 6, 0, 2 * Math.PI); g.fill();
    }
    if (this.sel) {   // the x range being marked to zoom into
      const a = X(Math.min(...this.sel)), b = X(Math.max(...this.sel));
      g.fillStyle = "rgba(31, 111, 209, 0.12)"; g.fillRect(a, p.t, b - a, h);
      g.strokeStyle = COLORS.blue; g.lineWidth = 1;
      g.beginPath(); g.moveTo(Math.round(a) + 0.5, p.t); g.lineTo(Math.round(a) + 0.5, p.t + h);
      g.moveTo(Math.round(b) + 0.5, p.t); g.lineTo(Math.round(b) + 0.5, p.t + h); g.stroke();
    }
    if (this.cursor !== null && this.cursor >= x0 && this.cursor <= x1) {
      g.strokeStyle = COLORS.ink; g.lineWidth = 1;
      const px = Math.round(X(this.cursor)) + 0.5;
      g.beginPath(); g.moveTo(px, p.t); g.lineTo(px, p.t + h); g.stroke();
    }
    g.restore();
    if ((this.cursor !== null || d.showReadout) && d.readout) {
      g.font = `14px ${font}`;
      const tw = g.measureText(d.readout).width;
      g.fillStyle = "rgba(255,255,255,0.94)"; g.strokeStyle = COLORS.axis; g.lineWidth = 1;
      g.beginPath(); g.roundRect(p.l + 8, p.t + h - 34, tw + 16, 26, 6); g.fill(); g.stroke();
      g.fillStyle = COLORS.ink; g.textAlign = "left"; g.textBaseline = "middle";
      g.fillText(d.readout, p.l + 16, p.t + h - 21);
    }
  }
}

// The rate samples as dots, not joined by lines: red where no frame came (rate 0); gray when the
// body was outside the scoring zone at that time (zpts: [t, z, colourIndex], 3 = outside); else blue.
function rateDots(pts, zpts) {
  return pts.map((q) => {
    if (q[1] <= 0) return [q[0], q[1], COLORS.bad];
    const f = zpts ? nearest(zpts, q[0], 0.15) : null;
    return [q[0], q[1], f && f[2] === 3 ? POINT_COLORS[3] : COLORS.blue];
  });
}

// Index of the first item of pts (sorted by q[0]) with q[0] >= x.
function firstAtOrAfter(pts, x) {
  let lo = 0, hi = pts.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (pts[m][0] < x) lo = m + 1; else hi = m; }
  return lo;
}

// Value of series pts ([[x, y]], sorted by x) nearest to x, if closer than tol.
function nearest(pts, x, tol, key) {
  let lo = 0, hi = pts.length - 1;
  if (hi < 0) return null;
  key = key || ((q) => q[0]);
  while (lo < hi) { const m = (lo + hi) >> 1; if (key(pts[m]) < x) lo = m + 1; else hi = m; }
  let best = lo;
  if (lo > 0 && Math.abs(key(pts[lo - 1]) - x) < Math.abs(key(pts[lo]) - x)) best = lo - 1;
  return Math.abs(key(pts[best]) - x) <= tol ? pts[best] : null;
}
