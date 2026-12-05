// Renders docs/images/demo.gif from the recorded command outputs in docs/demo/outputs/.
// The outputs are real (see docs/demo/README.md); this script only animates them.
// Needs Node.js with Playwright (Chromium) and ffmpeg.  Usage: node docs/demo/make_demo_gif.js
const { chromium } = require('playwright');
const { execFileSync } = require('child_process');
const fs = require('fs');
const os = require('os');
const path = require('path');

const DIR = __dirname;
const GIF = path.join(DIR, '..', 'images', 'demo.gif');
const FR = fs.mkdtempSync(path.join(os.tmpdir(), 'convergelab-demo-'));
const rd = (f) => fs.readFileSync(path.join(DIR, 'outputs', f), 'utf8').replace(/\s+$/, '');

const screens = [
  [
    { cmd: '# a real CalculiX 2.21 run (2D ring crush) that stopped at 78 % of its load', out: null },
    { cmd: 'convergelab analyze failed_run | head -n 9', out: rd('1.txt') },
    { cmd: 'convergelab recommend failed_run --deck model.inp | head -n 6', out: rd('2.txt') },
  ],
  [
    { cmd: 'convergelab preview model.inp --action inc_conservative', out: rd('3.txt'), diff: true },
    { cmd: 'convergelab recover model.inp --baseline-run failed_run --verification-context verification_context.json --execute', out: rd('4.txt'), wait: 1.9 },
    { cmd: 'ls convergelab_runs', out: rd('5.txt') },
  ],
];

const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
function hl(line, diff) {
  let s = esc(line);
  if (diff && /^\+[^+]/.test(line)) return `<span class="add">${s}</span>`;
  if (diff && /^-[^-]/.test(line)) return `<span class="del">${s}</span>`;
  if (diff && (/^@@/.test(line) || /^(---|\+\+\+) /.test(line))) return `<span class="meta">${s}</span>`;
  if (/^# /.test(line)) return `<span class="dim">${s}</span>`;
  s = s.replace(/(\*ERROR:[^<]*)/, '<span class="err">$1</span>')
    .replace(/(nonlinear_solver_failure)/g, '<span class="warn">$1</span>')
    .replace(/(PROPOSED ACTION:)/g, '<span class="key">$1</span>')
    .replace(/(recovered_verified|verification_passed|verified solution)/g, '<span class="ok">$1</span>')
    .replace(/(inc_conservative)(?![\w])/g, '<span class="act">$1</span>')
    .replace(/^(\s*)(what changes|why ranked|support)(\s*:)/, '$1<span class="lbl">$2</span>$3');
  return s;
}
const prompt = '<span class="pr">demo</span> <span class="pd">$</span> ';
function cmdHtml(cmd, n, cursor) {
  const t = esc(cmd.slice(0, n)).split(' ').map((w) => `<span class="nw">${w}</span>`).join(' ');
  const cls = cmd.startsWith('#') ? 'cm' : 'cmd';
  return prompt + `<span class="${cls}">${t}</span>` + (cursor ? '<span class="cur"> </span>' : '');
}

const html = `<!DOCTYPE html><html><head><meta charset="utf-8"><style>
html,body{margin:0;background:#0d1117}
#win{width:960px;background:#0f141b;border:1px solid #30363d;overflow:hidden;
  font-family:'JetBrains Mono',monospace;margin:0}
#bar{height:34px;background:#161b22;border-bottom:1px solid #30363d;display:flex;align-items:center;padding:0 14px;gap:8px}
.dot{width:12px;height:12px;border-radius:50%}
#title{flex:1;text-align:center;color:#8b949e;font:13px system-ui,sans-serif;margin-right:52px}
#scr{height:500px;overflow:hidden;padding:14px 18px;box-sizing:border-box}
#txt{white-space:pre-wrap;word-break:normal;overflow-wrap:anywhere;font-size:13.5px;line-height:1.5;color:#c9d1d9;margin:0}
.pr{color:#79c0ff}.pd{color:#7ee787}.cmd{color:#f0f6fc;font-weight:600}.cm{color:#8b949e;font-style:italic}
.cur{background:#c9d1d9}.add{color:#7ee787}.del{color:#ff7b72}.meta{color:#79c0ff}.dim{color:#8b949e}
.err{color:#ff7b72}.warn{color:#f2cc60}.key{color:#79c0ff;font-weight:700}.ok{color:#7ee787;font-weight:700}
.act{color:#d2a8ff}.nw{white-space:nowrap}.lbl{color:#8b949e}
</style></head><body><div id="win"><div id="bar">
<div class="dot" style="background:#ff5f57"></div><div class="dot" style="background:#febc2e"></div><div class="dot" style="background:#28c840"></div>
<div id="title">convergelab &mdash; recorded session, real CalculiX 2.21 runs</div></div>
<div id="scr"><pre id="txt"></pre></div></div></body></html>`;

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 960, height: 600 }, deviceScaleFactor: 2 });
  await page.setContent(html);
  await page.evaluate(() => document.fonts.ready);
  const win = await page.$('#win');
  const frames = []; // [file, seconds]
  let k = 0;
  async function snap(body, secs) {
    await page.evaluate((b) => {
      const t = document.getElementById('txt'); t.innerHTML = b;
      const s = document.getElementById('scr'); s.scrollTop = s.scrollHeight;
    }, body);
    const f = path.join(FR, `f${String(k++).padStart(4, '0')}.png`);
    await win.screenshot({ path: f });
    frames.push([f, secs]);
  }
  for (const scr of screens) {
    let done = '';
    for (const { cmd, out, diff, wait } of scr) {
      await snap(done + cmdHtml(cmd, 0, true), 0.6);
      const step = cmd.length > 60 ? 3 : 2;
      for (let n = step; n < cmd.length; n += step) await snap(done + cmdHtml(cmd, n, true), 0.04);
      await snap(done + cmdHtml(cmd, cmd.length, true), 0.45);
      done += cmdHtml(cmd, cmd.length, false) + '\n';
      if (out !== null) {
        if (wait) await snap(done, wait);
        done += out.split('\n').map((l) => hl(l, diff)).join('\n') + '\n';
        const lines = out.split('\n').length;
        await snap(done + prompt + '<span class="cur"> </span>', Math.min(4.5, 1.6 + 0.22 * lines));
      }
    }
    await snap(done + prompt + '<span class="cur"> </span>', 1.6);
  }
  await browser.close();
  let list = '';
  for (const [f, secs] of frames) list += `file '${f}'\nduration ${secs}\n`;
  list += `file '${frames[frames.length - 1][0]}'\n`;
  const lst = path.join(FR, 'frames.txt'), pal = path.join(FR, 'palette.png');
  fs.writeFileSync(lst, list);
  const ff = (...a) => execFileSync('ffmpeg', ['-loglevel', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', lst, ...a]);
  ff('-vf', 'palettegen=max_colors=128:stats_mode=diff', pal);
  ff('-i', pal, '-lavfi', 'paletteuse=dither=none:diff_mode=rectangle', '-gifflags', '+transdiff', '-loop', '0', GIF);
  fs.rmSync(FR, { recursive: true, force: true });
  console.log(`${GIF}: ${frames.length} frames, ${frames.reduce((a, b) => a + b[1], 0).toFixed(1)} s`);
})();
