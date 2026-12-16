// Writes .generated/og.html from public/data/summary.json. Render it to public/og.png with any
// headless Chrome at 1200x630 (run locally; the PNG is committed so CI needs no browser).
import { readFileSync, writeFileSync } from 'node:fs';
const { values: v } = JSON.parse(readFileSync('public/data/summary.json', 'utf8'));
const font = (p) => new URL(`../node_modules/${p}`, import.meta.url).href;
writeFileSync(
  '.generated/og.html',
  `<!doctype html><meta charset="utf-8"><style>
@font-face{font-family:D;src:url(${font('@fontsource-variable/red-hat-display/files/red-hat-display-latin-wght-normal.woff2')});font-weight:300 900}
@font-face{font-family:M;src:url(${font('@fontsource-variable/red-hat-mono/files/red-hat-mono-latin-wght-normal.woff2')});font-weight:300 700}
html,body{margin:0;width:1200px;height:630px;background:#0F1720;color:#D9E1EA;font-family:D}
.w{padding:64px 72px;box-sizing:border-box;height:630px;display:flex;flex-direction:column}
.b{display:flex;align-items:center;gap:12px;font-weight:700;font-size:30px}
svg{width:34px;height:34px;fill:none;stroke:#F5C518;stroke-width:2.4;stroke-linecap:round;stroke-linejoin:round}
h1{font-size:84px;line-height:1;letter-spacing:-0.03em;margin:40px 0 0;font-weight:800;max-width:17ch}
h1 b{color:#F85149}
.t{margin-top:auto;border-top:3px solid #F5C518;padding-top:22px;font-family:M;font-size:23px;display:flex;gap:40px;white-space:nowrap}
.t span b{color:#3FB950}.t span.k b{color:#F85149}</style>
<div class="w"><div class="b"><svg viewBox="0 0 24 24"><path d="M2 12h6l2-6 4 12 2-6h6"/></svg>longhaul</div>
<h1>Killed <b>${v.kills}</b> times mid&#8209;step. Not one write landed twice.</h1>
<div class="t"><span>with op log: <b>${v.oplogDup}</b> wrote twice</span><span class="k">without: <b>${v.naiveDup}</b></span><span>pass^3: ${v.passkAll}, every config</span></div></div>`,
);
console.log('wrote .generated/og.html');
