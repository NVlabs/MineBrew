/* SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
/* Canvas line chart: step or run-time x axis, linear or log y, EMA smoothing, hover readout.
   Series are {label, color, steps, times, values}; times are seconds since the run started. */
(function () {
  "use strict";

  const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const FONT = '11px ui-monospace, "SF Mono", Menlo, Consolas, monospace';

  /* Magnitude picks the decimals; large values go compact: 0.0012 · 0.412 · 12.3 · 4,210 → 4210 · 38.2k */
  function num(v) {
    if (v == null || !isFinite(v)) return "—";
    const a = Math.abs(v);
    if (a === 0) return "0";
    if (a >= 1e9) return `${+(v / 1e9).toPrecision(3)}B`;
    if (a >= 1e6) return `${+(v / 1e6).toPrecision(3)}M`;
    if (a >= 1e4) return `${+(v / 1e3).toPrecision(3)}k`;
    if (a >= 100 || Number.isInteger(v)) return v.toFixed(0);
    if (a >= 10) return v.toFixed(1);
    if (a >= 1) return v.toFixed(2);
    if (a >= 0.01) return v.toFixed(3);
    return `${+v.toPrecision(2)}`;
  }

  /* 1d 6h · 3h 05m · 12m 30s · 40s */
  function duration(s) {
    if (s == null || !isFinite(s)) return "—";
    s = Math.max(0, Math.round(s));
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    if (d) return `${d}d ${h}h`;
    if (h) return `${h}h ${String(m).padStart(2, "0")}m`;
    if (m) return `${m}m ${String(s % 60).padStart(2, "0")}s`;
    return `${s}s`;
  }

  /* Axis label for a run time, seconds as fine as the tick spacing: 1d 6h · 6h · 6h 30m · 45m · 1m 30s · 30s · 0.5s */
  function shortDuration(s, step = 1) {
    if (s < 0) return `-${shortDuration(-s, step)}`;
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    if (d) return h ? `${d}d ${h}h` : `${d}d`;
    if (h) return m ? `${h}h ${m}m` : `${h}h`;
    const sec = tickLabel(s % 60, Math.min(step, 1));
    return m ? (+sec ? `${m}m ${sec}s` : `${m}m`) : `${sec}s`;
  }

  /* Axis label: as many decimals as the tick spacing needs (0.05 → 2, 10 → 0), compact when large. */
  function tickLabel(v, step) {
    if (Math.abs(v) >= 1e4) return num(v);
    return v.toFixed(Math.max(0, Math.min(10, -Math.floor(Math.log10(step) + 1e-9))));
  }

  function niceStep(span, count) {
    const raw = span / count, mag = Math.pow(10, Math.floor(Math.log10(raw))), n = raw / mag;
    return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * mag;
  }
  const TIME_STEPS = [1, 5, 10, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 21600, 43200, 86400, 172800, 604800];
  function ticks(lo, hi, step) {
    const out = [];
    for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) out.push(+v.toPrecision(12));
    return out;
  }

  class Line {
    /* opts: format(value) → text, tick(value, spacing) → axis label, xMode "step" | "time", smoothing 0..0.95, log */
    constructor(host, opts) {
      this.opts = Object.assign({ format: num, tick: tickLabel, xMode: "step", smoothing: 0, log: false }, opts);
      this.series = [];
      this.hoverPx = null;
      host.innerHTML = `<div class="chart-plot"><canvas></canvas><div class="chart-tip"></div><div class="chart-empty">no data</div></div>`;
      const plot = host.firstElementChild;
      this.canvas = plot.querySelector("canvas");
      this.tip = plot.querySelector(".chart-tip");
      this.empty = plot.querySelector(".chart-empty");
      this.observer = new ResizeObserver(() => this.draw());
      this.observer.observe(plot);
      this.canvas.addEventListener("mousemove", (e) => { this.hoverPx = e.offsetX; this.draw(); });
      this.canvas.addEventListener("mouseleave", () => { this.hoverPx = null; this.draw(); });
    }
    setData(series) { this.series = series; this.draw(); }
    setOptions(opts) { Object.assign(this.opts, opts); this.draw(); }
    destroy() { this.observer.disconnect(); }

    /* Plottable points per series; the EMA is debiased like TensorBoard's so early points are not pulled to 0. */
    prepared() {
      const { xMode, smoothing, log } = this.opts;
      return this.series.map((s) => {
        const xs = xMode === "time" ? s.times : s.steps;
        const pts = [];
        let ema = 0, weight = 0;
        s.values.forEach((v, i) => {
          if (v == null || !isFinite(v) || (log && v <= 0) || !xs || xs[i] == null) return;
          ema = smoothing * ema + (1 - smoothing) * v;
          weight = smoothing * weight + (1 - smoothing);
          pts.push({ x: xs[i], raw: v, y: smoothing ? ema / weight : v });
        });
        return { s, pts };
      });
    }

    draw() {
      const c = this.canvas, dpr = window.devicePixelRatio || 1, W = c.clientWidth, H = c.clientHeight;
      if (!W || !H) return;
      if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) { c.width = Math.round(W * dpr); c.height = Math.round(H * dpr); }
      const ctx = c.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, W, H);
      this.tip.style.display = "none";
      const { format, tick, xMode, smoothing, log } = this.opts;
      const data = this.prepared();
      const all = data.flatMap((d) => d.pts);
      this.empty.style.display = all.length ? "none" : "flex";
      if (!all.length) return;

      const ty = log ? Math.log10 : (v) => v;
      let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
      for (const p of all) {
        x0 = Math.min(x0, p.x); x1 = Math.max(x1, p.x);
        y0 = Math.min(y0, ty(p.raw)); y1 = Math.max(y1, ty(p.raw));
      }
      if (x0 === x1) { x0 -= 1; x1 += 1; }
      if (y0 === y1) { const pad = Math.abs(y0) * 0.1 || 1; y0 -= pad; y1 += pad; }
      const yStep = niceStep(y1 - y0, 4);
      y0 = Math.floor(y0 / yStep + 1e-9) * yStep;
      y1 = Math.ceil(y1 / yStep - 1e-9) * yStep;
      const yTicks = ticks(y0, y1, yStep);
      const yLabel = (t) => log ? num(Math.pow(10, t)) : tick(t, yStep);

      ctx.font = FONT;
      const left = Math.ceil(Math.max(...yTicks.map((t) => ctx.measureText(yLabel(t)).width))) + 10, right = 8, top = 6, bottom = 20;
      const pw = W - left - right, ph = H - top - bottom;
      if (pw <= 10 || ph <= 10) return;
      const px = (x) => left + ((x - x0) / (x1 - x0)) * pw;
      const py = (y) => top + (1 - (ty(y) - y0) / (y1 - y0)) * ph;

      const xStep = xMode === "time"
        ? TIME_STEPS.find((s) => (x1 - x0) / s <= 6) || 604800
        : Math.max(1, niceStep(x1 - x0, 5));
      const xLabel = (x) => xMode === "time" ? shortDuration(x, xStep) : tickLabel(x, xStep);

      ctx.strokeStyle = cssVar("--grid");
      ctx.fillStyle = cssVar("--ink-3");
      ctx.lineWidth = 1;
      ctx.textBaseline = "middle";
      ctx.textAlign = "right";
      for (const t of yTicks) {
        const y = Math.round(top + (1 - (t - y0) / (y1 - y0)) * ph) + 0.5;
        ctx.beginPath(); ctx.moveTo(left, y); ctx.lineTo(W - right, y); ctx.stroke();
        ctx.fillText(yLabel(t), left - 6, y);
      }
      ctx.textBaseline = "top";
      ctx.textAlign = "center";
      for (const t of ticks(x0, x1, xStep)) ctx.fillText(xLabel(t), Math.min(Math.max(px(t), left + 10), W - right - 10), top + ph + 6);

      ctx.save();
      ctx.beginPath(); ctx.rect(left, top - 2, pw, ph + 4); ctx.clip();
      for (const { s, pts } of data) {
        const stride = Math.max(1, Math.floor(pts.length / (pw * 2)));
        const path = (key) => {
          ctx.beginPath();
          pts.forEach((p, i) => { if (i % stride && i !== pts.length - 1) return; const x = px(p.x), y = py(p[key]); i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); });
          ctx.stroke();
        };
        ctx.strokeStyle = s.color;
        ctx.lineJoin = "round";
        if (smoothing) { ctx.globalAlpha = 0.22; ctx.lineWidth = 1; path("raw"); }
        ctx.globalAlpha = 1; ctx.lineWidth = 1.6; path("y");
        if (pts.length === 1) {
          ctx.fillStyle = s.color;
          for (const p of pts) { ctx.beginPath(); ctx.arc(px(p.x), py(p.y), 2.6, 0, 2 * Math.PI); ctx.fill(); }
        }
      }
      ctx.restore();

      if (this.hoverPx == null || this.hoverPx < left || this.hoverPx > W - right) return;
      const xv = x0 + ((this.hoverPx - left) / pw) * (x1 - x0);
      const near = data.map(({ s, pts }) => {
        let best = null;
        for (const p of pts) if (!best || Math.abs(p.x - xv) < Math.abs(best.x - xv)) best = p;
        return best && { s, p: best };
      }).filter(Boolean);
      if (!near.length) return;
      const anchor = near.reduce((a, b) => Math.abs(b.p.x - xv) < Math.abs(a.p.x - xv) ? b : a);
      ctx.strokeStyle = cssVar("--ink-3");
      ctx.beginPath(); ctx.moveTo(Math.round(px(anchor.p.x)) + 0.5, top); ctx.lineTo(Math.round(px(anchor.p.x)) + 0.5, top + ph); ctx.stroke();
      for (const { s, p } of near) {
        ctx.fillStyle = s.color;
        ctx.beginPath(); ctx.arc(px(p.x), py(p.y), 3.2, 0, 2 * Math.PI); ctx.fill();
      }
      this.tip.innerHTML = `<div class="tip-head">${xMode === "time" ? duration(anchor.p.x) : `step ${anchor.p.x}`}</div>` +
        near.map(({ s, p }) => `<div class="tip-row"><i class="swatch" style="background:${s.color}"></i><span class="tip-label">${esc(s.label)}</span><span>${format(p.y)}</span>${smoothing ? `<span class="tip-raw">${format(p.raw)}</span>` : ""}</div>`).join("");
      this.tip.style.display = "block";
      const tx = px(anchor.p.x) + 12;
      this.tip.style.left = `${tx + this.tip.offsetWidth > W ? px(anchor.p.x) - 12 - this.tip.offsetWidth : tx}px`;
      this.tip.style.top = `${top}px`;
    }
  }

  window.Charts = { Line, cssVar, esc, num, duration, shortDuration, tickLabel };
})();
