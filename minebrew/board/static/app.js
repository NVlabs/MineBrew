/* SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
 * SPDX-License-Identifier: Apache-2.0
 */
/* board: a sidebar of every served run, then overview (status · training metrics · samples · hardware) ·
   metrics (every tag) · config, for the shown runs: the focused one plus the compare set.
   Polls api/runs and refetches only the parts of a shown run whose files moved since the last poll. */
(function () {
  "use strict";

  const POLL_MS = 10000;
  const LIVE_S = 180;  // a run is live while one of its files changed this recently
  /* The overview's six slots: what every RL run needs at a glance. Each slot lists alternatives and a run
     shows the first it logged: the raw (pre-filter) reward when dynamic filtering is on. */
  const PINS = [
    ["rollout/raw_reward", "rollout/reward_mean"],
    ["rollout_entropy"],
    ["context_length"],
    ["avg_turns"],
    ["actor_grad_norm"],
    ["rollout_abs_logratio"],
  ];
  const DESC = {
    "rollout/raw_reward": "Reward before dynamic filtering.",
    "rollout/reward_mean": "Mean reward per rollout.",
    "rollout_entropy": "Estimated from sampled-token log-probs.",
    "context_length": "Prompt + all turns, untruncated.",
    "actor_grad_norm": "Before clipping.",
    "avg_turns": "Mean assistant runs per rollout.",
    "rollout_abs_logratio": "Train vs rollout log-prob gap.",
    "rollout/calls_dropped_rate": "Model calls in no training trace.",
    "rollout/calls_drifted_rate": "Model calls answered over other tokens than trained on.",
    "policy_clip_ratio": "Tokens clipped, masked or rejected.",
  };
  const SLOTS = [2, 3, 4, 5, 6, 7, 8];  // color slots of compared runs; the focused run is always --c1
  const EMPTY = "no runs under the served folders yet";

  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
  const esc = Charts.esc;
  const q = (params) => new URLSearchParams(params).toString();
  const last = (arr) => arr && arr.length ? arr[arr.length - 1] : null;
  const median = (xs) => { if (!xs.length) return null; const s = xs.slice().sort((a, b) => a - b); return s[Math.floor(s.length / 2)]; };
  const utc = (t) => new Date(t * 1000).toISOString().replace("T", " ").slice(0, 16) + " UTC";
  const clock = (s) => { s = Math.max(0, Math.floor(s)); const d = Math.floor(s / 86400), hms = [Math.floor((s % 86400) / 3600), Math.floor((s % 3600) / 60), s % 60].map((x) => String(x).padStart(2, "0")).join(":"); return d ? `${d}d ${hms}` : hms; };

  /* Value format and axis-label format of a tag. */
  function fmtOf(tag) {
    if (/^timing\//.test(tag)) return Charts.duration;
    if (/_ms$/.test(tag)) return (v) => Charts.duration(v / 1000);
    if (/_gb$/.test(tag)) return (v) => `${Charts.num(v)} GB`;
    return Charts.num;
  }
  function tickOf(tag) {
    if (/^timing\//.test(tag)) return Charts.shortDuration;
    if (/_ms$/.test(tag)) return (v, step) => Charts.shortDuration(v / 1000, step / 1000);
    return Charts.tickLabel;
  }
  function deltaHTML(cur, prev, format, suffix) {
    if (cur == null || prev == null) return "";
    const d = cur - prev;
    if (Math.abs(d) < 1e-12) return `<span class="delta flat">no change</span>`;
    return `<span class="delta">${d > 0 ? "▲" : "▼"}${format(Math.abs(d))}${suffix ? ` ${suffix}` : ""}</span>`;
  }

  // ------------------------------------------------------------------ state
  const saved = JSON.parse(localStorage.getItem("board.view") || "{}");
  const narrow = matchMedia("(max-width: 720px)");
  const S = {
    runs: [],          // every scanned run: the starred ones first, then the newest update first
    stars: new Set(JSON.parse(localStorage.getItem("board.stars") || "[]")),  // run keys kept at the top
    focus: saved.focus || null,
    compare: saved.compare || {},  // run key -> color slot, in tick order
    sidebar: !narrow.matches && localStorage.getItem("board.sidebar") !== "closed",
    now: 0, nowAt: 0,  // server clock at the last poll, advanced locally
    view: "overview",
    prefs: Object.assign({ xMode: "step", smoothing: 0, log: false }, JSON.parse(localStorage.getItem("board.prefs") || "{}")),
    data: {},          // run key -> cached promises, dropped when the backing file moves
    widgets: [],       // mounted parts of the current view, each with update()
    unionKey: null,
    pick: {},          // section -> run key shown when several runs could be
    sampleStep: {},    // run key -> pinned sample step (absent = follow the latest)
    observer: null,
    renderToken: 0,
    routed: false,
    query: "",
    modalChart: null,
    failures: 0,
    polledAt: null,
  };
  const savePrefs = () => localStorage.setItem("board.prefs", JSON.stringify(S.prefs));
  const saveStars = () => localStorage.setItem("board.stars", JSON.stringify([...S.stars]));
  const sortRuns = () => S.runs.sort((a, b) => S.stars.has(b.key) - S.stars.has(a.key) || b.updated - a.updated);
  const saveView = () => localStorage.setItem("board.view", JSON.stringify({ focus: S.focus, compare: S.compare }));
  const now = () => S.now + (performance.now() - S.nowAt) / 1000;
  const runOf = (key) => S.runs.find((r) => r.key === key);
  const shownKeys = () => S.focus ? [S.focus, ...Object.keys(S.compare)] : [];
  const shown = () => shownKeys().map(runOf);
  const runColor = (key) => Charts.cssVar(`--c${key === S.focus ? 1 : S.compare[key]}`);
  const isLive = (run) => now() - run.updated < LIVE_S;

  async function get(path) {
    const r = await fetch(path, { cache: "no-store" });
    if (!r.ok) throw new Error(`${r.status} ${(await r.text()).match(/<p>Error code explanation: \d+ - (.*?)\.?<\/p>/)?.[1] || path}`);
    return r.json();
  }
  const store = (key) => S.data[key] || (S.data[key] = { versions: {}, series: {} });
  function cached(key, name, path) {
    const d = store(key);
    if (!d[name]) d[name] = get(path).catch((e) => { delete d[name]; throw e; });
    return d[name];
  }
  const tags = (key) => cached(key, "tags", `api/tags?${q({ run: key })}`).then((list) => new Set(list));
  const hardware = (key) => cached(key, "hardware", `api/hardware?${q({ run: key })}`);
  const sampleSteps = (key) => cached(key, "steps", `api/samples?${q({ run: key })}`);
  /* Series of a run's tags in one request, cached per tag until the metrics file moves. */
  function series(key, list) {
    const d = store(key);
    const missing = list.filter((t) => !(t in d.series));
    if (missing.length) {
      const p = get(`api/metrics?${q({ run: key, tags: missing.join(",") })}`);
      for (const t of missing) d.series[t] = p.then((r) => r[t]).catch((e) => { delete d.series[t]; throw e; });
    }
    return Promise.all(list.map((t) => d.series[t]));
  }
  /* Drop what moved since the last poll. */
  function invalidate(run) {
    const d = store(run.key), v = run.versions;
    if (d.versions.metrics !== v.metrics) { delete d.tags; d.series = {}; }
    if (d.versions.hardware !== v.hardware) delete d.hardware;
    if (d.versions.samples !== v.samples) delete d.steps;
    const changed = JSON.stringify(d.versions) !== JSON.stringify(v);
    d.versions = v;
    return changed;
  }
  /* One metric from every shown run as chart series; each run contributes the first of `names` it logged. */
  async function runSeries(names) {
    const out = [];
    for (const run of shown()) {
      const have = await tags(run.key), tag = names.find((t) => have.has(t));
      if (!tag) continue;
      const [s] = await series(run.key, [tag]);
      out.push({ tag, label: run.label, color: runColor(run.key), steps: s.steps, times: s.times.map((t) => t - run.start), values: s.values });
    }
    return out;
  }
  async function unionTags() {
    const sets = await Promise.all(shown().map((r) => tags(r.key)));
    return Array.from(new Set(sets.flatMap((s) => Array.from(s)))).sort();
  }

  // -------------------------------------------------------------- controls
  function seg(options, current, onPick) {
    const wrap = el("div", "seg");
    for (const [value, label] of options) {
      const b = el("button", null, esc(label));
      b.classList.toggle("active", String(value) === String(current));
      b.addEventListener("click", () => { wrap.querySelectorAll("button").forEach((x) => x.classList.toggle("active", x === b)); onPick(value); });
      wrap.appendChild(b);
    }
    return wrap;
  }
  function controlsRow(extra) {
    const row = el("div", "controls");
    if (extra) row.append(...extra);
    const set = (pref) => (value) => { S.prefs[pref] = value; savePrefs(); applyPrefs(); };
    row.append(el("span", "ctl-label", "x"), seg([["step", "step"], ["time", "time"]], S.prefs.xMode, set("xMode")));
    row.append(el("span", "ctl-label", "y"), seg([[false, "linear"], [true, "log"]], S.prefs.log, set("log")));
    const slider = el("label", "slider", `<span class="ctl-label">smoothing</span><input type="range" min="0" max="0.95" step="0.05"><output></output>`);
    const input = slider.querySelector("input"), out = slider.querySelector("output");
    const sync = () => { input.value = S.prefs.smoothing; out.textContent = S.prefs.smoothing ? S.prefs.smoothing.toFixed(2) : "off"; };
    input.addEventListener("input", () => { S.prefs.smoothing = parseFloat(input.value); sync(); savePrefs(); applyPrefs(); });
    sync();
    row.appendChild(slider);
    const runs = shown();
    if (runs.length > 1) row.appendChild(el("span", "legend-inline", runs.map((r) => `<i class="swatch" style="background:${runColor(r.key)}"></i>${esc(r.label)}`).join("")));
    return row;
  }
  const chartPrefs = () => ({ xMode: S.prefs.xMode, smoothing: S.prefs.smoothing, log: S.prefs.log });
  function applyPrefs() {
    for (const w of S.widgets) if (w.chart) w.chart.setOptions(chartPrefs());
  }
  /* A picker among the shown runs for sections that show one run at a time; absent with a single candidate. */
  function runPicker(section, candidates, onPick) {
    if (!candidates.some((r) => r.key === S.pick[section])) S.pick[section] = candidates[0].key;
    if (candidates.length < 2) return null;
    return seg(candidates.map((r) => [r.key, r.label]), S.pick[section], (key) => { S.pick[section] = key; onPick(); });
  }

  // ------------------------------------------------------------ chart card
  function tagHTML(tag) {
    const i = tag.lastIndexOf("/");
    return i < 0 ? esc(tag) : `<span class="dim">${esc(tag.slice(0, i + 1))}</span>${esc(tag.slice(i + 1))}`;
  }
  /* One metric, every shown run overlaid; `names` are alternative tags sharing a unit (see runSeries).
     The value column shows each run's latest value and its last change. */
  function chartCard(names, opts) {
    names = [].concat(names);
    opts = opts || {};
    const format = fmtOf(names[0]), desc = DESC[names[0]];
    const card = el("article", "card chart-card");
    card.innerHTML = `<div class="card-head"><div class="tag">${tagHTML(names[0])}</div><div class="val"></div></div>` +
      `${desc ? `<div class="desc" title="${esc(desc)}">${esc(desc)}</div>` : ""}<div class="chart-body"></div>`;
    card.querySelector(".tag").addEventListener("click", () => openChart(names));
    const chart = new Charts.Line(card.querySelector(".chart-body"), Object.assign({ format, tick: tickOf(names[0]) }, chartPrefs()));
    const w = {
      chart, loaded: !opts.lazy,
      async update() {
        if (!w.loaded) return;
        const ss = await runSeries(names);
        chart.setData(ss);
        if (ss.length) card.querySelector(".tag").innerHTML = [...new Set(ss.map((s) => s.tag))].map(tagHTML).join(" · ");
        card.querySelector(".val").innerHTML = ss.map((s) => {
          const vs = s.values.filter((v) => v != null);
          return `<div><i class="swatch" style="background:${s.color}"></i>${format(last(vs))}${deltaHTML(last(vs), vs[vs.length - 2], format)}</div>`;
        }).join("") || `<span class="muted">—</span>`;
      },
    };
    if (opts.lazy) { card.__widget = w; S.observer.observe(card); }
    S.widgets.push(w);
    return card;
  }

  // --------------------------------------------------------------- overview
  function renderOverview(root, union) {
    root.innerHTML = "";
    if (!S.runs.length) { root.appendChild(el("div", "empty", EMPTY)); return; }
    for (const run of shown()) root.appendChild(statusBlock(run));

    const pins = PINS.map((slot) => slot.filter((t) => union.includes(t))).filter((slot) => slot.length);
    const sec = el("div", "section", `<div class="section-head"><div class="section-title">training<span class="muted">key metrics</span></div></div>`);
    sec.appendChild(controlsRow());
    const grid = el("div", "chart-grid");
    for (const slot of pins) grid.appendChild(chartCard(slot));
    if (!pins.length) grid.appendChild(el("div", "muted", "no training metrics yet"));
    sec.appendChild(grid);
    root.appendChild(sec);

    root.appendChild(samplesSection());
    root.appendChild(hardwareSection());
  }

  function statusBlock(run) {
    const block = el("div", "status");
    block.innerHTML = `
      <div class="status-line">
        <span class="status-name"><i class="swatch" style="background:${runColor(run.key)}"></i><b class="mono" title="${esc(run.key)}">${esc(run.label)}</b><span class="state" data-f="state"></span></span>
        <span class="big" data-f="step"></span>
        <span class="clock-col"><span class="mono" data-f="clock"></span><span class="started">started ${utc(run.start)}</span></span>
        <span class="phase"><span class="phase-track"><span class="phase-fill" data-f="fill"></span></span><span class="phase-text" data-f="phase"></span></span>
      </div>
      <div class="kv" data-f="kv"></div>`;
    const w = {
      run: run.key, anchor: null,
      async update() {
        const run = runOf(w.run), have = await tags(run.key);
        const headline = PINS[0].find((t) => have.has(t));
        const want = [headline, "timing/step_total", "rollout/num_rollouts", "perf/train_tokens_per_sec"].filter((t) => t && have.has(t));
        const got = Object.fromEntries((await series(run.key, want)).map((s, i) => [want[i], s]));
        const head = got[headline];
        if (head) {
          const recent = head.times.slice(-11), gaps = recent.slice(1).map((t, i) => t - recent[i]);
          w.anchor = { times: head.times, stepTime: got["timing/step_total"] ? last(got["timing/step_total"].values) : median(gaps) };
        }
        const cells = [];
        if (head) {
          const vs = head.values.filter((v) => v != null), f = fmtOf(headline);
          cells.push([headline, `${f(last(vs))}${deltaHTML(last(vs), vs[0], f, `since step ${head.steps[0]}`)}`]);
        }
        if (w.anchor && w.anchor.stepTime != null) cells.push(["step time", Charts.duration(w.anchor.stepTime)]);
        if (got["rollout/num_rollouts"]) cells.push(["rollouts trained", Charts.num(got["rollout/num_rollouts"].values.reduce((a, b) => a + (b || 0), 0))]);
        if (got["perf/train_tokens_per_sec"]) cells.push(["train throughput", `${Charts.num(last(got["perf/train_tokens_per_sec"].values))}<span class="u">tok/s</span>`]);
        if (run.versions.hardware) {
          const counts = {};
          for (const g of (await hardware(run.key)).gpus) counts[g.role] = (counts[g.role] || 0) + 1;
          cells.push(["GPUs", `${Object.values(counts).reduce((a, b) => a + b, 0)}<span class="u">${Object.entries(counts).map(([r, n]) => `${n} ${esc(r)}`).join(" · ")}</span>`]);
        }
        block.querySelector('[data-f="kv"]').innerHTML = cells.map(([k, v]) => `<div><div class="k" title="${esc(k)}">${esc(k)}</div><div class="v">${v}</div></div>`).join("");
        block.querySelector('[data-f="kv"]').classList.toggle("hidden", !cells.length);
        w.tick();
      },
      tick() {
        const run = runOf(w.run), live = isLive(run), t = now();
        const state = block.querySelector('[data-f="state"]');
        state.textContent = live ? "● live" : `idle ${Charts.duration(t - run.updated)}`;
        state.classList.toggle("live", live);
        block.querySelector('[data-f="step"]').textContent = `step ${run.step ?? "—"}`;
        block.querySelector('[data-f="clock"]').textContent = clock((live ? t : run.updated) - run.start);
        const fill = block.querySelector('[data-f="fill"]'), text = block.querySelector('[data-f="phase"]');
        const lastAt = w.anchor ? last(w.anchor.times) : run.start;
        const since = t - lastAt, next = run.step == null ? "first step" : `step ${run.step + 1}`;
        if (!live) {
          fill.classList.remove("indeterminate");
          fill.style.width = "0";
          text.textContent = `stopped · last update ${utc(run.updated)}`;
        } else if (w.anchor && w.anchor.stepTime) {
          fill.classList.remove("indeterminate");
          fill.style.width = `${Math.min(1, since / w.anchor.stepTime) * 100}%`;
          text.innerHTML = `<b>${next}</b> · ${Charts.duration(since)} in · ~${Charts.duration(w.anchor.stepTime)} per step`;
        } else {
          fill.classList.add("indeterminate");
          text.innerHTML = `<b>${next}</b> · ${Charts.duration(since)} in`;
        }
      },
    };
    S.widgets.push(w);
    return block;
  }

  // ---------------------------------------------------------------- samples
  function samplesSection() {
    const sec = el("div", "section");
    const candidates = shown().filter((r) => r.versions.samples != null);
    if (!candidates.length) return sec;
    const head = el("div", "section-head", `<div class="section-title">samples<span class="muted">click a rollout to open it</span></div>`);
    const picker = runPicker("samples", candidates, () => w.update());
    if (picker) head.appendChild(picker);
    const nav = el("div", "seg");
    nav.innerHTML = `<button data-d="-1" title="previous step">‹</button><button data-d="0" class="mono"></button><button data-d="1" title="next step">›</button><button data-d="latest">latest</button>`;
    head.appendChild(nav);
    const card = el("article", "card samples", `<div class="card-head"><div class="card-title" data-f="title"></div><div class="card-note" data-f="note"></div></div><div class="table-wrap" data-f="table"></div>`);
    sec.append(head, card);
    const w = {
      async update() {
        const key = S.pick.samples, steps = await sampleSteps(key);
        let step = S.sampleStep[key];
        if (!steps.includes(step)) { delete S.sampleStep[key]; step = last(steps); }
        const i = steps.indexOf(step);
        nav.querySelector('[data-d="-1"]').disabled = i <= 0;
        nav.querySelector('[data-d="1"]').disabled = i >= steps.length - 1;
        nav.querySelector('[data-d="0"]').textContent = `step ${step}`;
        nav.querySelector('[data-d="latest"]').classList.toggle("active", !(key in S.sampleStep));
        nav.onclick = (e) => {
          const d = e.target.closest("button")?.dataset.d;
          if (d === "latest") delete S.sampleStep[key];
          else if (d === "-1" || d === "1") S.sampleStep[key] = steps[Math.min(steps.length - 1, Math.max(0, i + Number(d)))];
          else return;
          w.update();
        };
        renderGroups(card, key, step, await get(`api/samples?${q({ run: key, step })}`));
      },
    };
    S.widgets.push(w);
    return sec;
  }

  function renderGroups(card, key, step, groups) {
    const rewards = groups.flatMap((g) => g.rollouts.map((r) => r.reward));
    const lo = Math.min(...rewards), hi = Math.max(...rewards);
    const shade = (r) => `color-mix(in srgb, var(--accent) ${hi > lo ? 8 + 92 * (r - lo) / (hi - lo) : r > 0 ? 100 : 8}%, var(--surface-3))`;
    const mean = (xs) => xs.reduce((a, b) => a + b, 0) / Math.max(1, xs.length);
    const rows = groups.map((g) => ({ g, mean: mean(g.rollouts.map((r) => r.reward)), tokens: mean(g.rollouts.map((r) => r.tokens)) })).sort((a, b) => b.mean - a.mean);
    const uniform = rows.filter(({ g }) => g.rollouts.every((r) => r.reward === g.rollouts[0].reward)).length;
    card.querySelector('[data-f="title"]').textContent = `${runOf(key).label} · step ${step}`;
    card.querySelector('[data-f="note"]').textContent = `${groups.length} groups · ${rewards.length} rollouts · mean reward ${Charts.num(mean(rewards))} · ${uniform} uniform`;
    card.querySelector('[data-f="table"]').innerHTML = `<table class="tbl"><thead><tr><th>prompt</th><th>rollouts</th><th>mean reward</th><th>tokens</th></tr></thead><tbody>` +
      rows.map(({ g, mean, tokens }, gi) => `<tr><td class="prompt" title="${esc(g.prompt)}">${esc(g.prompt.split("\n").find((l) => l.trim()) || g.task)}</td>` +
        `<td class="cells">${g.rollouts.map((r, ri) => `<i class="reward" data-g="${gi}" data-r="${ri}" style="background:${shade(r.reward)}" title="reward ${Charts.num(r.reward)} · ${Charts.num(r.tokens)} tokens"></i>`).join("")}</td>` +
        `<td>${Charts.num(mean)}</td><td>${Charts.num(tokens)}</td></tr>`).join("") + `</tbody></table>`;
    card.querySelector('[data-f="table"]').onclick = (e) => {
      const cell = e.target.closest(".reward");
      if (!cell) return;
      const { g } = rows[+cell.dataset.g];
      openTrajectory(key, g, g.rollouts[+cell.dataset.r]);
    };
  }

  // --------------------------------------------------------------- hardware
  const roleColor = (role) => Charts.cssVar(role === "train" ? "--train" : role === "rollout" ? "--rollout" : "--ink-3");
  function hardwareSection() {
    const sec = el("div", "section");
    const candidates = shown().filter((r) => r.versions.hardware);
    if (!candidates.length) return sec;
    const head = el("div", "section-head", `<div class="section-title">hardware<span class="muted">mean per role</span></div>`);
    const picker = runPicker("hardware", candidates, () => w.update());
    if (picker) head.appendChild(picker);
    const grid = el("div", "chart-grid");
    const util = el("article", "card chart-card", `<div class="card-head"><div class="card-title">GPU utilization</div><div class="val"></div></div><div class="chart-body"></div>`);
    const mem = el("article", "card chart-card", `<div class="card-head"><div class="card-title">GPU memory</div><div class="val"></div></div><div class="chart-body"></div>`);
    const topo = el("article", "card", `<div class="card-head"><div class="card-title">topology</div><div class="card-note" data-f="note"></div></div><div class="topology"></div><div class="roles"></div>`);
    grid.append(util, mem, topo);
    sec.append(head, grid);
    const pct = (v) => `${Charts.num(v)}%`, gb = (v) => `${Charts.num(v)} GB`;
    const charts = [[util, "util", pct, (v) => `${v}%`], [mem, "mem", gb, (v) => `${v} GB`]].map(([card, field, format, tick]) =>
      ({ card, field, format, chart: new Charts.Line(card.querySelector(".chart-body"), { format, tick, xMode: "time" }) }));
    const w = {
      charts,
      async update() {
        const run = runOf(S.pick.hardware), h = await hardware(run.key);
        for (const { card, field, format, chart } of charts) {
          const ss = Object.entries(h.roles).map(([role, v]) => ({ label: role, color: roleColor(role), steps: null, times: h.times.map((t) => t - run.start), values: v[field] }));
          chart.setData(ss);
          card.querySelector(".val").innerHTML = ss.map((s) => `<div><i class="swatch" style="background:${s.color}"></i>${esc(s.label)} ${format(last(s.values))}</div>`).join("");
        }
        const nodes = new Map();
        for (const g of h.gpus) (nodes.get(g.node) || nodes.set(g.node, []).get(g.node)).push(g);
        topo.querySelector(".topology").innerHTML = Array.from(nodes, ([node, gpus]) => `<div class="node-row"><div class="node-name" title="${esc(node)}">${esc(node)}</div><div class="gpu-cells">` +
          gpus.sort((a, b) => a.index - b.index).map((g) => `<div class="gpu" title="${esc(node)} · GPU ${g.index} · ${esc(g.role)}\nutil ${Math.round(g.util)}% · ${Charts.num(g.mem)} / ${Charts.num(g.total)} GB">` +
            `<div class="gpu-fill" style="height:${g.util}%;background:${roleColor(g.role)}"></div><div class="gpu-bar" style="background:${roleColor(g.role)}"></div>` +
            `<div class="gpu-text"><span class="u">${Math.round(g.util)}%</span><span class="m">${Math.round(g.mem)}G</span></div></div>`).join("") + `</div></div>`).join("");
        const counts = {};
        for (const g of h.gpus) counts[g.role] = (counts[g.role] || 0) + 1;
        topo.querySelector(".roles").innerHTML = Object.entries(counts).map(([role, n]) => `<span><i class="swatch" style="background:${roleColor(role)}"></i>${esc(role)} ${n}</span>`).join("");
        topo.querySelector('[data-f="note"]').textContent = h.times.length ? `polled ${Charts.duration(now() - last(h.times))} ago` : "";
      },
    };
    S.widgets.push(w);
    return sec;
  }

  // ---------------------------------------------------------------- metrics
  function renderMetrics(root, union) {
    root.innerHTML = "";
    const search = el("input", "search");
    search.type = "search";
    search.placeholder = "filter tags (substring or /regex/)";
    search.value = S.query || "";
    let timer;
    search.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => { S.query = search.value.trim(); renderView(); }, 200); });
    root.appendChild(controlsRow([search]));
    let match = (t) => t.toLowerCase().includes((S.query || "").toLowerCase());
    const re = (S.query || "").match(/^\/(.+)\/([a-z]*)$/);
    if (re) { try { const r = new RegExp(re[1], re[2]); match = (t) => r.test(t); } catch (e) { /* keep substring */ } }
    const folders = new Map();
    for (const tag of union.filter(match)) {
      const folder = tag.includes("/") ? tag.slice(0, tag.lastIndexOf("/")) : "train";
      (folders.get(folder) || folders.set(folder, []).get(folder)).push(tag);
    }
    if (!folders.size) root.appendChild(el("div", "empty", "no tags match"));
    for (const [folder, list] of Array.from(folders).sort(([a], [b]) => a === "train" ? -1 : b === "train" ? 1 : a.localeCompare(b))) {
      root.appendChild(el("div", "folder-title", `${esc(folder)}/ <span class="muted">${list.length}</span>`));
      const grid = el("div", "chart-grid");
      for (const tag of list) grid.appendChild(chartCard(tag, { lazy: true }));
      root.appendChild(grid);
    }
    search.focus();
    search.setSelectionRange(search.value.length, search.value.length);
  }

  // ----------------------------------------------------------------- config
  function cfgTree(obj) {
    return Object.entries(obj).map(([k, v]) => v && typeof v === "object" && !Array.isArray(v)
      ? `<details><summary>${esc(k)} <span class="muted">${Object.keys(v).length}</span></summary><div class="kids">${cfgTree(v)}</div></details>`
      : `<div class="leaf"><span class="key">${esc(k)}</span><span class="val">${esc(JSON.stringify(v))}</span></div>`).join("");
  }
  function renderConfig(root, union, infos) {
    root.innerHTML = "";
    for (const { run, info } of infos) {
      const card = el("article", "card", `<div class="card-head"><div class="card-title"><i class="swatch" style="background:${runColor(run.key)}"></i> ${esc(run.label)}</div><div class="card-note">${esc(info.kind)} · started ${utc(info.start)}</div></div>` +
        `<div class="cfg">${cfgTree({ rollouts: info.rollouts })}${typeof info.config === "object" && info.config ? cfgTree(info.config) : ""}</div>`);
      card.style.marginBottom = "12px";
      root.appendChild(card);
    }
    if (!infos.length) root.appendChild(el("div", "empty", EMPTY));
  }

  // ------------------------------------------------------------------ modal
  function openModal(title, desc, small) {
    $("modal").classList.toggle("small", !!small);
    $("modal-title").textContent = title;
    $("modal-desc").textContent = desc || "";
    $("modal-stats").innerHTML = "";
    $("modal-body").innerHTML = "";
    $("modal").classList.remove("hidden");
    document.body.style.overflow = "hidden";
    return $("modal-body");
  }
  function closeModal() {
    if (S.modalChart) { S.modalChart.destroy(); S.modalChart = null; }
    $("modal").classList.add("hidden");
    document.body.style.overflow = "";
  }
  $("modal").addEventListener("click", (e) => { if (e.target.closest("[data-close]")) closeModal(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });

  const stat = (k, v) => v == null || v === "" ? "" : `<span class="stat"><span class="stat-label">${k}</span><span>${esc(v)}</span></span>`;
  async function openChart(names) {
    const format = fmtOf(names[0]), body = openModal(names[0], DESC[names[0]]);
    body.appendChild(el("div", "modal-chart"));
    if (S.modalChart) S.modalChart.destroy();
    S.modalChart = new Charts.Line(body.firstChild, Object.assign({ format, tick: tickOf(names[0]) }, chartPrefs()));
    const ss = await runSeries(names);
    if (ss.length) $("modal-title").textContent = [...new Set(ss.map((s) => s.tag))].join(" · ");
    S.modalChart.setData(ss);
    $("modal-stats").innerHTML = ss.map((s) => {
      const vs = s.values.filter((v) => v != null);
      return `<div class="stat-row"><i class="swatch" style="background:${s.color}"></i><span>${esc(s.label)}</span>${stat("last", format(last(vs)))}` +
        (vs.length ? stat("min", format(Math.min(...vs))) + stat("max", format(Math.max(...vs))) + stat("mean", format(vs.reduce((a, b) => a + b, 0) / vs.length)) : "") + stat("points", vs.length) + `</div>`;
    }).join("");
  }

  /* Text of an OpenAI-style message content: a string or a list of typed parts. */
  const contentText = (c) => c == null ? "" : typeof c === "string" ? c : Array.isArray(c) ? c.map((p) => p.type === "text" ? p.text : `[${p.type}]`).join("\n") : JSON.stringify(c, null, 2);
  function fold(summary, text) {
    return `<details><summary>${esc(summary)}</summary><pre>${esc(text)}</pre></details>`;
  }
  function messageHTML(m) {
    const role = m.role || "?", text = contentText(m.content), parts = [];
    if (role === "system") parts.push(fold(`system prompt · ${Charts.num(text.length)} chars`, text));
    else if (role === "tool") {
      const lines = text.split("\n");
      parts.push(lines.length > 14 || text.length > 2000 ? fold(`${lines[0].slice(0, 120)} … ${lines.length} lines`, text) : `<pre>${esc(text)}</pre>`);
    } else {
      if (m.reasoning_content) parts.push(`<div class="reasoning">${fold(`reasoning · ${Charts.num(m.reasoning_content.length)} chars`, m.reasoning_content)}</div>`);
      if (text) parts.push(`<div class="text">${esc(text)}</div>`);
      for (const call of m.tool_calls || []) {
        const fn = call.function || {};
        let args = fn.arguments;
        try { args = JSON.stringify(JSON.parse(args), null, 2); } catch (e) { /* show as sent */ }
        parts.push(`<div class="call"><b>${esc(fn.name || "?")}</b> ${esc(args || "")}</div>`);
      }
    }
    return `<div class="msg"><div class="msg-role ${esc(role)}">${esc(role)}</div><div class="msg-body">${parts.join("") || `<span class="muted">empty</span>`}</div></div>`;
  }
  async function openTrajectory(key, group, rollout) {
    const body = openModal(`session ${rollout.session}`, (group.prompt.split("\n").find((l) => l.trim()) || group.task).slice(0, 240));
    body.innerHTML = `<div class="muted">loading trajectory…</div>`;
    let t;
    try { t = await get(`api/trajectory?${q({ run: key, task: group.task, session: rollout.session })}`); } catch (e) { body.innerHTML = `<div class="muted">trajectory unavailable: ${esc(e.message)}</div>`; return; }
    const ev = (t.metadata && t.metadata.evaluation) || {}, timing = t.timing || {};
    const turns = t.traces.reduce((a, tr) => a + (tr.response_messages || []).filter((m) => m.role === "assistant").length, 0);
    $("modal-stats").innerHTML = `<div class="stat-row">${stat("status", t.status)}${stat("reward", Charts.num(rollout.reward))}${stat("eval", ev.reward != null ? Charts.num(ev.reward) : null)}${stat("resolved", ev.resolved)}` +
      `${stat("turns", turns)}${stat("tokens", Charts.num(rollout.tokens))}${stat("finish", t.traces.map((tr) => tr.finish_reason).join(", "))}</div>` +
      `<div class="stat-row">${stat("init", timing.init_ms != null ? Charts.duration(timing.init_ms / 1000) : null)}${stat("run", timing.run_ms != null ? Charts.duration(timing.run_ms / 1000) : null)}` +
      `${stat("postrun", timing.postrun_ms != null ? Charts.duration(timing.postrun_ms / 1000) : null)}${stat("harness", t.harness)}${stat("gateway", t.node_id)}${stat("error", t.error)}</div>`;
    body.innerHTML = t.traces.map((tr, i) => (t.traces.length > 1 ? `<div class="trace-title">trace ${i + 1} of ${t.traces.length} · reward ${Charts.num(tr.reward)}</div>` : "") +
      (tr.tools && tr.tools.length ? `<div class="msg"><div class="msg-role">tools</div><div class="msg-body">${fold(tr.tools.map((x) => (x.function || x).name).join(", "), JSON.stringify(tr.tools, null, 2))}</div></div>` : "") +
      [...(tr.prompt_messages || []), ...(tr.response_messages || [])].map(messageHTML).join("")).join("") || `<div class="muted">no trace was built for this session</div>`;
  }

  // ------------------------------------------------------------------ views
  /* Fetch first, then build the view synchronously; a newer render started meanwhile wins. */
  async function renderView() {
    const token = ++S.renderToken, root = $(`view-${S.view}`);
    document.querySelectorAll("#tabs a").forEach((a) => { a.classList.toggle("active", a.dataset.view === S.view); a.href = `#${a.dataset.view}`; });
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v === root));
    let union, infos;
    try {
      union = await unionTags();
      if (S.view === "config") infos = await Promise.all(shown().map(async (run) => ({ run, info: await get(`api/config?${q({ run: run.key })}`) })));
    } catch (err) {
      if (token === S.renderToken) root.innerHTML = `<div class="empty">failed to load: ${esc(err.message || err)}</div>`;
      return;
    }
    if (token !== S.renderToken) return;
    for (const w of S.widgets) (w.charts || (w.chart ? [w] : [])).forEach((c) => c.chart.destroy());
    S.widgets = [];
    if (S.observer) S.observer.disconnect();
    S.observer = new IntersectionObserver((entries) => {
      for (const e of entries) if (e.isIntersecting && e.target.__widget && !e.target.__widget.loaded) { e.target.__widget.loaded = true; e.target.__widget.update(); }
    }, { rootMargin: "300px 0px" });
    S.unionKey = union.join("|");
    ({ overview: renderOverview, metrics: renderMetrics, config: renderConfig })[S.view](root, union, infos);
    await updateWidgets();
  }
  async function updateWidgets() {
    await Promise.all(S.widgets.map((w) => w.update().catch((e) => console.warn(e))));
  }
  /* New tags (a run's first log of a metric) change the layout; otherwise widgets refresh in place. */
  async function refresh() {
    if ((await unionTags()).join("|") !== S.unionKey && S.view !== "config") await renderView();
    else await updateWidgets();
  }

  // ---------------------------------------------------------------- sidebar
  const setFocus = (key) => { delete S.compare[key]; S.focus = key; };
  /* Keep focus and the compare set on runs that still exist; the newest run takes focus when there is none. */
  function reconcile() {
    const keys = new Set(S.runs.map((r) => r.key));
    for (const key of Object.keys(S.compare)) if (!keys.has(key)) delete S.compare[key];
    if (!keys.has(S.focus)) setFocus(S.runs.length ? S.runs[0].key : null);
    saveView();
  }
  /* Focus a run, or tick it in or out of the compare set; a ticked run keeps its color slot until unticked. */
  function pickRun(key, compare) {
    if (!compare) setFocus(key);
    else if (key in S.compare) delete S.compare[key];
    else S.compare[key] = SLOTS.find((slot) => !Object.values(S.compare).includes(slot));
    saveView();
    renderSidebar();
    renderView();
  }
  function runMeta(run) {
    const live = isLive(run);
    return `<span class="${live ? "live" : ""}">${live ? "● live" : "idle"}</span> · step ${run.step ?? "—"} · ${Charts.duration(now() - run.updated)} ago`;
  }
  function renderSidebar() {
    const full = Object.keys(S.compare).length >= SLOTS.length;
    $("run-count").textContent = S.runs.length || "";
    $("runs").innerHTML = S.runs.map((run) => {
      const focus = run.key === S.focus, on = focus || run.key in S.compare;
      return `<li class="run${focus ? " focus" : ""}" data-key="${esc(run.key)}" title="${esc(run.key)}">` +
        `<input type="checkbox" aria-label="compare"${on ? " checked" : ""}${focus || (full && !on) ? " disabled" : ""}>` +
        `<span class="run-label"><i class="swatch"${on ? ` style="background:${runColor(run.key)}"` : ""}></i>${esc(run.label)}</span>` +
        `<button class="star${S.stars.has(run.key) ? " on" : ""}" aria-label="Keep at the top" title="Keep at the top">${S.stars.has(run.key) ? "★" : "☆"}</button>` +
        `<span class="run-meta">${runMeta(run)}</span></li>`;
    }).join("") || `<li class="empty">${EMPTY}</li>`;
  }
  $("runs").addEventListener("click", (e) => {
    const key = e.target.closest("[data-key]")?.dataset.key;
    if (!key) return;
    if (e.target.type === "checkbox") pickRun(key, true);
    else if (e.target.closest(".star")) {
      if (!S.stars.delete(key)) S.stars.add(key);
      saveStars();
      sortRuns();
      renderSidebar();
    } else if (key !== S.focus) pickRun(key, false);
  });
  /* Ask before the selected runs, the focused one and the ticked ones, are removed from disk. A live run stays. */
  $("delete-runs").addEventListener("click", () => {
    const runs = shown().filter(Boolean), gone = runs.filter((r) => !isLive(r));
    if (!runs.length) return;
    const body = openModal(`Delete ${gone.length} run${gone.length === 1 ? "" : "s"}?`,
      "Each run folder is removed from disk with all it holds: checkpoints, exports, sessions and logs. This cannot be undone.", true);
    body.innerHTML = `<ul class="doomed">${runs.map((r) => {
      const inside = S.runs.filter((o) => o.key.startsWith(r.key + "/")).length;
      const note = isLive(r) ? "still running: it stays" : inside ? `and the ${inside} run${inside === 1 ? "" : "s"} inside it` : "";
      return `<li${isLive(r) ? ` class="kept"` : ""}><span class="mono">${esc(r.key)}</span>${note ? `<span class="muted">${note}</span>` : ""}</li>`;
    }).join("")}</ul><div class="confirm-error"></div>` +
      `<div class="confirm-actions"><button class="btn" data-close>Cancel</button><button class="btn danger"${gone.length ? "" : " disabled"}>Delete</button></div>`;
    const button = body.querySelector(".danger");
    button.addEventListener("click", async () => {
      button.disabled = true;
      button.textContent = "Deleting…";
      let kept;
      try {
        const r = await fetch("api/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ runs: gone.map((run) => run.key) }) });
        if (!r.ok) throw new Error(`the board answered ${r.status}`);
        kept = Object.entries(await r.json()).filter(([, why]) => why);
      } catch (err) {
        kept = [["", err.message]];
      }
      for (const run of gone) if (!kept.some(([key]) => key === run.key)) S.stars.delete(run.key);
      saveStars();
      await poll();
      if (!kept.length) return closeModal();
      body.querySelector(".confirm-error").innerHTML = kept.map(([key, why]) => `<div>${esc(key)} ${esc(why)}</div>`).join("");
      button.textContent = "Delete";
    });
  });
  const applySidebar = () => document.body.classList.toggle("sidebar-open", S.sidebar);
  $("sidebar-toggle").addEventListener("click", () => {
    S.sidebar = !S.sidebar;
    if (!narrow.matches) localStorage.setItem("board.sidebar", S.sidebar ? "open" : "closed");
    applySidebar();
  });
  applySidebar();

  function tick() {
    for (const w of S.widgets) if (w.tick) w.tick();
    for (const row of $("runs").querySelectorAll("[data-key]")) row.querySelector(".run-meta").innerHTML = runMeta(runOf(row.dataset.key));
    const t = new Date();
    $("nav-status").innerHTML = `<div class="nav-cell"><span class="k">updated</span><span class="v">${S.polledAt ? Charts.duration((performance.now() - S.polledAt) / 1000) + " ago" : "—"}</span></div>` +
      `<div class="nav-cell"><span class="k">UTC</span><span class="v">${t.toISOString().slice(11, 19)}</span></div>`;
  }

  async function poll() {
    try {
      const r = await get("api/runs");
      S.now = r.now; S.nowAt = performance.now(); S.polledAt = performance.now();
      S.failures = 0;
      $("status-pill").classList.add("hidden");
      const before = shownKeys().join("\n");
      S.runs = r.runs;
      sortRuns();
      reconcile();
      let moved = false;
      for (const run of S.runs) if (invalidate(run) && shownKeys().includes(run.key)) moved = true;
      renderSidebar();
      if (!S.routed) return;
      if (shownKeys().join("\n") !== before) await renderView();
      else if (moved) await refresh();
      tick();
    } catch (err) {
      if (++S.failures >= 2) $("status-pill").classList.remove("hidden");
    }
  }

  function route() {
    const view = location.hash.replace(/^#/, "") || "overview";
    S.view = ["overview", "metrics", "config"].includes(view) ? view : "overview";
    S.routed = true;
    closeModal();
    renderView();
  }

  $("theme-toggle").addEventListener("click", () => {
    const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = theme;
    localStorage.setItem("board.theme", theme);
    renderSidebar();
    renderView();
  });
  window.addEventListener("hashchange", route);

  (async function boot() {
    await poll();
    route();
    setInterval(poll, POLL_MS);
    setInterval(tick, 1000);
  })();
})();
