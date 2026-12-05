/* ConvergeLab local app. Talks only to the local ConvergeLab server (same origin); no external resources.
   All text from the server is inserted with textContent / text nodes, never as HTML. */
'use strict';
(function () {
  const $ = (sel, root) => (root || document).querySelector(sel);
  const main = $('#main');
  const tip = $('#tip');
  const NS = 'http://www.w3.org/2000/svg';

  const S = {
    folders: { check: { path: '', busy: false, res: null, err: null }, diag: { path: '', busy: false, res: null, err: null } },
    token: null, status: null, statusErr: null, view: 'overview',
    check: { path: '', busy: false, res: null, err: null, step: null, examples: null },
    diag: { runDir: '', deck: '', job: '', busy: false, res: null, err: null, runs: null },
    run: { deck: '', mode: 'run', policy: 'B', baselineRun: '', timeout: 600, confirm: false, busy: false, err: null,
           jobId: null, job: null },
    watch: { dir: '', on: false, res: null, err: null },
    models: { res: null, err: null, busy: false },
    lab: { tools: null, err: null, loading: false, sel: 'benchmark', values: {}, confirm: false, busy: false, startErr: null,
           jobId: null, job: null, pollErr: null, jobs: null, useDir: '', modelsErr: null },
    preview: null,
  };

  const MODEL_INFO = {
    preflight_risk: ['Pre-flight risk', 'Reads the input deck only, before any run. Predicts whether the run as written ends without converging.'],
    early_warning: ['Early warning', 'Reads the .sta and .cvg logs while the solver iterates. Predicts whether the run ends without converging.'],
    action_success: ['Action success', 'For a failed run: predicts whether one numerical-settings change gives a verified result.'],
    recoverability: ['Recoverability', 'For a failed run: predicts whether at least one numerical-settings change gives a verified result.'],
  };
  const BASELINES = {
    preflight_risk: ['baseline_preflight_prevalence', 'baseline_preflight_rule_count', 'baseline_preflight_settings_only'],
    early_warning: ['baseline_watch_prevalence', 'baseline_watch_cutbacks'],
    action_success: ['baseline_action_prior'],
    recoverability: ['baseline_recoverability_prevalence', 'baseline_recoverability_category'],
  };
  const BASELINE_NAMES = {
    baseline_preflight_prevalence: 'constant (training failure rate)',
    baseline_preflight_rule_count: 'number of rules fired',
    baseline_preflight_settings_only: 'numerical settings only',
    baseline_watch_prevalence: 'constant (training failure rate)',
    baseline_watch_cutbacks: 'cut-back count so far',
    baseline_action_prior: 'success rate of each action',
    baseline_recoverability_prevalence: 'constant (training recovery rate)',
    baseline_recoverability_category: 'recovery rate per failure category',
  };
  const POLICY_NAMES = { A: 'Fixed sequence (A)', B: 'Rule-based (B)', D: 'Learned ranking (D)' };
  const POLICY_LONG = { A_fixed_sequence: 'A · fixed sequence', B_rules: 'B · rules', C_history_knn: 'C · nearest past cases',
    D_learned: 'D · learned ranking', oracle_upper_bound: 'oracle (upper bound)' };
  // held-out verdict level -> [tag level, sentence label, short label]
  const EVID = {
    better: ['ok', 'Held-out test: better than every baseline', 'better'],
    not_shown: ['warning', 'Held-out test: not shown better than its baselines', 'not shown better'],
    worse: ['error', 'Held-out test: worse than a baseline', 'worse'],
    pending: ['info', 'Held-out test of this version: pending', 'pending'],
  };

  // ------------------------------------------------------------------ DOM helpers
  function h(tag, attrs) {
    const el = document.createElement(tag);
    if (attrs) {
      for (const k of Object.keys(attrs)) {
        const v = attrs[k];
        if (v == null || v === false) continue;
        if (k === 'class') el.className = v;
        else if (k === 'text') el.textContent = v;
        else if (k.slice(0, 2) === 'on' && typeof v === 'function') el.addEventListener(k.slice(2), v);
        else el.setAttribute(k, v === true ? '' : String(v));
      }
    }
    for (let i = 2; i < arguments.length; i++) add(el, arguments[i]);
    return el;
  }
  function add(el, c) {
    if (c == null || c === false) return;
    if (Array.isArray(c)) { c.forEach(x => add(el, x)); return; }
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  function s(tag, attrs) {
    const el = document.createElementNS(NS, tag);
    if (attrs) for (const k of Object.keys(attrs)) { if (attrs[k] != null) el.setAttribute(k, String(attrs[k])); }
    for (let i = 2; i < arguments.length; i++) {
      const c = arguments[i];
      if (c == null) continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return el;
  }
  const fmt = (x, d) => (x == null || !isFinite(x)) ? '–' : Number(x).toFixed(d == null ? 2 : d);
  const pct = x => (x == null || !isFinite(x)) ? '–' : (Math.round(x * 1000) / 10).toFixed(x >= 0.995 || x < 0.005 ? 1 : 0) + ' %';
  const signed = (x, d) => (x >= 0 ? '+' : '−') + Math.abs(x).toFixed(d == null ? 2 : d);
  function fmtVal(v) {
    if (v == null) return 'missing';
    if (typeof v !== 'number') return String(v);
    if (Number.isInteger(v)) return String(v);
    const a = Math.abs(v);
    return (a !== 0 && (a < 1e-3 || a >= 1e5)) ? v.toExponential(2) : String(Math.round(v * 1000) / 1000);
  }
  const trunc = (t, n) => (t.length > n ? t.slice(0, Math.max(1, n - 1)) + '…' : t);
  const base = p => String(p || '').split(/[\\/]/).filter(Boolean).pop() || String(p || '');
  const spinner = () => h('span', { class: 'spinner', 'aria-hidden': 'true' });

  const LEVEL = {
    ok: ['s-good', '✓', 'OK'], good: ['s-good', '✓', 'OK'], info: ['s-info', 'i', 'Info'],
    warning: ['s-warn', '!', 'Warning'], serious: ['s-serious', '!', 'Serious'], error: ['s-crit', '×', 'Error'],
    crit: ['s-crit', '×', 'Critical'], none: ['s-none', '–', '–'],
  };
  function tag(level, label) {
    const L = LEVEL[level] || LEVEL.info;
    return h('span', { class: 'tag ' + L[0] }, h('span', { class: 'ico', 'aria-hidden': 'true' }, L[1]), label || L[2]);
  }
  function banner(level, title, text, extra) {
    const L = LEVEL[level] || LEVEL.info;
    return h('div', { class: 'banner ' + L[0], role: level === 'error' || level === 'crit' ? 'alert' : 'status' },
      h('span', { class: 'ico', 'aria-hidden': 'true' }, L[1]),
      h('div', null, h('div', { class: 't' }, title), text ? h('div', null, text) : null, extra || null));
  }
  const errBox = msg => h('div', { class: 'errbox' }, banner('error', 'Could not complete the request', msg));
  const header = (title, sub) => h('div', null, h('h1', null, title), sub ? h('p', { class: 'sub' }, sub) : null);
  const empty = text => h('div', { class: 'card empty' }, text);

  function input(id, value, onInput, placeholder, onEnter, cls) {
    return h('input', {
      id, class: 'input mono' + (cls ? ' ' + cls : ''), value: value || '', placeholder: placeholder || '',
      spellcheck: 'false', autocomplete: 'off',
      oninput: e => onInput(e.target.value),
      onkeydown: e => { if (e.key === 'Enter' && onEnter) { e.preventDefault(); onEnter(); } },
    });
  }
  function fileButton(label, accept, multiple, onFiles) {
    const inp = h('input', { type: 'file', accept, multiple: multiple || null,
      onchange: e => { const f = Array.from(e.target.files || []); e.target.value = ''; if (f.length) onFiles(f); } });
    return h('label', { class: 'btn filebtn', tabindex: '0',
      onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); inp.click(); } } }, inp, label);
  }
  async function readFiles(files) {
    const total = files.reduce((a, f) => a + f.size, 0);
    if (total > 60 * 1024 * 1024) throw new Error('files larger than 60 MB in total: give the path instead');
    const dec = new TextDecoder('windows-1252');
    return Promise.all(files.map(async f => ({ name: f.name, text: dec.decode(await f.arrayBuffer()) })));
  }

  // ------------------------------------------------------------------ tooltip
  function tipLines(lines) {
    return lines.map((l, i) => h('div', { class: i === 0 ? '' : 'd' }, i === 0 ? h('b', null, l) : l));
  }
  function showTip(ev, lines) {
    tip.replaceChildren(...tipLines(lines));
    tip.hidden = false;
    const pad = 14, r = tip.getBoundingClientRect();
    let x = ev.clientX + pad, y = ev.clientY + pad;
    if (x + r.width > window.innerWidth - 8) x = ev.clientX - r.width - pad;
    if (y + r.height > window.innerHeight - 8) y = ev.clientY - r.height - pad;
    tip.style.left = Math.max(4, x) + 'px';
    tip.style.top = Math.max(4, y) + 'px';
  }
  function hideTip() { tip.hidden = true; }
  function bindTip(el, fn) {
    el.setAttribute('tabindex', '0');
    el.addEventListener('mousemove', e => showTip(e, fn()));
    el.addEventListener('mouseleave', hideTip);
    el.addEventListener('focus', () => { const r = el.getBoundingClientRect(); showTip({ clientX: r.left + r.width / 2, clientY: r.top }, fn()); });
    el.addEventListener('blur', hideTip);
  }

  // ------------------------------------------------------------------ API
  async function api(method, path, body) {
    const opt = { method, headers: { 'X-ConvergeLab-Token': S.token || '' }, cache: 'no-store', credentials: 'same-origin' };
    if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    let r;
    try { r = await fetch(path, opt); } catch (e) {
      throw new Error('the local ConvergeLab server is not reachable (was "convergelab app" stopped?)');
    }
    let data = null;
    try { data = await r.json(); } catch (e) { data = null; }
    if (!r.ok) throw new Error((data && data.error) || ('HTTP ' + r.status));
    return data;
  }

  // ------------------------------------------------------------------ rendering
  let pending = [];
  const later = fn => pending.push(fn);
  function flush() { const p = pending; pending = []; p.forEach(f => f()); }
  function render() {
    hideTip();
    pending = [];
    document.querySelectorAll('#tabs a').forEach(a => a.classList.toggle('on', a.dataset.view === S.view));
    document.querySelectorAll('#tabs a').forEach(a => a.toggleAttribute('aria-current', a.dataset.view === S.view));
    main.replaceChildren((VIEWS[S.view] || vOverview)());
    flush();
  }
  function renderInto(id, node) {
    const el = document.getElementById(id);
    if (!el) return;
    hideTip();
    el.replaceChildren(node);
    flush();
  }
  function go(view) { if (location.hash !== '#/' + view) location.hash = '#/' + view; else route(); window.scrollTo(0, 0); }

  // ------------------------------------------------------------------ charts
  function svgRoot(w, hgt, label) {
    return s('svg', { class: 'chart', width: w, height: hgt, viewBox: `0 0 ${w} ${hgt}`, role: 'img', 'aria-label': label });
  }
  function chartBox(hgt, draw) {
    const box = h('div', { class: 'chartbox' });
    box.style.minHeight = hgt + 'px';
    later(() => { const w = Math.max(280, Math.floor(box.clientWidth)); box.replaceChildren(draw(w, hgt)); });
    return box;
  }
  function barPathH(x0, x1, yc, hh, r) {
    const y0 = yc - hh / 2, y1 = yc + hh / 2, len = Math.abs(x1 - x0);
    r = Math.min(r, len, hh / 2);
    if (len < 0.5) return `M${x0},${y0} V${y1}`;
    if (x1 >= x0) return `M${x0},${y0} H${x1 - r} Q${x1},${y0} ${x1},${y0 + r} V${y1 - r} Q${x1},${y1} ${x1 - r},${y1} H${x0} Z`;
    return `M${x0},${y0} H${x1 + r} Q${x1},${y0} ${x1},${y0 + r} V${y1 - r} Q${x1},${y1} ${x1 + r},${y1} H${x0} Z`;
  }

  /** Diverging bars: contribution of each input to the score (log-odds). */
  function driverChart(drivers, positiveIsBad) {
    const rows = (drivers || []).filter(d => d.contribution != null && Math.abs(d.contribution) > 1e-9);
    if (!rows.length) return h('p', { class: 'muted small' }, 'No single input stands out: the score is close to the training average.');
    const rowH = 46, hgt = rows.length * rowH + 22;
    const box = chartBox(hgt, (w) => {
      const svg = svgRoot(w, hgt, 'Contribution of each input to the score');
      const maxAbs = Math.max.apply(null, rows.map(r => Math.abs(r.contribution)));
      const mid = Math.round(w / 2), half = w / 2 - 54;
      svg.append(s('line', { class: 'zero', x1: mid, x2: mid, y1: 0, y2: hgt - 20 }));
      rows.forEach((r, i) => {
        const y = i * rowH;
        const label = r.description || r.feature;
        const bad = (r.contribution > 0) === positiveIsBad;
        const x1 = mid + r.contribution / maxAbs * half;
        svg.append(s('text', { x: 0, y: y + 13, class: 'lbl-strong' }, trunc(label, Math.floor(w / 6.8)) + ' = ' + fmtVal(r.value)));
        svg.append(s('path', { d: barPathH(mid, x1, y + 28, 12, 4), class: bad ? 'pos' : 'neg' }));
        svg.append(s('text', { x: r.contribution > 0 ? x1 + 6 : x1 - 6, y: y + 32, 'text-anchor': r.contribution > 0 ? 'start' : 'end' }, signed(r.contribution)));
        const hit = s('rect', { class: 'hit', x: 0, y, width: w, height: rowH });
        bindTip(hit, () => [label, `input ${r.feature} = ${fmtVal(r.value)}`,
          `${signed(r.contribution)} on the log-odds scale: pushes ${bad ? 'toward failure' : 'toward success'}`]);
        svg.append(hit);
      });
      svg.append(s('text', { x: mid, y: hgt - 4, 'text-anchor': 'middle' }, '← lowers the score     raises the score →'));
      return svg;
    });
    return h('div', null, box, h('div', { class: 'legend' },
      h('span', null, h('i', { class: 'sq', 'data-c': 'pos' }), 'toward failure'),
      h('span', null, h('i', { class: 'sq', 'data-c': 'neg' }), 'toward success')));
  }

  /** Early-warning score at each checkpoint (log2 iterations), with the alarm threshold. */
  function timelineChart(tl) {
    const pts = (tl && tl.points) || [];
    if (!pts.length) {
      return h('p', { class: 'muted small' }, tl && tl.iterations != null
        ? `${tl.iterations} Newton iteration(s) so far: the first score is computed at 8 iterations.`
        : 'No checkpoint reached yet.');
    }
    const hgt = 250;
    return chartBox(hgt, (w) => {
      const m = { l: 42, r: 14, t: 16, b: 36 }, iw = w - m.l - m.r, ih = hgt - m.t - m.b;
      const maxK = Math.max(512, pts[pts.length - 1].iterations);
      const x = k => m.l + (Math.log2(k) - 3) / (Math.log2(maxK) - 3) * iw;
      const y = v => m.t + (1 - v) * ih;
      const svg = svgRoot(w, hgt, 'Early-warning score by Newton iterations');
      if (maxK > 512) {
        const xb = x(512);
        svg.append(s('rect', { class: 'oor', x: xb, y: m.t, width: w - m.r - xb, height: ih }));
        svg.append(s('text', { x: xb + 6, y: m.t + ih - 6 }, 'beyond the training checkpoints'));
      }
      const g = s('g', { class: 'grid' });
      [0, 0.25, 0.5, 0.75, 1].forEach(v => {
        g.append(s('line', { x1: m.l, x2: w - m.r, y1: y(v), y2: y(v) }));
        svg.append(s('text', { x: m.l - 7, y: y(v) + 4, 'text-anchor': 'end' }, v.toFixed(2)));
      });
      svg.prepend(g);
      const step = maxK > 8192 ? 4 : (maxK > 1024 ? 2 : 1);
      for (let e = 3; 2 ** e <= maxK; e += step) {
        const k = 2 ** e;
        svg.append(s('line', { class: 'axis', x1: x(k), x2: x(k), y1: m.t + ih, y2: m.t + ih + 4 }));
        svg.append(s('text', { x: x(k), y: m.t + ih + 16, 'text-anchor': 'middle' }, k >= 1024 ? (k / 1024) + 'k' : String(k)));
      }
      svg.append(s('line', { class: 'axis', x1: m.l, x2: w - m.r, y1: m.t + ih, y2: m.t + ih }));
      svg.append(s('text', { x: m.l + iw / 2, y: hgt - 3, 'text-anchor': 'middle' }, 'Newton iterations so far (log scale)'));
      if (tl.threshold != null) {
        svg.append(s('line', { class: 'thr', x1: m.l, x2: w - m.r, y1: y(tl.threshold), y2: y(tl.threshold) }));
        svg.append(s('text', { x: w - m.r, y: y(tl.threshold) - 6, 'text-anchor': 'end', class: 'lbl-strong' }, `alarm threshold ${tl.threshold.toFixed(2)}`));
      }
      svg.append(s('path', { class: 'series', d: pts.map((p, i) => (i ? 'L' : 'M') + x(p.iterations).toFixed(1) + ',' + y(p.score).toFixed(1)).join(' ') }));
      pts.forEach(p => svg.append(s('circle', { class: 'mark' + (p.alarm ? ' alarm' : ''), cx: x(p.iterations), cy: y(p.score), r: 4 })));
      const xh = s('line', { class: 'xhair', x1: 0, x2: 0, y1: m.t, y2: m.t + ih, visibility: 'hidden' });
      svg.append(xh);
      const hit = s('rect', { class: 'hit', x: m.l, y: m.t, width: iw, height: ih });
      const near = px => pts.reduce((b, p) => Math.abs(x(p.iterations) - px) < Math.abs(x(b.iterations) - px) ? p : b, pts[0]);
      const tipFor = p => {
        const lines = [`${p.iterations} iterations: score ${fmt(p.score, 3)}${p.alarm ? '  (ALARM)' : ''}`,
          `progress ${pct(p.progress)} of the step · ${p.cutbacks} cut-back(s)`];
        if (p.outside_training_range && p.outside_training_range.length) lines.push('some inputs outside the training range');
        (p.drivers || []).slice(0, 3).forEach(d => lines.push(`${signed(d.contribution)}  ${d.description || d.feature}`));
        return lines;
      };
      const show = (ev, p) => { xh.setAttribute('x1', x(p.iterations)); xh.setAttribute('x2', x(p.iterations)); xh.setAttribute('visibility', 'visible'); showTip(ev, tipFor(p)); };
      hit.addEventListener('mousemove', ev => { const r = svg.getBoundingClientRect(); show(ev, near((ev.clientX - r.left) * w / r.width)); });
      hit.addEventListener('mouseleave', () => { xh.setAttribute('visibility', 'hidden'); hideTip(); });
      hit.setAttribute('tabindex', '0');
      hit.addEventListener('focus', () => { const r = svg.getBoundingClientRect(); const p = pts[pts.length - 1]; show({ clientX: r.left + x(p.iterations) * r.width / w, clientY: r.top + y(p.score) }, p); });
      hit.addEventListener('blur', () => { xh.setAttribute('visibility', 'hidden'); hideTip(); });
      svg.append(hit);
      return svg;
    });
  }

  /** Horizontal bars of a 0..1 value per row (one series). */
  function valueBars(rows, opts) {
    opts = opts || {};
    const rowH = 34, hgt = rows.length * rowH + 26;
    return chartBox(hgt, (w) => {
      const svg = svgRoot(w, hgt, opts.label || 'bar chart');
      const lw = Math.min(opts.labelWidth || 270, Math.floor(w * 0.42));
      const x0 = lw + 12, x1 = w - (opts.rightPad == null ? 120 : opts.rightPad), bw = x1 - x0;
      const lo = opts.min || 0, sc = v => x0 + (v - lo) / (1 - lo) * bw;
      const g = s('g', { class: 'grid' });
      [0, 0.25, 0.5, 0.75, 1].filter(v => v >= lo).forEach(v => {
        g.append(s('line', { x1: sc(v), x2: sc(v), y1: 0, y2: hgt - 22 }));
        svg.append(s('text', { x: sc(v), y: hgt - 6, 'text-anchor': 'middle' }, v.toFixed(2)));
      });
      svg.append(g);
      if (opts.ref != null) {
        svg.append(s('line', { class: 'thr', x1: sc(opts.ref), x2: sc(opts.ref), y1: 0, y2: hgt - 22 }));
      }
      rows.forEach((r, i) => {
        const y = i * rowH;
        svg.append(s('text', { x: 0, y: y + 21, class: r.strong ? 'lbl-strong' : '' }, trunc(r.label, Math.floor(lw / 6.6))));
        if (r.value != null) {
          svg.append(s('path', { d: barPathH(x0, Math.max(x0, sc(r.value)), y + 17, 14, 4), class: 'bar' + (r.muted ? ' muted' : '') }));
          svg.append(s('text', { x: Math.max(x0, sc(r.value)) + 6, y: y + 21, class: 'lbl-strong' }, r.valueText || fmt(r.value, 2)));
        }
        if (r.right) svg.append(s('text', { x: w, y: y + 21, 'text-anchor': 'end' }, r.right));
        const hit = s('rect', { class: 'hit', x: 0, y, width: w, height: rowH });
        if (r.tip) bindTip(hit, r.tip);
        svg.append(hit);
      });
      return svg;
    });
  }

  /** Reliability diagram: mean score vs observed frequency per bin. */
  function reliabilityChart(bins) {
    const pts = (bins || []).filter(b => b.mean_score != null && b.observed != null);
    if (!pts.length) return h('p', { class: 'muted small' }, 'No reliability data.');
    const hgt = 230;
    return chartBox(hgt, (w) => {
      w = Math.min(w, 340);
      const m = { l: 40, r: 12, t: 10, b: 36 }, iw = w - m.l - m.r, ih = hgt - m.t - m.b;
      const x = v => m.l + v * iw, y = v => m.t + (1 - v) * ih;
      const svg = svgRoot(w, hgt, 'Reliability: mean score against observed frequency');
      const g = s('g', { class: 'grid' });
      [0, 0.5, 1].forEach(v => {
        g.append(s('line', { x1: m.l, x2: m.l + iw, y1: y(v), y2: y(v) }));
        g.append(s('line', { x1: x(v), x2: x(v), y1: m.t, y2: m.t + ih }));
        svg.append(s('text', { x: m.l - 6, y: y(v) + 4, 'text-anchor': 'end' }, v.toFixed(1)));
        svg.append(s('text', { x: x(v), y: m.t + ih + 15, 'text-anchor': 'middle' }, v.toFixed(1)));
      });
      svg.append(g);
      svg.append(s('line', { class: 'diag', x1: x(0), y1: y(0), x2: x(1), y2: y(1) }));
      svg.append(s('text', { x: m.l + iw / 2, y: hgt - 3, 'text-anchor': 'middle' }, 'mean score in the bin'));
      svg.append(s('path', { class: 'series', d: pts.map((p, i) => (i ? 'L' : 'M') + x(p.mean_score) + ',' + y(p.observed)).join(' ') }));
      pts.forEach(p => {
        const c = s('circle', { class: 'mark', cx: x(p.mean_score), cy: y(p.observed), r: 4.5 });
        svg.append(c);
        const hit = s('circle', { class: 'hit', cx: x(p.mean_score), cy: y(p.observed), r: 12 });
        bindTip(hit, () => [`scores ${p.bin}`, `mean score ${fmt(p.mean_score, 3)} · observed ${fmt(p.observed, 3)}`, `${p.n} rows`]);
        svg.append(hit);
      });
      return svg;
    });
  }

  function meter(p, band, ticks) {
    const m = h('div', { class: 'meter ' + band[0], role: 'meter', 'aria-valuemin': '0', 'aria-valuemax': '1',
      'aria-valuenow': p == null ? '0' : String(p), 'aria-label': band[1] });
    const fill = h('i');
    fill.style.width = (p == null ? 0 : Math.max(1.5, p * 100)) + '%';
    m.append(fill);
    (ticks || []).forEach(t => { const k = h('span', { class: 'tick', title: t.label }); k.style.left = (t.at * 100) + '%'; m.append(k); });
    return h('div', null, m, h('div', { class: 'meter-scale' }, h('span', null, '0'), h('span', null, '0.5'), h('span', null, '1')));
  }
  function riskBand(p) {
    if (p == null) return ['s-none', 'no score'];
    if (p < 0.2) return ['s-good', 'low'];
    if (p < 0.5) return ['s-warn', 'moderate'];
    if (p < 0.8) return ['s-serious', 'high'];
    return ['s-crit', 'very high'];
  }
  function recBand(p) {
    if (p == null) return ['s-none', 'no score'];
    if (p >= 0.7) return ['s-good', 'likely'];
    if (p >= 0.4) return ['s-warn', 'uncertain'];
    if (p >= 0.15) return ['s-serious', 'unlikely'];
    return ['s-crit', 'very unlikely'];
  }
  const bandLevel = b => ({ 's-good': 'good', 's-warn': 'warning', 's-serious': 'serious', 's-crit': 'crit' })[b[0]] || 'none';

  function evidenceOf(name) { return (S.status && S.status.evidence && S.status.evidence[name]) || null; }
  function verdictTag(v) { const E = EVID[(v || {}).level] || EVID.pending; return tag(E[0], E[2]); }
  function evidenceLine(name) {
    const ev = evidenceOf(name);
    if (!ev) return null;
    const E = EVID[ev.level] || EVID.pending;
    const where = ev.experiment ? `${ev.experiment}: ` : '';
    const caution = ev.level === 'not_shown' || ev.level === 'worse' ? ' Treat this score as a rough indication.' : '';
    return h('div', { class: 'evline small' }, tag(E[0], E[1]),
      h('span', { class: 'muted' }, ev.level === 'pending' ? 'No held-out test of these exact model files yet; the score is backed by cross-validation only.' : where + ev.text + '.' + caution),
      h('a', { href: '#/models' }, 'evidence'));
  }
  function scoreHero(title, a, band, caption, model) {
    const p = a ? a.score : null;
    const oor = (a && a.out_of_training_range) || [];
    return h('div', { class: 'card' },
      h('h3', null, title),
      h('div', { class: 'row' }, h('div', { class: 'hero-num' }, p == null ? '–' : pct(p)), tag(bandLevel(band), band[1])),
      meter(p, band),
      h('div', { class: 'hero-cap' }, caption),
      model ? evidenceLine(model) : null,
      a && a.reliability ? h('p', { class: 'small', style: null }, h('b', null, 'Inputs: '), a.reliability) : null,
      oor.length ? h('details', null, h('summary', null, `${oor.length} input(s) outside the training range`),
        h('div', { class: 'tablewrap' }, h('table', { class: 't' },
          h('thead', null, h('tr', null, h('th', null, 'input'), h('th', { class: 'num' }, 'value'), h('th', { class: 'num' }, 'training range'))),
          h('tbody', null, oor.map(o => h('tr', null, h('td', null, o.description || o.feature),
            h('td', { class: 'num' }, fmtVal(o.value)), h('td', { class: 'num' }, fmtVal(o.training_min) + ' … ' + fmtVal(o.training_max)))))))) : null,
      a && a.missing_inputs && a.missing_inputs.length ? h('p', { class: 'small muted' }, 'Missing inputs (filled with training medians): ' + a.missing_inputs.join(', ')) : null);
  }

  function featureTable(list) {
    return h('div', { class: 'tablewrap' }, h('table', { class: 't' },
      h('thead', null, h('tr', null, h('th', null, 'input'), h('th', null, 'meaning'), h('th', { class: 'num' }, 'value'))),
      h('tbody', null, (list || []).map(f => h('tr', null, h('td', { class: 'mono' }, f.feature),
        h('td', null, (f.description || '').replace(/^(deck|failed run|log so far|action): /, '')), h('td', { class: 'num' }, fmtVal(f.value)))))));
  }

  // ------------------------------------------------------------------ preview overlay
  async function openPreview(deck, action) {
    S.preview = { busy: true, res: null, err: null, action };
    renderPreview();
    try { S.preview.res = await api('POST', '/api/preview', { deck, action }); } catch (e) { S.preview.err = e.message; }
    if (S.preview) { S.preview.busy = false; renderPreview(); }
  }
  function renderPreview() {
    let ov = document.getElementById('overlay');
    if (!S.preview) { if (ov) ov.remove(); return; }
    const close = () => { S.preview = null; renderPreview(); };
    const p = S.preview, r = p.res;
    const body = p.busy ? h('p', null, spinner(), ' preparing the change…') : p.err ? errBox(p.err) :
      h('div', { class: 'stack' },
        r.applicable ? banner('info', r.title, `Mode: ${r.mode}. Only numerical settings change; the physics (materials, contact, friction, loads, tolerances) stays as written.`)
          : banner('warning', r.title + ': not applicable to this deck', r.reason || ''),
        r.diff ? h('pre', { class: 'diff' }, r.diff.split('\n').map(l => h('span', {
          class: l.startsWith('@@') ? 'hunk' : (l.startsWith('+') && !l.startsWith('+++')) ? 'add' : (l.startsWith('-') && !l.startsWith('---')) ? 'del' : null }, l + '\n'))) : null,
        h('p', { class: 'small muted' }, 'This is a preview: nothing was written. A recovery run copies the edited deck into a new run directory.'));
    const card = h('div', { class: 'card', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Preview of a numerical change' },
      h('div', { class: 'row' }, h('h2', null, 'Preview of the change'), h('span', { class: 'spacer' }),
        h('button', { class: 'btn small', onclick: close, id: 'closeprev' }, 'Close')), body);
    const node = h('div', { class: 'overlay', id: 'overlay', onclick: e => { if (e.target === e.currentTarget) close(); } }, card);
    if (ov) ov.replaceWith(node); else document.body.append(node);
    const btn = document.getElementById('closeprev');
    if (btn) btn.focus();
  }
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && S.preview) { S.preview = null; renderPreview(); } });

  // ------------------------------------------------------------------ status chips
  async function refreshStatus() {
    try { S.status = await api('GET', '/api/status'); S.statusErr = null; } catch (e) { S.statusErr = e.message; }
    renderChips();
  }
  function renderChips() {
    const st = S.status, chips = $('#chips');
    if (!st) { chips.replaceChildren(S.statusErr ? h('span', { class: 'chip' }, h('span', { class: 'dot s-crit' }), 'server unreachable') : ''); return; }
    $('#ver').textContent = 'v' + st.version;
    const fz = st.freeze || {};
    chips.replaceChildren(
      h('span', { class: 'chip', title: st.models_dir },
        h('span', { class: 'dot ' + (fz.checked ? (fz.ok ? 's-good' : 's-crit') : 's-info') }),
        fz.checked ? (fz.ok ? 'models frozen' : 'models changed') : 'custom models'),
      h('span', { class: 'chip', title: st.solver.executable || 'ccx not found on PATH' },
        h('span', { class: 'dot ' + (st.solver.available ? 's-good' : 's-warn') }),
        st.solver.available ? ('CalculiX ' + (st.solver.version || '')) : 'no solver: analysis only'),
      st.busy ? h('span', { class: 'chip' }, spinner(), 'job running') : '');
  }

  // ------------------------------------------------------------------ views
  function actionCard(n, title, text, view) {
    return h('button', { class: 'card action-card', type: 'button', onclick: () => go(view) },
      h('div', { class: 'n' }, n), h('h3', null, title), h('p', null, text));
  }
  function vOverview() {
    const st = S.status;
    const kv = st ? h('dl', { class: 'kv' },
      h('dt', null, 'Models'), h('dd', null, st.freeze.checked ? (st.freeze.ok ? tag('ok', 'shipped models, identical to the freeze manifest') : tag('error', 'differ from the freeze manifest')) : tag('info', 'custom model directory'), ' ', h('span', { class: 'mono small muted' }, st.models_dir)),
      h('dt', null, 'Solver'), h('dd', null, st.solver.available ? `CalculiX ${st.solver.version || '(version unknown)'} at ${st.solver.executable}` : 'ccx not found on PATH: checks and diagnosis of existing runs work; running does not'),
      h('dt', null, 'Solver runs'), h('dd', null, st.allow_execute ? 'allowed after you confirm in the page' : 'disabled (--no-execute)'),
      h('dt', null, 'Run directories'), h('dd', { class: 'mono small' }, st.runs_root),
      h('dt', null, 'Held-out tests'), h('dd', null, st.evidence ? h('div', { class: 'evlist' }, Object.keys(MODEL_INFO).filter(n => st.evidence[n]).map(n =>
        h('div', { class: 'row' }, verdictTag(st.evidence[n]), h('span', null, MODEL_INFO[n][0]),
          st.evidence[n].experiment ? h('span', { class: 'small muted' }, st.evidence[n].experiment) : null))) : '–')) : h('p', null, spinner(), ' contacting the local server…');
    return h('div', { class: 'stack' },
      header('Predict, diagnose and recover nonlinear CalculiX runs',
        'Everything runs on this computer. The scores come from models trained on synthetic contact-compression benchmarks; each one says which inputs drove it and when your case lies outside what the models have seen.'),
      h('div', { class: 'grid g4' },
        actionCard('Before', 'Check a deck', 'Rule checks of the numerical settings plus a learned failure-risk score, from the input deck alone.', 'check'),
        actionCard('After', 'Diagnose a failed run', 'Failure category, chance of recovery, what the early warning would have shown, and ranked numerical changes.', 'diagnose'),
        actionCard('During', 'Run with live early warning', 'Start CalculiX and follow the early-warning score as it iterates; stop a run that is going nowhere.', 'run'),
        actionCard('Recover', 'Recover automatically', 'Try numerical changes one at a time under a budget, each in a fresh run directory. Physics never changes.', 'run')),
      h('div', { class: 'grid g2' },
        h('div', { class: 'card' }, h('h2', null, 'This session'), kv),
        h('div', { class: 'card' }, h('h2', null, 'How to read the scores'),
          h('ul', { class: 'small' },
            h('li', null, 'A score is the model\'s estimated probability, calibrated on the training runs. It is not a guarantee for your model.'),
            h('li', null, 'Each score lists the inputs that pushed it up or down, and flags inputs outside the training range (treat those scores as rough).'),
            h('li', null, 'Recovery changes only numerical settings: incrementation, Newton controls, line search, linear solver. Friction, materials, loads, tolerances, stabilization and the analysis type are never changed.'),
            h('li', null, 'A recovered run counts only if it converges and passes verification.')))));
  }

  // ---------------- reports (saved locally through a Blob URL; nothing leaves the computer)
  function saveFile(name, text, type) {
    const url = URL.createObjectURL(new Blob([text], { type }));
    const a = h('a', { href: url, download: name });
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }
  const stem = p => base(p).replace(/\.[A-Za-z0-9]+$/, '').replace(/[^A-Za-z0-9._-]/g, '_') || 'report';
  const mdEsc = t => String(t == null ? '' : t).replace(/\|/g, '\\|').replace(/\n/g, ' ');
  function evidenceMd(name) {
    const ev = evidenceOf(name);
    if (!ev) return [];
    return [`Held-out status of this model: **${(EVID[ev.level] || EVID.pending)[2]}**` + (ev.experiment ? ` (${ev.experiment})` : '') + ` — ${ev.text}.`];
  }
  function driversMd(expl) {
    const rows = (expl || []).slice(0, 8);
    if (!rows.length) return [];
    return ['', '| input | value | contribution (log-odds) |', '|---|---:|---:|'].concat(
      rows.map(d => `| ${mdEsc(d.description || d.feature)} | ${fmtVal(d.value)} | ${signed(d.contribution)} |`));
  }
  function stamp() {
    const st = S.status || {};
    return [`_ConvergeLab ${st.version || ''} · models: ${st.models_dir || ''} · ${new Date().toISOString().replace('T', ' ').slice(0, 19)} UTC._`,
      '', '_Scores are model outputs calibrated on synthetic benchmark runs, not guarantees._'];
  }
  function checkReportMd(r) {
    const L = [`# Pre-flight check: ${r.deck}`, '', ...stamp(), '', `**Verdict (${r.verdict.level}):** ${r.verdict.text}`, ''];
    L.push(`Deck: \`${r.deck_path || r.deck}\` (${r.n_lines} lines, ${(r.steps || []).length} step(s))`, '', '## Rule checks', '');
    if (!(r.rules || []).length) L.push('No rule fired.');
    (r.rules || []).forEach(ru => {
      L.push(`- **${ru.level}** · ${ru.title}` + (ru.step != null ? ` (step ${ru.step})` : ''));
      if (ru.evidence) L.push(`  - evidence: ${ru.evidence}`);
      if (ru.why) L.push(`  - why: ${ru.why}`);
      if (ru.suggested_action) L.push(`  - suggested numerical change: ${ru.suggested_action_title || ru.suggested_action} (\`convergelab preview <deck> --action ${ru.suggested_action}\`)`);
    });
    (r.steps || []).forEach(st => {
      if (!st.risk) return;
      L.push('', `## Failure-risk score, step ${st.step}: ${fmt(st.risk.score, 3)} (${riskBand(st.risk.score)[1]})`, '');
      L.push(...evidenceMd('preflight_risk'));
      if (st.risk.reliability) L.push('', `Inputs: ${st.risk.reliability}`);
      L.push(...driversMd(st.risk.explanation));
      const oor = st.risk.out_of_training_range || [];
      if (oor.length) L.push('', `${oor.length} input(s) outside the training range: ` + oor.map(o => `${o.feature} = ${fmtVal(o.value)} (training ${fmtVal(o.training_min)} … ${fmtVal(o.training_max)})`).join('; ') + '.');
    });
    if ((r.warnings || []).length) L.push('', '## Parser notes', '', ...r.warnings.map(w => `- ${w}`));
    return L.join('\n') + '\n';
  }
  function diagReportMd(r) {
    const tl = r.timeline || {};
    const L = [`# Diagnosis: ${r.job} in ${base(r.run_dir)}`, '', ...stamp(), ''];
    L.push(r.converged ? '**The run converged.**' : `**The run did not converge.** Category: **${String(r.category || 'unknown').replace(/_/g, ' ')}** (evidence from the logs, not proof of a physical cause).`);
    if (r.terminal_message) L.push('', `Last solver message: \`${r.terminal_message}\``);
    const ev = Array.isArray(r.category_evidence) ? r.category_evidence : r.category_evidence ? [typeof r.category_evidence === 'string' ? r.category_evidence : JSON.stringify(r.category_evidence)] : [];
    if (ev.length) L.push('', ...ev.map(e => `- ${e}`));
    L.push('', `Increments converged: ${r.increments_converged ?? '–'} · increment attempts: ${r.increment_attempts ?? '–'} · cut-backs: ${tl.cutbacks ?? '–'} · Newton iterations: ${r.newton_iterations ?? '–'}`);
    if (r.guard) L.push('', `**The recovery loop will not try numerical changes on this run:** ${r.guard}.`);
    if (!r.converged && r.recoverability) {
      L.push('', `## Chance of recovery: ${fmt(r.recoverability.score, 3)} (${recBand(r.recoverability.score)[1]})`, '', ...evidenceMd('recoverability'));
      L.push(...driversMd(r.recoverability.explanation));
    }
    const dec = r.decisions || {};
    if (Object.keys(dec).length) {
      L.push('', '## Next step proposed by each policy', '', '| policy | next step | why |', '|---|---|---|');
      ['B', 'D', 'A'].filter(k => dec[k]).forEach(k => {
        const x = dec[k];
        L.push(`| ${POLICY_NAMES[k]} | ${x.action_id ? mdEsc(x.title || x.action_id) : 'stop' + (x.abstained ? ' (abstained)' : '')} | ${mdEsc(typeof x.why === 'string' ? x.why : JSON.stringify(x.why || ''))} |`);
      });
    }
    if ((r.action_scores || []).length) {
      L.push('', '## Numerical changes ranked by success score', '', ...evidenceMd('action_success'), '', '| change | success score | typical cost (CPU-s) | applicable |', '|---|---:|---:|---|');
      r.action_scores.forEach(a => L.push(`| ${mdEsc(a.title)} | ${fmt(a.score, 3)} | ${fmt(a.median_cost_s, 1)} | ${a.supported ? 'yes' : 'no'} |`));
    }
    if ((tl.points || []).length) {
      L.push('', '## Early warning', '', ...evidenceMd('early_warning'), '',
        tl.first_alarm_at_iterations ? `First alarm after ${tl.first_alarm_at_iterations} of ${tl.iterations} Newton iterations (threshold ${fmt(tl.threshold, 3)}).` : `No alarm (threshold ${fmt(tl.threshold, 3)}).`,
        '', '| Newton iterations | score |', '|---:|---:|', ...tl.points.map(p => `| ${p.iterations} | ${fmt(p.score, 3)} |`));
    }
    L.push('', `Run directory: \`${r.run_dir}\` · input deck: \`${r.deck || 'not found'}\``);
    return L.join('\n') + '\n';
  }
  function reportButtons(prefix, r, md) {
    return h('div', { class: 'row' }, h('span', { class: 'small muted' }, 'Save:'),
      h('button', { class: 'btn small', type: 'button', onclick: () => saveFile(prefix + '.md', md(r), 'text/markdown') }, 'Report (.md)'),
      h('button', { class: 'btn small', type: 'button', onclick: () => saveFile(prefix + '.json', JSON.stringify(r, null, 1), 'application/json') }, 'Data (.json)'));
  }

  // ---------------- folders: check every deck, or triage every run, below a folder
  const csvEsc = v => { const t = v == null ? '' : String(v); return /[",\n]/.test(t) ? '"' + t.replace(/"/g, '""') + '"' : t; };
  function rowsCsv(rows, cols) { return [cols.join(',')].concat(rows.map(r => cols.map(c => csvEsc(r[c])).join(','))).join('\n') + '\n'; }
  async function runFolder(kind) {
    const f = S.folders[kind];
    if (!f.path.trim()) { f.err = 'Give the path of a folder on this computer.'; renderInto('folder-' + kind, folderContent(kind)); return; }
    f.busy = true; f.err = null; f.res = null; renderInto('folder-' + kind, folderContent(kind));
    try { f.res = await api('POST', kind === 'check' ? '/api/check_folder' : '/api/diagnose_folder', { path: f.path }); f.path = f.res.folder; }
    catch (e) { f.err = e.message; }
    f.busy = false; renderInto('folder-' + kind, folderContent(kind));
  }
  const VERDICT_TAG = { error: ['error', 'error'], unreadable: ['error', 'unreadable'], warning: ['warning', 'review'], info: ['info', 'not checked'], ok: ['ok', 'ok'] };
  function folderTable(kind, res) {
    const rows = res.rows || [];
    if (!rows.length) return h('p', { class: 'muted small' }, kind === 'check' ? 'No .inp file found below this folder.' : 'No CalculiX run (.sta file) found below this folder.');
    if (kind === 'check') {
      const n = k => rows.filter(r => r.verdict === k).length;
      return h('div', { class: 'stack-s' },
        h('p', { class: 'small' }, `${rows.length} deck(s): ${n('error')} with errors, ${n('warning')} to review, ${n('ok')} without findings` +
          (n('info') ? `, ${n('info')} not checked (no static step)` : '') + (n('unreadable') ? `, ${n('unreadable')} unreadable` : '') + '. Riskiest first; click a deck for its full check.'),
        h('div', { class: 'tablewrap' }, h('table', { class: 't clickable' },
          h('thead', null, h('tr', null, h('th', null, 'verdict'), h('th', { class: 'num' }, 'risk'), h('th', { class: 'num' }, 'errors'),
            h('th', { class: 'num' }, 'warnings'), h('th', { class: 'num', title: 'inputs outside the training range' }, 'outside'), h('th', null, 'deck'))),
          h('tbody', null, rows.map(r => h('tr', { tabindex: '0', title: 'Open the full check of ' + r.name,
            onclick: () => { S.check.path = r.deck; doCheck({ path: r.deck }); window.scrollTo(0, 0); },
            onkeydown: e => { if (e.key === 'Enter') { S.check.path = r.deck; doCheck({ path: r.deck }); window.scrollTo(0, 0); } } },
            h('td', null, tag.apply(null, VERDICT_TAG[r.verdict] || ['info', r.verdict])),
            h('td', { class: 'num' }, r.risk == null ? '–' : pct(r.risk)),
            h('td', { class: 'num' }, r.errors == null ? '–' : String(r.errors)), h('td', { class: 'num' }, r.warnings == null ? '–' : String(r.warnings)),
            h('td', { class: 'num' }, r.inputs_outside_training == null ? '–' : String(r.inputs_outside_training)),
            h('td', null, h('div', { class: 'mono small' }, r.name), r.first_finding ? h('div', { class: 'small muted' }, r.first_finding) : null)))))),
        (res.skipped_include_files || []).length ? h('p', { class: 'small muted' }, `Skipped (included by another deck): ${res.skipped_include_files.join(', ')}`) : null,
        h('div', { class: 'row' }, h('button', { class: 'btn small', type: 'button', onclick: () => saveFile('deck_check.csv',
          rowsCsv(rows, ['name', 'verdict', 'risk', 'errors', 'warnings', 'inputs_outside_training', 'first_finding', 'deck']), 'text/csv') }, 'Save table (.csv)')));
    }
    const failed = rows.filter(r => r.state === 'failed').length;
    return h('div', { class: 'stack-s' },
      h('p', { class: 'small' }, `${rows.length} run(s): ${failed} failed, ${rows.filter(r => r.state === 'converged').length} converged` +
        (rows.some(r => r.state === 'unreadable') ? `, ${rows.filter(r => r.state === 'unreadable').length} unreadable` : '') + '. Failed runs first, the most recoverable at the top; click a run for its full diagnosis.'),
      h('div', { class: 'tablewrap' }, h('table', { class: 't clickable' },
        h('thead', null, h('tr', null, h('th', null, 'state'), h('th', { class: 'num' }, 'recovery'), h('th', null, 'category'),
          h('th', null, 'policy B next'), h('th', null, 'policy D next'), h('th', null, 'run'))),
        h('tbody', null, rows.map(r => {
          const open = () => { Object.assign(S.diag, { runDir: r.run_dir, job: r.job, deck: '' }); doDiagnose(); window.scrollTo(0, 0); };
          return h('tr', { tabindex: '0', title: 'Open the full diagnosis of ' + r.name, onclick: open, onkeydown: e => { if (e.key === 'Enter') open(); } },
            h('td', null, r.state === 'failed' ? tag('error', 'failed') : r.state === 'converged' ? tag('ok', 'converged') : tag('warning', r.state)),
            h('td', { class: 'num' }, r.recoverability == null ? '–' : pct(r.recoverability)),
            h('td', null, String(r.category || '–').replace(/_/g, ' ')),
            h('td', { class: 'mono small' }, r.policy_B_next || '–'), h('td', { class: 'mono small' }, r.policy_D_next || '–'),
            h('td', null, h('div', { class: 'mono small' }, r.name + (r.job !== 'job' ? ` (${r.job})` : '')), r.note ? h('div', { class: 'small muted' }, r.note) : null));
        })))),
      h('div', { class: 'row' }, h('button', { class: 'btn small', type: 'button', onclick: () => saveFile('run_triage.csv',
        rowsCsv(rows, ['name', 'job', 'state', 'category', 'recoverability', 'policy_B_next', 'policy_D_next', 'first_alarm_at_iterations', 'newton_iterations', 'note', 'run_dir']), 'text/csv') }, 'Save table (.csv)')));
  }
  function folderContent(kind) {
    const f = S.folders[kind];
    if (f.err) return errBox(f.err);
    if (f.busy) return h('p', null, spinner(), kind === 'check' ? ' checking every deck…' : ' reading every run…');
    return f.res ? folderTable(kind, f.res) : h('span');
  }
  function folderCard(kind) {
    const f = S.folders[kind];
    const id = 'folder-path-' + kind;
    return h('details', { class: 'card', open: f.open || f.res || f.busy || f.err ? true : null, ontoggle: e => { f.open = e.target.open; } },
      h('summary', null, kind === 'check' ? 'Check every deck in a folder' : 'Triage every run in a folder'),
      h('div', { class: 'stack-s' },
        h('div', { class: 'row top' },
          h('div', { class: 'field' }, h('label', { class: 'lbl', for: id }, kind === 'check' ? 'Folder with input decks (searched recursively for .inp files)' : 'Folder with run directories (every directory with a .sta file below it)'),
            input(id, f.path, v => { f.path = v; }, '/path/to/folder', () => runFolder(kind))),
          h('div', null, h('label', { class: 'lbl' }, ' '), h('button', { class: 'btn', type: 'button', onclick: () => runFolder(kind) }, kind === 'check' ? 'Check folder' : 'Triage folder'))),
        h('div', { id: 'folder-' + kind }, folderContent(kind))));
  }

  // ---------------- check
  async function loadExamples() {
    if (S.check.examples) return;
    try { S.check.examples = (await api('GET', '/api/examples')).examples; if (S.view === 'check') render(); } catch (e) { S.check.examples = []; }
  }
  async function doCheck(body) {
    const c = S.check;
    if (!body) {
      if (!c.path.trim()) { c.err = 'Give the path of an input deck (.inp), upload one, or try an example.'; render(); return; }
      body = { path: c.path };
    }
    c.busy = true; c.err = null; render();
    try { c.res = await api('POST', '/api/check', body); c.step = null; if (!body.text) c.path = c.res.deck_path; } catch (e) { c.err = e.message; }
    c.busy = false; render();
  }
  async function useExample(id) {
    try { const r = await api('POST', '/api/examples', { id }); S.check.path = r.deck_path; await doCheck({ path: r.deck_path }); }
    catch (e) { S.check.err = e.message; render(); }
  }
  async function checkUpload(file) {
    try { const f = (await readFiles([file]))[0]; await doCheck({ name: f.name.replace(/[^A-Za-z0-9._-]/g, '_'), text: f.text }); }
    catch (e) { S.check.err = e.message; render(); }
  }
  function vCheck() {
    const c = S.check;
    loadExamples();
    const form = h('div', { class: 'card stack' },
      h('div', { class: 'row top' },
        h('div', { class: 'field' }, h('label', { class: 'lbl', for: 'deckpath' }, 'Input deck (.inp) on this computer'),
          input('deckpath', c.path, v => { c.path = v; }, '/path/to/model.inp', () => doCheck())),
        h('div', null, h('label', { class: 'lbl' }, ' '), h('button', { class: 'btn primary', onclick: () => doCheck(), disabled: c.busy }, c.busy ? spinner() : null, 'Check deck'))),
      h('div', { class: 'row' }, fileButton('Upload a deck…', '.inp,.txt', false, f => checkUpload(f[0])),
        h('span', { class: 'muted small' }, 'Try a synthetic example:'),
        (c.examples || []).map(e => h('button', { class: 'btn small', type: 'button', title: e.text, onclick: () => useExample(e.id) }, e.title))),
      h('div', { class: 'hint' }, 'An uploaded deck cannot resolve its *INCLUDE files: give the path when the deck includes others.'),
      c.err ? errBox(c.err) : null);
    return h('div', { class: 'stack' },
      header('Check a deck before running', 'Rules that read the numerical settings, plus a learned failure-risk score from the deck alone. Nothing is run.'),
      form, folderCard('check'), c.res ? checkResult(c.res) : (c.busy ? null : empty('The verdict, the risk score and what drives it appear here.')));
  }
  function checkResult(r) {
    const c = S.check;
    const steps = r.steps || [];
    let idx = c.step;
    if (idx == null || idx >= steps.length) {
      idx = 0;
      steps.forEach((st, i) => { if (st.risk && steps[idx].risk && st.risk.score > steps[idx].risk.score) idx = i; });
    }
    const st = steps[idx];
    const risk = st && st.risk;
    const band = riskBand(risk ? risk.score : null);
    const v = r.verdict || { level: 'info', text: '' };
    const rules = r.rules || [];
    const out = [];
    const vtext = String(v.text || '').replace(/^Review before running: /, '');
    out.push(banner(v.level === 'ok' ? 'ok' : v.level, v.level === 'ok' ? 'No problem found in the numerical settings' :
      v.level === 'error' ? 'The deck cannot finish as written' : v.level === 'info' ? 'Not checked' : 'Review before running',
      vtext.charAt(0).toUpperCase() + vtext.slice(1),
      h('div', { class: 'small muted' }, `${r.deck} · ${r.n_lines} lines · ${steps.length} step(s)` + (r.uploaded ? ' · uploaded copy' : ''))));
    if (steps.length > 1) {
      out.push(h('div', { class: 'row' }, h('span', { class: 'small muted' }, 'Step:'),
        h('div', { class: 'seg' }, steps.map((x, i) => h('button', { class: i === idx ? 'on' : null, type: 'button', onclick: () => { c.step = i; render(); } },
          `Step ${x.step}` + (x.risk ? ` · ${pct(x.risk.score)}` : ''))))));
    }
    const ruleList = rules.length ? h('ul', { class: 'rules' }, rules.map(ru => h('li', null,
      h('div', { class: 'row' }, tag(ru.level === 'error' ? 'error' : ru.level === 'warning' ? 'warning' : 'info', ru.level), h('b', null, ru.title),
        ru.step != null ? h('span', { class: 'small muted' }, 'step ' + ru.step) : null),
      ru.evidence ? h('div', { class: 'ev' }, ru.evidence) : null,
      ru.why ? h('div', { class: 'why' }, ru.why) : null,
      ru.suggested_action ? h('div', { class: 'row small' }, h('span', null, 'Suggested numerical change: ', h('b', null, ru.suggested_action_title || ru.suggested_action)),
        h('button', { class: 'btn small', type: 'button', onclick: () => openPreview(r.deck_path, ru.suggested_action) }, 'Preview change')) : null)))
      : h('p', { class: 'muted' }, 'No rule fired.');
    out.push(h('div', { class: 'grid g-hero' },
      risk ? scoreHero('Failure-risk score' + (steps.length > 1 ? ` (step ${st.step})` : ''), risk, band,
        'Estimated probability that the run as written ends without converging (calibrated on training decks; not a guarantee).', 'preflight_risk')
        : h('div', { class: 'card' }, h('h3', null, 'Failure-risk score'), h('p', { class: 'muted' }, 'No pre-flight model in the model directory.')),
      h('div', { class: 'card' }, h('div', { class: 'section-title' }, h('h2', null, 'Rule checks'), h('span', { class: 'muted small' }, `${rules.length} finding(s)`)), ruleList)));
    if (risk) {
      out.push(h('div', { class: 'card' }, h('div', { class: 'section-title' }, h('h2', null, 'What drives the score'),
        h('span', { class: 'muted small' }, 'contribution of each input on the log-odds scale, relative to a typical training deck')),
        driverChart(risk.explanation, true)));
    }
    const extra = [];
    if ((r.warnings || []).length) extra.push(h('div', null, h('h3', null, 'Parser notes'), h('ul', { class: 'small' }, r.warnings.map(w => h('li', null, w)))));
    out.push(h('div', { class: 'card' },
      h('div', { class: 'row' }, h('h2', null, 'Next'), h('span', { class: 'spacer' }),
        h('button', { class: 'btn', type: 'button', onclick: () => { Object.assign(S.run, { deck: r.deck_path, mode: 'run' }); go('run'); } }, 'Run this deck with live early warning'),
        h('button', { class: 'btn', type: 'button', onclick: () => { Object.assign(S.run, { deck: r.deck_path, mode: 'recover', baselineRun: '' }); go('run'); } }, 'Run with automatic recovery')),
      reportButtons('check_' + stem(r.deck), r, checkReportMd),
      extra,
      st ? h('details', null, h('summary', null, `All ${st.feature_list ? st.feature_list.length : 0} deck inputs of step ${st.step}`), featureTable(st.feature_list)) : null));
    return h('div', { class: 'stack' }, out);
  }

  // ---------------- diagnose
  async function loadRuns() {
    try { S.diag.runs = (await api('GET', '/api/runs')).runs; if (S.view === 'diagnose') render(); } catch (e) { S.diag.runs = []; }
  }
  async function doDiagnose(body) {
    const d = S.diag;
    if (!body) {
      if (!d.runDir.trim()) { d.err = 'Give the run directory (the folder with the .sta and .cvg files), or upload the files.'; render(); return; }
      body = { run_dir: d.runDir, deck: d.deck || null, job: d.job || null };
    }
    d.busy = true; d.err = null; render();
    try { d.res = await api('POST', '/api/diagnose', body); if (!body.files) d.runDir = d.res.run_dir; } catch (e) { d.err = e.message; }
    d.busy = false; render();
  }
  async function diagUpload(files) {
    try {
      const fs = await readFiles(files);
      await doDiagnose({ files: fs.map(f => ({ name: f.name.replace(/[^A-Za-z0-9._-]/g, '_'), text: f.text })) });
    } catch (e) { S.diag.err = e.message; render(); }
  }
  function vDiagnose() {
    const d = S.diag;
    if (d.runs == null) { d.runs = []; loadRuns(); }
    const form = h('div', { class: 'card stack' },
      h('div', { class: 'row top' },
        h('div', { class: 'field' }, h('label', { class: 'lbl', for: 'rundir' }, 'Run directory (contains job.sta / job.cvg)'),
          input('rundir', d.runDir, v => { d.runDir = v; }, '/path/to/run_directory', () => doDiagnose())),
        h('div', null, h('label', { class: 'lbl' }, ' '), h('button', { class: 'btn primary', onclick: () => doDiagnose(), disabled: d.busy }, d.busy ? spinner() : null, 'Diagnose'))),
      h('details', null, h('summary', null, 'Options: job name, input deck elsewhere'),
        h('div', { class: 'grid g2' },
          h('div', null, h('label', { class: 'lbl', for: 'jobname' }, 'Job name (default: detected)'), input('jobname', d.job, v => { d.job = v; }, 'job')),
          h('div', null, h('label', { class: 'lbl', for: 'diagdeck' }, 'Input deck (default: <job>.inp in the run directory)'), input('diagdeck', d.deck, v => { d.deck = v; }, '/path/to/model.inp')))),
      h('div', { class: 'row' }, fileButton('Upload run files…', '.sta,.cvg,.inp,.dat,.stdout,.log,.txt', true, diagUpload),
        h('span', { class: 'small muted' }, 'Select the .sta and .cvg files and the solver screen output (.stdout, .log or .txt); add the .inp and .dat when you have them.')),
      d.runs && d.runs.length ? h('details', null, h('summary', null, `Recent runs made by this app (${d.runs.length})`),
        h('div', { class: 'list-btns' }, d.runs.map(r => h('button', { type: 'button', onclick: () => { d.runDir = r.run_dir; doDiagnose(); } }, r.name)))) : null,
      d.err ? errBox(d.err) : null);
    return h('div', { class: 'stack' },
      header('Diagnose a run', 'Reads the logs of a finished run: failure category, chance of recovery, the early-warning history, and which numerical change to try first.'),
      form, folderCard('diag'), d.res ? diagResult(d.res) : (d.busy ? null : empty('The diagnosis appears here.')));
  }
  function decisionTable(dec) {
    const rows = ['B', 'D', 'A'].filter(k => dec && dec[k]);
    return h('div', { class: 'tablewrap' }, h('table', { class: 't' },
      h('thead', null, h('tr', null, h('th', null, 'policy'), h('th', null, 'next step'), h('th', null, 'why'))),
      h('tbody', null, rows.map(k => {
        const x = dec[k];
        return h('tr', null, h('td', null, POLICY_NAMES[k] || k),
          h('td', null, x.action_id ? h('b', null, x.title || x.action_id) : 'stop' + (x.abstained ? ' (abstained)' : '')),
          h('td', { class: 'small' }, typeof x.why === 'string' ? x.why : JSON.stringify(x.why || ''),
            x.out_of_training_range && x.out_of_training_range.length ? h('div', { class: 'muted' }, 'some inputs outside the training range') : null));
      }))));
  }
  function diagResult(r) {
    const out = [];
    const tl = r.timeline || {};
    if (r.converged) {
      out.push(banner('ok', 'The run converged', r.note || ''));
    } else {
      out.push(banner('error', 'The run did not converge: ' + String(r.category || 'unknown').replace(/_/g, ' '),
        r.terminal_message ? 'Last solver message: ' + r.terminal_message : '',
        r.category_evidence ? h('div', { class: 'small muted' }, 'Evidence: ' + (Array.isArray(r.category_evidence) ? r.category_evidence.join('; ') : typeof r.category_evidence === 'object' ? JSON.stringify(r.category_evidence) : r.category_evidence)) : null));
    }
    if (r.guard) {
      out.push(banner('warning', 'The recovery loop will not try numerical changes on this run', r.guard.charAt(0).toUpperCase() + r.guard.slice(1) + '. Each policy\'s own proposal is listed below for reference only.'));
    }
    if ((r.upload_notes || []).length) {
      out.push(banner('info', 'About the uploaded files', null, h('ul', { class: 'small' }, r.upload_notes.map(n => h('li', null, n)))));
    }
    out.push(h('div', { class: 'grid g4' },
      kpi(r.increments_converged, 'increments converged'), kpi(r.increment_attempts, 'increment attempts'),
      kpi(tl.cutbacks, 'cut-backs'), kpi(r.newton_iterations, 'Newton iterations')));
    if (!r.converged) {
      const rec = r.recoverability;
      const band = recBand(rec ? rec.score : null);
      out.push(h('div', { class: 'grid g-hero' },
        rec ? scoreHero('Chance of recovery', rec, band, 'Estimated probability that at least one numerical-settings change gives a verified result (calibrated on training runs; not a guarantee).', 'recoverability')
          : h('div', { class: 'card' }, h('h3', null, 'Chance of recovery'), h('p', { class: 'muted' }, 'No recoverability model.')),
        h('div', { class: 'card' }, h('h2', null, 'Next step proposed by each policy'), decisionTable(r.decisions),
          h('div', { class: 'row', style: null },
            h('button', { class: 'btn primary', type: 'button', disabled: !r.deck,
              onclick: () => { Object.assign(S.run, { deck: r.deck, mode: 'recover', baselineRun: r.run_dir, policy: 'B' }); go('run'); } }, 'Recover this run…'),
            !r.deck ? h('span', { class: 'small muted' }, 'needs the input deck') : null))));
    }
    out.push(h('div', { class: 'card' }, h('div', { class: 'section-title' }, h('h2', null, 'Early warning: what a watcher would have shown'),
      h('span', { class: 'small muted' }, tl.first_alarm_at_iterations ? `first alarm after ${tl.first_alarm_at_iterations} iterations (of ${tl.iterations})` : (tl.points && tl.points.length ? 'no alarm raised' : ''))),
      timelineChart(tl),
      h('p', { class: 'small muted' }, 'Score at each checkpoint the run passed (8, 16, 32 … Newton iterations). Red markers are at or above the alarm threshold, set so that about 5 % of converging training runs are flagged.'),
      evidenceLine('early_warning')));
    if (r.action_scores && r.action_scores.length) {
      const next = r.decisions && r.decisions.D && r.decisions.D.action_id;
      out.push(h('div', { class: 'card' }, h('div', { class: 'section-title' }, h('h2', null, 'Ranked numerical changes'),
        h('span', { class: 'small muted' }, 'success score per change; policy D ranks by score ÷ typical cost')),
        valueBars(r.action_scores.map(a => ({
          label: a.title, value: a.score, valueText: pct(a.score), muted: !a.supported, strong: a.action === next,
          right: a.supported ? (a.median_cost_s != null ? `~${fmt(a.median_cost_s, 1)} CPU-s` : '') : 'not applicable',
          tip: () => [a.title, `success score ${fmt(a.score, 3)} · typical cost ${fmt(a.median_cost_s, 1)} CPU-s (training median)`,
            a.supported ? (a.action === next ? 'policy D would run this next' : 'applicable to this deck') : 'not applicable to this deck'].concat(
            (a.explanation || []).slice(0, 3).map(d => `${signed(d.contribution)}  ${d.description || d.feature}`)),
        })), { label: 'Success score per numerical change', rightPad: 130 }),
        tiedNote(r.action_scores),
        evidenceLine('action_success'),
        r.deck ? h('div', { class: 'row small' }, h('span', { class: 'muted' }, 'Preview a change:'),
          r.action_scores.filter(a => a.supported).map(a => h('button', { class: 'btn small', type: 'button', onclick: () => openPreview(r.deck, a.action) }, a.title))) : null));
    }
    if (r.recoverability) {
      out.push(h('div', { class: 'card' }, h('div', { class: 'section-title' }, h('h2', null, 'What drives the chance of recovery'),
        h('span', { class: 'small muted' }, 'log-odds contributions, relative to a typical failed training run')),
        driverChart(r.recoverability.explanation, false)));
    }
    out.push(h('div', { class: 'card' },
      h('dl', { class: 'kv' }, h('dt', null, 'Run directory'), h('dd', { class: 'mono small' }, r.run_dir),
        h('dt', null, 'Job'), h('dd', { class: 'mono small' }, r.job), h('dt', null, 'Input deck'), h('dd', { class: 'mono small' }, r.deck || 'not found'),
        h('dt', null, 'Return code'), h('dd', null, r.return_code == null ? '–' : String(r.return_code))),
      r.note && !r.converged ? h('p', { class: 'small muted' }, r.note) : null,
      (r.parse_warnings || []).length ? h('details', null, h('summary', null, 'Parser notes'), h('ul', { class: 'small' }, r.parse_warnings.map(w => h('li', null, w)))) : null,
      h('details', null, h('summary', null, 'Failure-signature inputs'), featureTable(r.feature_list)),
      reportButtons('diagnosis_' + stem(r.job + '_' + base(r.run_dir)), r, diagReportMd)));
    return h('div', { class: 'stack' }, out);
  }
  function tiedNote(rows) {
    const sup = rows.filter(a => a.supported && a.score != null);
    const groups = {};
    sup.forEach(a => { const k = a.score.toFixed(6); (groups[k] = groups[k] || []).push(a.title); });
    const tied = Object.values(groups).filter(g => g.length > 1);
    if (!tied.length) return null;
    return h('p', { class: 'small muted' }, 'Equal scores: the training runs did not separate ' + tied.map(g => g.join(', ')).join('; ') +
      ' (they succeeded and failed on the same cases), so policy D orders them by typical cost.');
  }
  const kpi = (v, k) => h('div', { class: 'card kpi' }, h('div', { class: 'v' }, v == null ? '–' : String(v)), h('div', { class: 'k' }, k));

  // ---------------- run & recover
  let jobTimer = null, watchTimer = null;
  async function startJob() {
    const r = S.run;
    r.err = null;
    if (!r.deck.trim()) { r.err = 'Give the path of the input deck.'; render(); return; }
    const body = { deck: r.deck, mode: r.mode, confirm: r.confirm === true };
    if (r.mode === 'recover') { body.policy = r.policy; if (r.baselineRun.trim()) body.baseline_run = r.baselineRun; }
    else body.timeout_s = Number(r.timeout);
    r.busy = true; render();
    try { const j = await api('POST', '/api/run', body); r.jobId = j.job; r.job = null; r.confirm = false; pollJob(); refreshStatus(); }
    catch (e) { r.err = e.message; }
    r.busy = false; render();
  }
  function pollJob() {
    clearTimeout(jobTimer);
    const r = S.run;
    if (!r.jobId) return;
    api('GET', '/api/jobs/' + r.jobId).then(j => {
      r.job = j;
      renderInto('live', liveContent());
      if (j.state === 'running' || j.state === 'queued') jobTimer = setTimeout(pollJob, 1500);
      else { refreshStatus(); S.diag.runs = null; }
    }).catch(e => { r.err = e.message; renderInto('live', liveContent()); jobTimer = setTimeout(pollJob, 4000); });
  }
  async function stopJob() {
    try { await api('POST', `/api/jobs/${S.run.jobId}/stop`, {}); } catch (e) { S.run.err = e.message; }
    pollJob();
  }
  function liveContent() {
    const r = S.run, j = r.job;
    if (!r.jobId) return empty('Progress of the run appears here once started.');
    if (!j) return h('div', { class: 'card' }, spinner(), ' starting…');
    const running = j.state === 'running' || j.state === 'queued';
    const lvl = { running: 'info', queued: 'info', done: 'ok', stopped: 'warning', error: 'error' }[j.state] || 'info';
    const res = j.result || {};
    let headline = j.kind === 'run' ? 'Run' : 'Recovery';
    if (j.state === 'done' && j.kind === 'run') headline += res.converged ? ': converged' : ': did not converge';
    if (j.state === 'done' && j.kind === 'recover') headline += ': ' + String(res.final_state || '').replace(/_/g, ' ');
    if (running) headline += ' in progress';
    if (j.state === 'stopped') headline += ': stopped by you';
    if (j.state === 'error') headline += ': error';
    const tl = j.timeline;
    const latest = tl && tl.latest;
    const out = [];
    out.push(h('div', { class: 'card' },
      h('div', { class: 'row' }, tag(lvl, j.state), h('h2', { class: 'grow' }, headline), h('span', { class: 'spacer' }),
        h('span', { class: 'small muted' }, `${fmt(j.elapsed_s, 1)} s`),
        running ? h('button', { class: 'btn danger', type: 'button', onclick: stopJob, disabled: j.stop_requested }, j.stop_requested ? 'Stopping…' : 'Stop') : null),
      h('div', { class: 'small muted mono' }, j.params.deck),
      j.error ? errBox(j.error) : null,
      j.kind === 'recover' && res.stop_reason ? h('p', { class: 'small' }, `Stop reason: ${res.stop_reason}. Attempts: ${res.attempts_used}, cost ${fmt(res.cost_s, 1)} CPU-s.` + (res.manual_review ? ' Manual review recommended.' : '')) : null));
    if (tl && !tl.error) {
      const alarmNow = latest && latest.alarm;
      out.push(h('div', { class: 'card' },
        h('div', { class: 'section-title' }, h('h2', null, (j.timeline_running ? 'Live early warning' : 'Early warning') + ' · ' + base(j.current_run_dir)),
          latest ? tag(alarmNow ? 'crit' : 'ok', alarmNow ? `alarm: ${fmt(latest.score, 2)}` : `score ${fmt(latest.score, 2)}`) : null),
        h('div', { class: 'small muted' }, `${tl.iterations} Newton iterations · ${tl.increment_attempts} increment attempts · ${tl.cutbacks} cut-backs`),
        timelineChart(tl),
        evidenceLine('early_warning'),
        alarmNow && running ? banner('serious', 'The early warning is above its threshold', 'Runs like this one usually ended without converging in training. You can stop it now and diagnose the partial run, or let it continue.') : null));
    } else if (tl && tl.error) {
      out.push(h('p', { class: 'small muted' }, 'Early warning not available yet: ' + tl.error));
    }
    if (j.attempts && j.attempts.length) {
      out.push(h('div', { class: 'card' }, h('h2', null, 'Attempts'), h('div', { class: 'tablewrap' }, h('table', { class: 't' },
        h('thead', null, h('tr', null, h('th', null, '#'), h('th', null, 'action'), h('th', null, 'result'), h('th', null, 'verification'), h('th', { class: 'num' }, 'CPU-s'), h('th', null, 'run directory'), h('th', null, ''))),
        h('tbody', null, j.attempts.map((a, i) => h('tr', null, h('td', null, String(i + 1)), h('td', null, a.action),
          h('td', null, a.converged ? tag('ok', 'converged') : tag('error', a.stopped_by_user ? 'stopped' : a.timed_out ? 'timed out' : 'not converged')),
          h('td', null, a.verification), h('td', { class: 'num' }, fmt(a.cpu_s, 1)), h('td', { class: 'mono small' }, base(a.run_dir)),
          h('td', null, h('button', { class: 'btn small', type: 'button', onclick: () => { S.diag.runDir = a.run_dir; S.diag.deck = ''; S.diag.job = ''; go('diagnose'); doDiagnose(); } }, 'Diagnose')))))))));
    }
    if (res.decisions && res.decisions.length) {
      out.push(h('div', { class: 'card' }, h('h2', null, 'Decisions'), h('ol', { class: 'small' }, res.decisions.map(d => h('li', null,
        h('b', null, d.kind === 'run' ? (d.action_id || '') : d.kind), d.outcome ? ` → ${typeof d.outcome === 'string' ? d.outcome : JSON.stringify(d.outcome)}` : '',
        d.why ? h('div', { class: 'muted' }, typeof d.why === 'string' ? d.why : JSON.stringify(d.why)) : null)))));
    }
    out.push(h('details', { class: 'card', open: running || null }, h('summary', null, 'Log'), h('pre', { class: 'log' }, (j.log || []).join('\n'))));
    return h('div', { class: 'stack' }, out);
  }
  function startWatch() {
    const w = S.watch;
    if (!w.dir.trim()) { w.err = 'Give the run directory to watch.'; renderInto('watchres', watchContent()); return; }
    w.on = true; w.err = null; w.res = null; render(); pollWatch();
  }
  function stopWatch() { S.watch.on = false; clearTimeout(watchTimer); render(); }
  function pollWatch() {
    clearTimeout(watchTimer);
    const w = S.watch;
    if (!w.on) return;
    api('POST', '/api/timeline', { run_dir: w.dir, finished: false }).then(t => { w.res = t; w.err = null; })
      .catch(e => { w.err = e.message; })
      .finally(() => { renderInto('watchres', watchContent()); if (w.on) watchTimer = setTimeout(pollWatch, 2000); });
  }
  function watchContent() {
    const w = S.watch, t = w.res;
    if (w.err) return errBox(w.err);
    if (!t) return w.on ? h('p', null, spinner(), ' reading the logs…') : h('span');
    const lt = t.latest;
    return h('div', { class: 'stack' },
      h('div', { class: 'row' }, lt ? tag(lt.alarm ? 'crit' : 'ok', lt.alarm ? `alarm: ${fmt(lt.score, 2)}` : `score ${fmt(lt.score, 2)}`) : null,
        h('span', { class: 'small muted' }, `${t.iterations} Newton iterations · ${t.increment_attempts} increment attempts · ${t.cutbacks} cut-backs · job ${t.job}`)),
      timelineChart(t),
      evidenceLine('early_warning'),
      h('p', { class: 'small muted' }, 'Read-only: the app only reads the .sta and .cvg files. It cannot stop a solver it did not start; use "convergelab watch --pid" for that.'));
  }
  function policyDHint() {
    const ev = evidenceOf('action_success');
    const intro = 'The action-success model ranks the changes by score ÷ typical cost.';
    if (!ev || ev.level === 'pending') return intro + ' Its held-out test is pending: policy B is the reference.';
    if (ev.level === 'better') return intro + ` Its scores beat the per-change success rates on a held-out test (${ev.experiment}); see Models for how its recoveries compared with policy B.`;
    return intro + ` On the held-out test (${ev.experiment}) its scores were ${ev.level === 'worse' ? 'worse than' : 'not shown better than'} the per-change success rates: policy B remains the reference.`;
  }
  function vRun() {
    const r = S.run, st = S.status || { allow_execute: false, solver: {} };
    const blocked = !st.allow_execute ? 'Solver runs are disabled in this session (started with --no-execute).'
      : !st.solver.available ? 'CalculiX (ccx) was not found on PATH: install it to run decks from here.' : null;
    const form = h('div', { class: 'card stack' },
      h('div', { class: 'field' }, h('label', { class: 'lbl', for: 'rundeck' }, 'Input deck (.inp)'), input('rundeck', r.deck, v => { r.deck = v; }, '/path/to/model.inp')),
      h('div', null, h('label', { class: 'lbl' }, 'What to do'), h('div', { class: 'seg', role: 'group' },
        h('button', { type: 'button', class: r.mode === 'run' ? 'on' : null, 'aria-pressed': String(r.mode === 'run'), onclick: () => { r.mode = 'run'; render(); } }, 'Run once with live early warning'),
        h('button', { type: 'button', class: r.mode === 'recover' ? 'on' : null, 'aria-pressed': String(r.mode === 'recover'), onclick: () => { r.mode = 'recover'; render(); } }, 'Run and recover automatically'))),
      r.mode === 'recover' ? h('div', { class: 'stack' },
        h('div', null, h('label', { class: 'lbl' }, 'Recovery policy'), h('div', { class: 'seg', role: 'group' },
          ['B', 'D', 'A'].map(k => h('button', { type: 'button', class: r.policy === k ? 'on' : null, 'aria-pressed': String(r.policy === k), onclick: () => { r.policy = k; render(); } }, POLICY_NAMES[k]))),
          h('div', { class: 'hint' }, { B: 'Rules read the failure signature and pick the matching numerical change (the reference policy).',
            D: policyDHint(),
            A: 'Always tries the same changes in the same order (the simplest baseline).' }[r.policy])),
        h('div', { class: 'field' }, h('label', { class: 'lbl', for: 'baserun' }, 'Failed run directory (optional: skips re-running the deck as written)'),
          input('baserun', r.baselineRun, v => { r.baselineRun = v; }, '/path/to/failed_run'))) :
        h('div', { class: 'field' }, h('label', { class: 'lbl', for: 'tmo' }, 'Time limit (seconds)'),
          h('input', { id: 'tmo', class: 'input', type: 'number', min: '1', max: '86400', value: String(r.timeout), oninput: e => { r.timeout = e.target.value; } })),
      h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: r.confirm || null, onchange: e => { r.confirm = e.target.checked; const b = document.getElementById('startbtn'); if (b) b.disabled = !r.confirm || r.busy || !!blocked; } }),
        h('span', null, 'Start CalculiX on this computer. ', h('span', { class: 'muted' },
          `Every attempt writes a new run directory under ${st.runs_root || 'the runs folder'}; the input deck is only read.` +
          (r.mode === 'recover' ? ' The recovery budget (attempts and CPU time) from the default budget file applies.' : '')))),
      h('div', { class: 'row' }, h('button', { id: 'startbtn', class: 'btn primary', type: 'button', onclick: startJob, disabled: !r.confirm || r.busy || !!blocked }, r.busy ? spinner() : null, r.mode === 'run' ? 'Start run' : 'Start recovery'),
        blocked ? h('span', { class: 'small err' }, blocked) : null),
      r.err ? errBox(r.err) : null);
    const watch = h('div', { class: 'card stack' }, h('h2', null, 'Watch a run started elsewhere'),
      h('div', { class: 'row top' }, h('div', { class: 'field' }, h('label', { class: 'lbl', for: 'watchdir' }, 'Run directory being written by CalculiX'),
        input('watchdir', S.watch.dir, v => { S.watch.dir = v; }, '/path/to/running_job', startWatch)),
        h('div', null, h('label', { class: 'lbl' }, ' '), S.watch.on ? h('button', { class: 'btn', type: 'button', onclick: stopWatch }, 'Stop watching') : h('button', { class: 'btn', type: 'button', onclick: startWatch }, 'Watch'))),
      h('div', { id: 'watchres' }, watchContent()));
    return h('div', { class: 'stack' },
      header('Run & recover', 'Run a deck with the early-warning score updated live from its logs, or let the recovery loop try numerical changes under a budget. Every attempt gets its own new run directory.'),
      h('div', { class: 'grid g2' }, form, watch),
      h('div', { id: 'live' }, liveContent()));
  }

  // ---------------- models
  async function loadModels() {
    const m = S.models;
    if (m.res || m.busy) return;
    m.busy = true;
    try { m.res = await api('GET', '/api/models'); } catch (e) { m.err = e.message; }
    m.busy = false;
    if (S.view === 'models') render();
  }
  function metricRow(cv, n) {
    if (!cv) return h('p', { class: 'muted small' }, 'no cross-validation results');
    return h('div', { class: 'grid g4' },
      kpi(fmt(cv.auc, 3), 'AUC (ranking; 0.5 = chance)'), kpi(fmt(cv.brier, 3), 'Brier score (lower is better)'),
      kpi(fmt(cv.ece, 3), 'calibration error (ECE)'), kpi(n, 'training rows / families'));
  }
  function bestBaseline(m) {
    const bl = Object.keys(m.baselines || {}).map(b => [b, m.baselines[b].brier, m.baselines[b].auc]).filter(x => x[1] != null);
    bl.sort((a, b) => a[1] - b[1]);
    return bl[0] || null;
  }
  function evidenceBlock(c) {
    const ev = c.evidence || [];
    if (!ev.length) return h('div', null, h('h3', null, 'Held-out test'), h('p', { class: 'small muted' },
      'No held-out experiment has been run with this exact model file yet. The numbers above are development estimates.'));
    return h('div', null, h('h3', null, 'Held-out test (new families, model frozen before the outcomes were read)'),
      ev.map(e => {
        const bb = bestBaseline(e);
        return h('div', { class: 'stack-s' },
          h('div', { class: 'row' }, verdictTag(e.verdict), h('b', null, e.title),
            h('span', { class: 'small muted' }, `${e.n} rows · ${e.n_groups} families · ${pct(e.prevalence)} positive`)),
          h('p', { class: 'small' }, `AUC ${fmt(e.auc, 3)} · Brier ${fmt(e.brier, 3)} · ECE ${fmt(e.ece, 3)}` +
            (bb ? ` — best baseline (${BASELINE_NAMES[bb[0]] || bb[0]}): Brier ${fmt(bb[1], 3)}, AUC ${fmt(bb[2], 3)}` : '')),
          h('p', { class: 'small muted' }, (e.verdict && e.verdict.text ? e.verdict.text.charAt(0).toUpperCase() + e.verdict.text.slice(1) + '.' : '') +
            (e.rows_outside_training_range ? ` ${e.rows_outside_training_range} of ${e.n} rows had at least one input outside the training range.` : '')));
      }));
  }
  function claimText(p, a, b) {
    if (!p) return '';
    const v = p.verified_claim === 'first better' ? `${a} verified more` : p.verified_claim === 'second better' ? `${b} verified more` : 'no difference shown in verified recoveries';
    const c = p.cost_claim === 'first cheaper' ? `${a} cheaper` : p.cost_claim === 'second cheaper' ? `${b} cheaper` : 'no difference shown in CPU time';
    const ci = p.total_cost_diff_s ? ` (CPU-s difference ${a} − ${b}: ${signed(p.total_cost_diff_s[0], 0)}, 95 % interval ${signed(p.total_cost_diff_s[1], 0)} … ${signed(p.total_cost_diff_s[2], 0)})` : '';
    return `${a} vs ${b}: ${v}; ${c}${ci}.`;
  }
  function experimentCard(e, current) {
    const names = Object.keys(MODEL_INFO).filter(n => e.models && e.models[n]);
    const op = e.early_warning_operating_point;
    const pol = e.policies;
    const keys = pol ? Object.keys(POLICY_LONG).filter(k => pol.summary[k]) : [];
    const body = [
      h('p', { class: 'small muted' }, `${e.n_cases} held-out cases from families never used in training · models version ${e.models_version} trained on ${(e.train_datasets || []).join(', ')}` +
        (e.protocol ? ` · protocol ${e.protocol}` : '')),
      h('div', { class: 'tablewrap' }, h('table', { class: 't' },
        h('thead', null, h('tr', null, h('th', null, 'model'), h('th', { class: 'num' }, 'rows'), h('th', { class: 'num' }, 'AUC'),
          h('th', { class: 'num' }, 'Brier'), h('th', { class: 'num' }, 'best baseline Brier'), h('th', null, 'verdict (Brier, 95 % interval)'))),
        h('tbody', null, names.map(n => {
          const m = e.models[n], bb = bestBaseline(m);
          return h('tr', null, h('td', null, MODEL_INFO[n][0]), h('td', { class: 'num' }, String(m.n)), h('td', { class: 'num' }, fmt(m.auc, 3)),
            h('td', { class: 'num' }, fmt(m.brier, 3)), h('td', { class: 'num', title: bb ? (BASELINE_NAMES[bb[0]] || bb[0]) : null }, bb ? fmt(bb[1], 3) : '–'),
            h('td', null, verdictTag(m.verdict)));
        })))),
    ];
    if (op && op.model) {
      body.push(h('p', { class: 'small' }, h('b', null, 'Early warning at its threshold: '),
        `flags ${pct(op.model.failing_flagged_fraction)} of failing runs (cut-back rule: ${pct(op.cutback_rule && op.cutback_rule.failing_flagged_fraction)}), ` +
        `saves ${pct(op.model.iterations_saved_fraction)} of their iterations (rule: ${pct(op.cutback_rule && op.cutback_rule.iterations_saved_fraction)}), ` +
        `false alarms ${op.model.false_alarms}/${op.model.converging_runs} converging runs (rule: ${op.cutback_rule ? op.cutback_rule.false_alarms + '/' + op.cutback_rule.converging_runs : '–'}).`));
    }
    if (pol) {
      body.push(h('div', { class: 'tablewrap' }, h('table', { class: 't' },
        h('thead', null, h('tr', null, h('th', null, `recovery policy (${pol.n_recovery_cases} failed runs)`), h('th', { class: 'num' }, 'verified'), h('th', { class: 'num' }, 'total CPU-s'))),
        h('tbody', null, keys.map(k => h('tr', null, h('td', null, POLICY_LONG[k]), h('td', { class: 'num' }, String(pol.summary[k].verified_recoveries)),
          h('td', { class: 'num' }, fmt(pol.summary[k].total_cost_s, 0))))))));
      const dB = pol.paired && pol.paired.D_learned_minus_B_rules;
      if (dB) body.push(h('p', { class: 'small' }, claimText(dB, 'D', 'B')));
    }
    return h(current ? 'div' : 'details', { class: 'card stack' },
      current ? h('h2', null, `${e.title}: held-out test of these models`) : h('summary', null, `${e.title}: held-out test of an earlier version (${e.models_version}), not of these model files`),
      body);
  }
  function vModels() {
    const m = S.models;
    loadModels();
    if (m.err) return h('div', { class: 'stack' }, header('Models'), errBox(m.err));
    if (!m.res) return h('div', { class: 'stack' }, header('Models'), h('p', null, spinner(), ' loading…'));
    const res = m.res, byName = {};
    res.cards.forEach(c => { byName[c.name] = c; });
    const fz = res.freeze || {};
    const out = [header('Models and their evidence', 'What each model predicts, how it was chosen, and how it compares with simple baselines. Development numbers come from grouped cross-validation on the training families and are optimistic; the held-out tests are the reference.')];
    out.push(fz.checked ? (fz.ok ? banner('ok', 'Shipped models are identical to the freeze manifest', `Frozen ${fz.frozen_at_utc || ''}, before the held-out experiment was scored. Model and code hashes are checked at every evaluation.`)
      : banner('error', 'The models or the scoring code differ from the freeze manifest', (fz.differences || []).join('; ')))
      : banner('info', 'Custom model directory', fz.note || ''));
    const evd = res.evidence || { current: [], other: [] };
    if (!evd.current.length) {
      out.push(banner('info', 'No held-out test of these model files yet', 'The scores are backed by cross-validation on the training families only. A held-out experiment is scored only with the exact frozen model files.'));
    }
    evd.current.slice().reverse().forEach(e => out.push(experimentCard(e, true)));
    evd.other.forEach(e => out.push(experimentCard(e, false)));
    Object.keys(MODEL_INFO).forEach(name => {
      const c = byName[name];
      if (!c) return;
      const bl = (BASELINES[name] || []).map(b => byName[b]).filter(Boolean);
      const auc = [{ label: 'this model (' + c.selected + ')', value: c.cv && c.cv.auc, strong: true }].concat(
        bl.map(b => ({ label: BASELINE_NAMES[b.name] || b.name, value: b.cv && b.cv.auc, muted: true })));
      const op = c.operating_point;
      out.push(h('div', { class: 'card stack' },
        h('div', null, h('h2', null, MODEL_INFO[name][0]), h('p', { class: 'muted' }, MODEL_INFO[name][1]),
          h('p', { class: 'small' }, h('b', null, 'Target: '), c.label)),
        metricRow(c.cv, `${c.n_training_rows} / ${c.n_training_groups}`),
        h('div', { class: 'grid g2' },
          h('div', null, h('h3', null, 'AUC against baselines (cross-validation)'),
            valueBars(auc.map(a => ({ label: a.label, value: a.value, muted: a.muted, strong: a.strong, valueText: fmt(a.value, 3),
              tip: () => [a.label, `AUC ${fmt(a.value, 3)} (grouped cross-validation over the training families)`] })), { ref: 0.5, rightPad: 50, labelWidth: 230, label: 'AUC of the model and its baselines' }),
            h('p', { class: 'small muted' }, 'Dashed line: chance (0.5).')),
          h('div', null, h('h3', null, 'Reliability'), reliabilityChart(c.reliability),
            h('p', { class: 'small muted' }, 'Out-of-fold scores after calibration; the 2-parameter calibration was fitted on these same scores, so this is slightly optimistic. On the dashed line, a score of 0.3 means 30 % observed.'))),
        op ? h('p', { class: 'small' }, h('b', null, 'Operating point: '),
          `alarm at score ≥ ${fmt(op.threshold, 3)}: flags ${pct(op.failing_flagged_fraction)} of failing training runs, saving ${pct(op.iterations_saved_fraction)} of their iterations, with ${pct(op.false_alarm_fraction)} false alarms among converging runs (out-of-fold).`) : null,
        evidenceBlock(c),
        h('details', null, h('summary', null, `Candidates compared (${(c.candidates || []).length}) and selection`),
          h('div', { class: 'tablewrap' }, h('table', { class: 't' }, h('thead', null, h('tr', null, h('th', null, 'candidate'), h('th', { class: 'num' }, 'log loss'), h('th', { class: 'num' }, 'AUC'), h('th', { class: 'num' }, 'Brier'))),
            h('tbody', null, (c.candidates || []).map(k => h('tr', null, h('td', null, k.candidate + (k.candidate === c.selected ? '  (selected)' : '')),
              h('td', { class: 'num' }, fmt(k.oof_log_loss, 4)), h('td', { class: 'num' }, fmt(k.oof_auc, 3)), h('td', { class: 'num' }, fmt(k.oof_brier, 3))))))),
          h('p', { class: 'small muted' }, 'Selection by out-of-fold log loss (grouped 4-fold cross-validation); the selected model is refitted on all training rows, then Platt-calibrated on its out-of-fold scores.')),
        h('details', null, h('summary', null, `Inputs (${c.inputs})`), featureTable(c.input_names)),
        h('p', { class: 'small muted mono' }, `sha256 ${c.sha256_16}… · trained on ${(c.trained_on || []).join(', ')}`)));
    });
    const pd = res.policy_d || {};
    if (pd.beta != null) {
      out.push(h('div', { class: 'card stack' }, h('h2', null, 'Policy D (learned ranking)'),
        h('p', { class: 'small' }, `Ranks the applicable changes by success score ÷ (typical cost)^β with β = ${pd.beta}; stops when no score exceeds ${pd.p_stop}. Both were chosen by inner cross-validation (most verified recoveries, then least CPU time).`),
        h('div', { class: 'grid g2' },
          h('div', { class: 'tablewrap' }, h('table', { class: 't' }, h('thead', null, h('tr', null, h('th', null, 'change'), h('th', { class: 'num' }, 'typical cost (CPU-s)'))),
            h('tbody', null, Object.keys(pd.action_costs || {}).map(k => h('tr', null, h('td', { class: 'mono' }, k), h('td', { class: 'num' }, fmt(pd.action_costs[k], 2))))))),
          h('div', { class: 'tablewrap' }, h('table', { class: 't' }, h('thead', null, h('tr', null, h('th', { class: 'num' }, 'β'), h('th', { class: 'num' }, 'stop below'), h('th', { class: 'num' }, 'verified'), h('th', { class: 'num' }, 'CPU-s'))),
            h('tbody', null, (res.policy_d_selection || []).map(k => h('tr', null, h('td', { class: 'num' }, String(k.beta)), h('td', { class: 'num' }, String(k.p_stop)),
              h('td', { class: 'num' }, String(k.inner_verified)), h('td', { class: 'num' }, fmt(k.inner_cost_s, 0))))))))));
    }
    const tr = res.training || {};
    out.push(h('p', { class: 'small muted' }, `Training: datasets ${(tr.datasets || []).join(', ')} · seed ${tr.seed} · scikit-learn ${tr.sklearn_version} (training only; scoring here uses the exported JSON models in pure Python).`));
    return h('div', { class: 'stack' }, out);
  }

  // ---------------- lab: every command-line workflow, run here as a background job
  let labTimer = null;
  const JOB_LEVEL = { running: 'info', queued: 'info', done: 'ok', stopped: 'warning', error: 'error' };
  const shq = a => (/^[A-Za-z0-9_./:=@%+,-]+$/.test(a) ? a : "'" + String(a).replace(/'/g, "'\\''") + "'");
  async function loadLab() {
    const L = S.lab;
    if (L.tools || L.loading) return;
    L.loading = true;
    try { L.tools = await api('GET', '/api/lab'); L.err = null; } catch (e) { L.err = e.message; }
    L.loading = false;
    if (S.view === 'lab') render();
  }
  async function loadLabJobs() {
    try { S.lab.jobs = (await api('GET', '/api/jobs')).jobs.filter(j => j.kind === 'lab'); } catch (e) { /* optional list */ }
    renderInto('labjobs', labJobsContent());
  }
  const labTool = name => ((S.lab.tools && S.lab.tools.tools) || []).find(t => t.name === name);
  function labVals(name) {
    const L = S.lab;
    if (!L.values[name]) {
      const v = {};
      ((labTool(name) || {}).fields || []).forEach(f => { v[f.name] = f.default == null ? (f.kind === 'bool' ? false : '') : f.default; });
      L.values[name] = v;
    }
    return L.values[name];
  }
  function labField(t, f) {
    const v = labVals(t.name), id = `lab-${t.name}-${f.name}`;
    const set = x => { v[f.name] = x; };
    if (f.kind === 'bool') {
      return h('label', { class: 'check' }, h('input', { id, type: 'checkbox', checked: v[f.name] ? true : null, onchange: e => set(e.target.checked) }),
        h('span', null, f.label, f.help ? h('span', { class: 'muted' }, ' · ' + f.help) : null));
    }
    let ctl;
    if (f.kind === 'choice') {
      ctl = h('select', { id, class: 'input', onchange: e => set(e.target.value) },
        f.choices.map(c => h('option', { value: c, selected: c === v[f.name] ? true : null }, c)));
    } else if (f.kind === 'in_dirs') {
      ctl = h('textarea', { id, class: 'input mono', rows: '3', spellcheck: 'false', autocomplete: 'off', placeholder: f.placeholder || '', oninput: e => set(e.target.value) });
      ctl.value = Array.isArray(v[f.name]) ? v[f.name].join('\n') : (v[f.name] || '');
    } else if (f.kind === 'int' || f.kind === 'float') {
      ctl = h('input', { id, class: 'input', type: 'number', min: String(f.min), max: String(f.max), step: f.kind === 'int' ? '1' : 'any',
        value: String(v[f.name]), oninput: e => set(e.target.value) });
    } else {
      ctl = input(id, v[f.name], set, f.placeholder || '', startLab);
    }
    return h('div', { class: 'field' }, h('label', { class: 'lbl', for: id }, f.label + (f.required ? '' : ' (optional)')), ctl,
      f.help ? h('div', { class: 'hint' }, f.help) : null);
  }
  function setLabVals(name, vals) {
    Object.assign(labVals(name), vals);
    Object.assign(S.lab, { sel: name, startErr: null, confirm: false });
    render();
    window.scrollTo(0, 0);
  }
  async function startLab() {
    const L = S.lab, t = labTool(L.sel);
    if (!t || L.busy) return;
    const values = {};
    t.fields.forEach(f => { values[f.name] = labVals(t.name)[f.name]; });
    L.busy = true; L.startErr = null; renderInto('labform', labForm());
    try {
      const j = await api('POST', '/api/lab', { tool: t.name, values, confirm: L.confirm === true });
      Object.assign(L, { jobId: j.job, job: null, pollErr: null, confirm: false });
      pollLab(); refreshStatus(); loadLabJobs();
    } catch (e) { L.startErr = e.message; }
    L.busy = false; render();
  }
  function pollLab() {
    clearTimeout(labTimer);
    const L = S.lab;
    if (!L.jobId) return;
    api('GET', '/api/jobs/' + L.jobId).then(j => {
      L.job = j; L.pollErr = null;
      const old = document.getElementById('lablog');
      const keep = old ? { top: old.scrollTop, end: old.scrollTop + old.clientHeight >= old.scrollHeight - 8 } : { end: true };
      renderInto('labjob', labJobContent());
      const now = document.getElementById('lablog');
      if (now) now.scrollTop = keep.end ? now.scrollHeight : keep.top;
      if (j.state === 'running' || j.state === 'queued') labTimer = setTimeout(pollLab, 1500);
      else { refreshStatus(); loadLabJobs(); renderInto('labform', labForm()); }
    }).catch(e => { L.pollErr = e.message; renderInto('labjob', labJobContent()); labTimer = setTimeout(pollLab, 4000); });
  }
  async function stopLab() {
    try { await api('POST', `/api/jobs/${S.lab.jobId}/stop`, {}); } catch (e) { S.lab.pollErr = e.message; }
    pollLab();
  }
  async function useModels(dir) {
    const L = S.lab;
    L.modelsErr = null;
    if (dir != null && !String(dir).trim()) { L.modelsErr = 'Give the path of a model folder.'; render(); return; }
    try {
      S.status = await api('POST', '/api/models/use', { dir });
      Object.assign(S.models, { res: null, err: null });
      L.tools = null; delete L.values.holdout;  // its default model folder follows the models in use
      renderChips();
    } catch (e) { L.modelsErr = e.message; }
    render(); loadLab();
  }
  function labNext(j) {
    const v = j.params.values || {}, outs = ((j.result || {}).outputs || []).map(o => o.path);
    const b = (label, fn, primary) => h('button', { class: 'btn small' + (primary ? ' primary' : ''), type: 'button', onclick: fn }, label);
    const next = {
      benchmark: () => [b('Build a training dataset from it', () => setLabVals('dataset', { db: outs[1] }), true),
        b('Compare recovery policies on it', () => setLabVals('compare', { db: outs[1] })),
        b('Export a table', () => setLabVals('export', { db: outs[1] }))],
      dataset: () => [b('Train models on it', () => setLabVals('train', { datasets: v.out }), true),
        b('Use it as a held-out set', () => setLabVals('holdout', { test: v.out }))],
      train: () => [b('Use these models in the app', () => useModels(v.out), true),
        b('Evaluate them on a held-out set', () => setLabVals('holdout', { models: v.out, train: (v.datasets || []).join('\n') }))],
      compare: () => [b('Write the static dashboard', () => setLabVals('dashboard', { results: outs[1], db: v.db }), true)],
      import: () => [b('Export a table of this database', () => setLabVals('export', { db: v.db }))],
    }[j.params.tool];
    return next ? h('div', null, h('div', { class: 'lbl' }, 'Next'), h('div', { class: 'row' }, next())) : null;
  }
  function labJobContent() {
    const L = S.lab, j = L.job;
    if (!L.jobId) return h('span');
    if (!j) return h('div', { class: 'card' }, L.pollErr ? errBox(L.pollErr) : [spinner(), ' starting…']);
    const running = j.state === 'running' || j.state === 'queued';
    const t = labTool(j.params.tool);
    const title = (t ? t.title : j.params.tool) + ({ running: ': running', queued: ': starting', done: ': finished', stopped: ': stopped by you', error: ': failed' }[j.state] || '');
    const outs = (j.result && j.result.outputs) || [];
    const lines = j.output || [];
    return h('div', { class: 'card stack' },
      h('div', { class: 'row' }, tag(JOB_LEVEL[j.state] || 'info', j.state), h('h2', { class: 'grow' }, title), h('span', { class: 'spacer' }),
        h('span', { class: 'small muted' }, `${fmt(j.elapsed_s, 1)} s`),
        running ? h('button', { class: 'btn danger', type: 'button', onclick: stopLab, disabled: j.stop_requested ? true : null }, j.stop_requested ? 'Stopping…' : 'Stop') : null),
      h('div', null, h('div', { class: 'lbl' }, 'Command (the same as in a terminal)'), h('pre', { class: 'log cmd' }, 'convergelab ' + (j.params.argv || []).map(shq).join(' '))),
      j.error ? errBox(j.error) : null,
      L.pollErr ? errBox(L.pollErr) : null,
      j.params.tool === 'benchmark' && (running || j.state === 'stopped') ? h('p', { class: 'small muted' },
        'Stop ends the benchmark and every solver run it started. Finished runs are kept in the work folder; start the benchmark again with the same work folder to run only what is missing.') : null,
      outs.length ? h('div', null, h('div', { class: 'lbl' }, 'Outputs'), h('div', { class: 'evlist' }, outs.map(o =>
        h('div', { class: 'row' }, o.exists ? tag('ok', 'written') : tag('none', 'not written'), h('span', { class: 'mono small' }, o.path))))) : null,
      j.state === 'done' ? labNext(j) : null,
      h('div', null,
        h('div', { class: 'row' }, h('span', { class: 'lbl' }, 'Output' + (j.output_dropped ? ` (latest lines; ${j.output_dropped} earlier lines dropped)` : '')), h('span', { class: 'spacer' }),
          h('button', { class: 'btn small', type: 'button', onclick: () => saveFile(`convergelab_${j.params.tool}_${j.id}.txt`,
            (j.log || []).concat(['', ...lines]).join('\n') + '\n', 'text/plain') }, 'Save log (.txt)')),
        h('pre', { class: 'log', id: 'lablog', tabindex: '0', 'aria-label': 'command output' }, lines.length ? lines.join('\n') : (running ? '…' : '(no output)'))));
  }
  function labJobsContent() {
    const L = S.lab, jobs = L.jobs || [];
    return h('div', { class: 'card' }, h('h2', null, 'Jobs in this session'),
      !jobs.length ? h('p', { class: 'small muted' }, 'None yet.') :
        h('div', { class: 'tablewrap' }, h('table', { class: 't clickable' },
          h('thead', null, h('tr', null, h('th', null, 'state'), h('th', null, 'tool'), h('th', { class: 'num' }, 'time'))),
          h('tbody', null, jobs.map(x => {
            const open = () => { Object.assign(L, { jobId: x.id, job: null, pollErr: null }); renderInto('labjob', labJobContent()); pollLab(); };
            return h('tr', { tabindex: '0', title: 'Show this job', onclick: open, onkeydown: e => { if (e.key === 'Enter') open(); } },
              h('td', null, tag(JOB_LEVEL[x.state] || 'info', x.state)), h('td', null, (labTool(x.tool) || {}).title || x.tool),
              h('td', { class: 'num' }, `${fmt(x.elapsed_s, 0)} s`));
          })))));
  }
  function modelsInUseCard() {
    const st = S.status, L = S.lab;
    if (!st) return h('div', { class: 'card' }, spinner());
    return h('div', { class: 'card stack-s' }, h('h2', null, 'Models used by the app'),
      h('div', { class: 'row' }, st.shipped_models ? tag('ok', 'shipped, frozen') : tag('info', 'your models'), h('span', { class: 'mono small' }, st.models_dir)),
      h('p', { class: 'small muted' }, 'Every score in Check deck, Diagnose run and Run & recover comes from these models. Models you trained yourself have no held-out test result: their scores are marked "pending" until you evaluate them.'),
      h('div', { class: 'row top' },
        h('div', { class: 'field' }, h('label', { class: 'lbl', for: 'usemodels' }, 'Model folder'),
          input('usemodels', L.useDir, x => { L.useDir = x; }, '/path/to/my_models', () => useModels(L.useDir))),
        h('div', null, h('label', { class: 'lbl' }, ' '), h('button', { class: 'btn', type: 'button', onclick: () => useModels(L.useDir) }, 'Use these models'))),
      st.shipped_models ? null : h('div', null, h('button', { class: 'btn small', type: 'button', onclick: () => useModels(null) }, 'Back to the shipped models')),
      L.modelsErr ? errBox(L.modelsErr) : null);
  }
  function labForm() {
    const L = S.lab, t = labTool(L.sel);
    if (!t) return h('div', { class: 'card' }, L.err ? errBox(L.err) : [spinner(), ' loading the tools…']);
    const other = L.job && (L.job.state === 'running' || L.job.state === 'queued');
    const block = t.unavailable || null;
    return h('div', { class: 'card stack' },
      h('div', null, h('div', { class: 'section-title' }, h('h2', null, t.title), t.solver ? tag('warning', 'starts the solver') : null),
        h('p', { class: 'small muted' }, t.text)),
      block ? banner('warning', 'Not available in this session', block) : null,
      t.fields.length ? h('div', { class: 'stack' }, t.fields.map(f => labField(t, f))) : h('p', { class: 'small' }, 'Nothing to set.'),
      h('p', { class: 'hint' }, `Relative paths start from ${L.tools.cwd}. Outputs must be new paths: existing results are never overwritten.`),
      t.solver ? h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: L.confirm ? true : null,
        onchange: e => { L.confirm = e.target.checked; const b = document.getElementById('labstart'); if (b) b.disabled = !L.confirm || L.busy || !!block; } }),
        h('span', null, 'Start CalculiX on this computer. ', h('span', { class: 'muted' }, 'Every solver run writes a new run folder inside the work folder; nothing you already have is changed.'))) : null,
      h('div', { class: 'row' },
        h('button', { id: 'labstart', class: 'btn primary', type: 'button', onclick: startLab, disabled: L.busy || !!block || (t.solver && !L.confirm) }, L.busy ? spinner() : null, 'Run'),
        other ? h('span', { class: 'small muted' }, 'A job is running: one job runs at a time.') : null),
      L.startErr ? errBox(L.startErr) : null);
  }
  function vLab() {
    const L = S.lab;
    loadLab();
    if (L.jobs == null) { L.jobs = []; loadLabJobs(); }
    const tools = L.tools && L.tools.tools;
    const picker = !tools ? (L.err ? errBox(L.err) : h('p', null, spinner(), ' loading the tools…')) :
      h('nav', { class: 'toolnav', 'aria-label': 'Tools' }, L.tools.groups.map(g => h('div', { class: 'toolgroup' },
        h('div', { class: 'toolgroup-t' }, g),
        tools.filter(t => t.group === g).map(t => h('button', { type: 'button', class: 'toolbtn' + (t.name === L.sel ? ' on' : ''), 'aria-pressed': String(t.name === L.sel),
          onclick: () => { Object.assign(L, { sel: t.name, startErr: null, confirm: false }); render(); } },
          t.title, t.unavailable ? h('span', { class: 'small muted' }, ' · unavailable') : null)))));
    return h('div', { class: 'stack' },
      header('Lab', 'Every command-line workflow, run from here: make data with the solver, build datasets, train and evaluate your own models, compare recovery policies and write reports. Each tool runs the same convergelab command as a terminal would, and shows it with its output.'),
      h('div', { class: 'grid g-lab' }, h('div', { class: 'card' }, picker), h('div', { id: 'labform' }, labForm())),
      h('div', { id: 'labjob' }, labJobContent()),
      h('div', { class: 'grid g2' }, modelsInUseCard(), h('div', { id: 'labjobs' }, labJobsContent())));
  }

  // ---------------- about
  function vAbout() {
    const li = t => h('li', null, t);
    return h('div', { class: 'stack' }, header('About ConvergeLab', 'An open-source research tool for failing nonlinear finite-element runs with contact (CalculiX).'),
      h('div', { class: 'grid g2' },
        h('div', { class: 'card' }, h('h2', null, 'What it does'), h('ul', null,
          li('Checks an input deck before running: rules about the numerical settings and a learned failure-risk score.'),
          li('Reads the .sta/.cvg logs of a run, live or after the fact, and scores the risk that it ends without converging.'),
          li('Diagnoses a failed run: failure category, chance of recovery, and a ranking of numerical changes.'),
          li('Runs a budgeted recovery loop: one numerical change per attempt, each in a fresh run directory, verified before it counts.'),
          li('Runs every other workflow from the Lab: benchmarks, training datasets, your own models, held-out evaluation, policy comparison, reports and exports.'))),
        h('div', { class: 'card' }, h('h2', null, 'What it never does'), h('ul', null,
          li('Change the physics: friction, materials, loads, contact definitions, tolerances, stabilization, or static → dynamic.'),
          li('Overwrite your deck or an earlier run directory.'),
          li('Send anything off this computer: no telemetry, no external services, no web fonts or scripts.'),
          li('Start a solver without your explicit confirmation.')))),
      h('div', { class: 'card' }, h('h2', null, 'Limits of the evidence'), h('ul', null,
        li('The models were trained on synthetic contact-compression benchmarks (2D-extruded blocks and rings, hyperelastic and elastic materials) run with CalculiX 2.21. They have not seen your models.'),
        li('Scores are calibrated probabilities on that training distribution. Outside it they are rough indications; the app lists every input outside the training range.'),
        li('Some pre-flight drivers (penalty stiffness, number of materials) also identify the benchmark families, so part of the development accuracy may not transfer. The pre-registered held-out experiment measures this.'),
        li('If a learned model does not beat its simple baseline on the held-out test, the results page says so.'))));
  }

  const VIEWS = { overview: vOverview, check: vCheck, diagnose: vDiagnose, run: vRun, models: vModels, lab: vLab, about: vAbout };

  // ------------------------------------------------------------------ boot
  function route() {
    const m = location.hash.match(/^#\/([a-z]+)/);
    S.view = m && VIEWS[m[1]] ? m[1] : 'overview';
    render();
    if (S.view === 'run' && S.run.jobId) pollJob();
    if (S.view !== 'run') clearTimeout(jobTimer);
    if (S.view === 'lab' && S.lab.jobId) pollLab();
    if (S.view !== 'lab') clearTimeout(labTimer);
  }
  function initTheme() {
    const saved = localStorage.getItem('clTheme');
    const dark = saved ? saved === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
    const btn = $('#theme');
    const apply = t => {
      document.documentElement.dataset.theme = t;
      btn.textContent = t === 'dark' ? '☀' : '☾';
      btn.title = t === 'dark' ? 'Switch to the light theme' : 'Switch to the dark theme';
      btn.setAttribute('aria-label', btn.title);
    };
    apply(dark ? 'dark' : 'light');
    btn.addEventListener('click', () => {
      const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      apply(next);
      localStorage.setItem('clTheme', next);
    });
  }
  function boot() {
    initTheme();
    const m = location.hash.match(/^#token=([A-Za-z0-9_-]+)/);
    if (m) { sessionStorage.setItem('clToken', m[1]); history.replaceState(null, '', location.pathname + '#/overview'); }
    S.token = sessionStorage.getItem('clToken');
    if (!S.token) {
      main.replaceChildren(h('div', { class: 'card' }, h('h1', null, 'Open the link printed by "convergelab app"'),
        h('p', null, 'For safety, the page needs the one-time session link shown in the terminal where the app was started (it ends with #token=…).')));
      return;
    }
    let rt = null, lastW = window.innerWidth;
    window.addEventListener('resize', () => {
      clearTimeout(rt);
      rt = setTimeout(() => {  // only on a width change: a phone keyboard changes the height and must not reset inputs
        if (window.innerWidth === lastW) return;
        lastW = window.innerWidth;
        if (!S.preview && !(document.activeElement && document.activeElement.tagName === 'INPUT')) render();
      }, 200);
    });
    window.addEventListener('hashchange', route);
    route();
    // the held-out tags on the scores come with the status: redraw views that show them
    refreshStatus().then(() => { if (S.view === 'overview' || S.view === 'run' || S.view === 'lab' || (S.view === 'check' && S.check.res) || (S.view === 'diagnose' && S.diag.res)) render(); });
  }
  boot();
})();
