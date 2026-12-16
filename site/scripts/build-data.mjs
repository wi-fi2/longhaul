// Reads the committed results/ files and writes the trimmed JSON the page is built from.
// Every number on the page comes from here: the HTML gets {{key}} placeholders filled at build
// time (vite.config.ts), and the interactives load public/data/*.json. A missing source fails the build.
import { execSync } from 'node:child_process';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const site = resolve(here, '..');
const repo = resolve(site, '..');
const out = join(site, 'public', 'data');
mkdirSync(out, { recursive: true });

function need(rel) {
  const p = join(repo, rel);
  if (!existsSync(p)) throw new Error(`build-data: missing source file ${rel}`);
  return p;
}
const json = (rel) => JSON.parse(readFileSync(need(rel), 'utf8'));
const jsonl = (rel) =>
  readFileSync(need(rel), 'utf8')
    .split('\n')
    .filter((l) => l.trim())
    .map((l) => JSON.parse(l));
function check(cond, msg) {
  if (!cond) throw new Error(`build-data: ${msg}`);
}

const sha = process.env.GITHUB_SHA || execSync('git rev-parse HEAD', { cwd: repo }).toString().trim();
const shortSha = sha.slice(0, 7);
const blob = (rel) => `https://github.com/wi-fi2/longhaul/blob/${sha}/${rel}`;

// ---------- formatting (never rounds into a different claim: same precision as the README) ----------
const int = (n) => Math.round(n).toLocaleString('en-US');
const pct = (x, d = 1) => `${(x * 100).toFixed(d)}%`;
const signed = (n) => (n > 0 ? `+${int(n)}` : n < 0 ? `−${int(-n)}` : '0');
const pts = (x) => `${x >= 0 ? '+' : '−'}${Math.abs(x * 100).toFixed(1)}`;

// ---------- crash studies ----------
const crash = json('results/crash_analysis.json');
const R = crash['crash_scripted_random.jsonl'];
const E = crash['crash_scripted_exhaustive.jsonl'];
const L = crash['crash_llm.jsonl'];
check(R && E && L, 'crash_analysis.json lacks a study');
const randRows = jsonl('results/crash_scripted_random.jsonl');
const exhRows = jsonl('results/crash_scripted_exhaustive.jsonl');
const llmRows = jsonl('results/crash_llm.jsonl');
const randMan = jsonl('results/crash_scripted_random.manifest.jsonl')[0];
const exhMan = jsonl('results/crash_scripted_exhaustive.manifest.jsonl')[0];

const POINTS = ['after_llm', 'after_intent', 'after_effect', 'after_receipt', 'after_checkpoint'];
check(
  POINTS.every((p) => p in E.naive.duplicates_by_point) && Object.keys(E.naive.duplicates_by_point).length === 5,
  'crash points changed',
);
const ofParse = (s) => s.split(' of ').map(Number);
const byPoint = POINTS.map((p) => {
  const [rd, rn] = ofParse(R.naive.duplicates_by_point[p]);
  const [ed, en] = ofParse(E.naive.duplicates_by_point[p]);
  const [ro] = ofParse(R.oplog.duplicates_by_point[p]);
  const [eo, eon] = ofParse(E.oplog.duplicates_by_point[p]);
  check(rn + en === ofParse(R.oplog.duplicates_by_point[p])[1] + eon, `point ${p} counts differ by mode`);
  return { point: p, crashes: rn + en, naiveDup: rd + ed, oplogDup: ro + eo };
});

const kills = R.oplog.episodes + E.oplog.episodes;
const killsNaive = R.naive.episodes + E.naive.episodes;
check(kills === killsNaive, 'oplog and naive studies differ in size');
const oplogDup = R.oplog.episodes_with_duplicate_write + E.oplog.episodes_with_duplicate_write;
const naiveDup = R.naive.episodes_with_duplicate_write + E.naive.episodes_with_duplicate_write;
const changelogDup = (R.naive.duplicated_files['CHANGELOG.md'] || 0) + (E.naive.duplicated_files['CHANGELOG.md'] || 0);
const codeDup = Object.entries({ ...R.naive.duplicated_files })
  .concat(Object.entries(E.naive.duplicated_files))
  .filter(([f]) => f !== 'CHANGELOG.md')
  .reduce((a, [, n]) => a + n, 0);
check(changelogDup + codeDup === naiveDup, 'duplicate split does not add up');
// cross-check the analysis against the raw records
check(randRows.filter((r) => r.oplog).length === R.oplog.episodes, 'random oplog row count');
check(exhRows.filter((r) => !r.oplog && r.duplicated_writes > 0).length === E.naive.episodes_with_duplicate_write, 'exhaustive dup rows');

const randTasks = randMan.run.tasks.length ?? randMan.run.tasks;
const crashSummary = {
  kills,
  points: POINTS.length,
  oplogDup,
  naiveDup,
  changelogDup,
  codeDup,
  randTasks: new Set(randRows.map((r) => r.task)).size,
  randCrashes: randMan.run.crashes,
  exhTasks: new Set(exhRows.map((r) => r.task)).size,
  rand: { episodes: R.oplog.episodes, oplogCompleted: R.oplog.completed, naiveCompleted: R.naive.completed, oplogDup: R.oplog.episodes_with_duplicate_write, naiveDup: R.naive.episodes_with_duplicate_write, naiveChangelog: R.naive.duplicated_files['CHANGELOG.md'] || 0, oplogTokens: R.oplog.tokens_respent, naiveTokens: R.naive.tokens_respent },
  exh: { episodes: E.oplog.episodes, oplogCompleted: E.oplog.completed, naiveCompleted: E.naive.completed, oplogDup: E.oplog.episodes_with_duplicate_write, naiveDup: E.naive.episodes_with_duplicate_write, naiveChangelog: E.naive.duplicated_files['CHANGELOG.md'] || 0, oplogTokens: E.oplog.tokens_respent, naiveTokens: E.naive.tokens_respent },
  llm: { episodes: L.oplog.episodes, oplogCompleted: L.oplog.completed, naiveCompleted: L.naive.completed, oplogTokens: L.oplog.tokens_respent, naiveTokens: L.naive.tokens_respent },
  byPoint,
};
void randTasks;

// trimmed per-crash records for the explorer
const trim = (study) => (r) => ({
  s: study,
  t: r.task,
  o: r.oplog ? 1 : 0,
  p: POINTS.indexOf(r.point),
  st: r.step,
  dup: r.duplicated_paths ?? [],
  cl: r.changelog_duplicates,
  ce: r.changelog_entries,
  tok: r.tokens_respent,
  res: r.resumes,
  done: r.completed ? 1 : 0,
  pass: r.passed ? 1 : 0,
  rep: r.replicate ?? 0,
});
const crashRecords = [...randRows.map(trim('random')), ...exhRows.map(trim('exhaustive'))];
check(crashRecords.every((r) => r.p >= 0), 'unknown crash point in records');
writeFileSync(
  join(out, 'crash.json'),
  JSON.stringify({ points: POINTS, analysis: { random: R, exhaustive: E }, records: crashRecords }),
);

// ---------- the study ----------
const study = jsonl('results/study.jsonl');
const summary = json('results/study_summary.json');
const analysis = json('results/study_analysis.json');
const CONFIGS = ['bare', 'gates', 'handoff', 'full'];
const tasks = [...new Set(study.map((r) => r.task))].sort();
const K = summary.k;
check(study.length === summary.episodes && tasks.length === summary.tasks, 'study size differs from summary');
const configStats = CONFIGS.map((c) => {
  const rows = study.filter((r) => r.config === c);
  const passed = rows.filter((r) => r.passed).length;
  const all3 = tasks.filter((t) => rows.filter((r) => r.task === t && r.passed).length === K).length;
  const s = summary.configs[c];
  check(Math.abs(passed / rows.length - s['pass@1'][0]) < 1e-9, `pass@1 mismatch for ${c}`);
  check(Math.abs(all3 / tasks.length - s['pass^k'][0]) < 1e-9, `pass^k mismatch for ${c}`);
  return {
    config: c,
    episodes: rows.length,
    passed,
    pass1: s['pass@1'],
    passk: s['pass^k'],
    all3,
    tokens: s.tokens_mean,
    turns: s.turns_mean,
    gateFired: rows.filter((r) => r.gate_rejections > 0).length,
    interrupts: rows.reduce((a, r) => a + r.interrupts, 0),
  };
});
const fullBare = summary.paired.find((p) => p.config === 'full' && p.baseline === 'bare');
const costFullBare = analysis.paired_costs.find((p) => p.config === 'full' && p.baseline === 'bare');
const costFullHandoff = analysis.paired_costs.find((p) => p.config === 'full' && p.baseline === 'handoff');
const aa = analysis.same_condition.full_vs_handoff;
const stopsAtLimit = analysis.failure_modes.stopped_at_turn_limit;
const budgetStops = study.filter((r) => !['turn_limit', 'finished'].includes(r.status)).length;
const deletes = study.reduce((a, r) => a + r.interrupts, 0);

writeFileSync(
  join(out, 'study.json'),
  JSON.stringify({
    k: K,
    tasks,
    configs: CONFIGS,
    episodes: study.map((r) => ({ t: r.task, c: r.config, n: r.trial, p: r.passed ? 1 : 0, s: r.status, turns: r.turns, tok: r.input_tokens + r.output_tokens, g: r.gate_rejections, d: r.score_detail })),
    stats: configStats,
  }),
);

// ---------- values injected into the HTML ----------
const bare = configStats[0];
const full = configStats[3];
const v = {
  sha,
  shortSha,
  // crash
  kills: int(kills),
  points: String(POINTS.length),
  oplogDup: int(oplogDup),
  naiveDup: int(naiveDup),
  changelogDup: int(changelogDup),
  codeDup: int(codeDup),
  randTasks: int(crashSummary.randTasks),
  randCrashes: int(crashSummary.randCrashes),
  randEpisodes: int(R.oplog.episodes),
  exhTasks: int(crashSummary.exhTasks),
  exhEpisodes: int(E.oplog.episodes),
  randOplogDone: `${R.oplog.completed}/${R.oplog.episodes}`,
  randNaiveDone: `${R.naive.completed}/${R.naive.episodes}`,
  exhOplogDone: `${E.oplog.completed}/${E.oplog.episodes}`,
  exhNaiveDone: `${E.naive.completed}/${E.naive.episodes}`,
  randOplogDup: int(R.oplog.episodes_with_duplicate_write),
  randNaiveDup: int(R.naive.episodes_with_duplicate_write),
  randNaiveCl: int(R.naive.duplicated_files['CHANGELOG.md'] || 0),
  randNaiveCode: int(R.naive.episodes_with_duplicate_write - (R.naive.duplicated_files['CHANGELOG.md'] || 0)),
  exhOplogDup: int(E.oplog.episodes_with_duplicate_write),
  exhNaiveDup: int(E.naive.episodes_with_duplicate_write),
  randOplogTok: int(R.oplog.tokens_respent),
  randNaiveTok: int(R.naive.tokens_respent),
  exhOplogTok: int(E.oplog.tokens_respent),
  exhNaiveTok: int(E.naive.tokens_respent),
  llmEpisodes: int(L.oplog.episodes),
  llmOplogDone: `${L.oplog.completed}/${L.oplog.episodes}`,
  llmNaiveDone: `${L.naive.completed}/${L.naive.episodes}`,
  llmOplogTok: int(L.oplog.tokens_respent),
  llmNaiveTok: int(L.naive.tokens_respent),
  // study
  nTasks: int(tasks.length),
  k: String(K),
  nEpisodes: int(study.length),
  nConfigs: String(CONFIGS.length),
  passkAll: `${bare.all3} of ${tasks.length}`,
  passkPct: pct(bare.passk[0]),
  passkLo: (bare.passk[1] * 100).toFixed(1),
  passkHi: (bare.passk[2] * 100).toFixed(1),
  pass1Bare: pct(bare.pass1[0]),
  pass1Full: pct(full.pass1[0]),
  dPass1: pts(fullBare['d_pass@1'][0]),
  dPass1Lo: pts(fullBare['d_pass@1'][1]),
  dPass1Hi: pts(fullBare['d_pass@1'][2]),
  tasksUp: String(fullBare['d_pass@1_tasks_up']),
  tasksDown: String(fullBare['d_pass@1_tasks_down']),
  signP: String(fullBare['d_pass@1_sign_p']),
  mcnemarP: String(fullBare.mcnemar_p),
  minTasks: String(summary.min_detectable_tasks),
  dTok: signed(costFullBare.tokens[0]),
  dTokLo: signed(costFullBare.tokens[1]),
  dTokHi: signed(costFullBare.tokens[2]),
  dTokAbs: int(-costFullBare.tokens[0]),
  llmTasks: String(new Set(llmRows.map((r) => r.task)).size),
  llmCrashes: String(L.oplog.episodes / new Set(llmRows.map((r) => r.task)).size),
  dTokPct: `${((costFullBare.tokens[0] / bare.tokens) * 100).toFixed(1).replace('-', '−')}%`,
  aaTok: signed(costFullHandoff.tokens[0]),
  aaTokLo: signed(costFullHandoff.tokens[1]),
  aaTokHi: signed(costFullHandoff.tokens[2]),
  aaPairs: String(aa.pairs),
  aaChanges: String(aa.outcome_changes),
  aaDeletes: String(aa.deletes_requested),
  stopsAtLimit: int(stopsAtLimit),
  budgetStops: int(budgetStops),
  deletes: int(deletes),
  gateMin: String(Math.min(...configStats.slice(1).map((c) => c.gateFired))),
  gateMax: String(Math.max(...configStats.slice(1).map((c) => c.gateFired))),
  bareGatesFired: String(configStats[1].gateFired),
  hours: String(analysis.time.summed_episode_hours),
  repliesIdentical: String(analysis.divergence_bare_vs_gates.replies_identical),
  repliesDiffer: String(analysis.divergence_bare_vs_gates.replies_differ),
  divPairs: String(analysis.divergence_bare_vs_gates.pairs),
  divOutcome: String(analysis.divergence_bare_vs_gates.outcome_changes),
};
for (const c of configStats) {
  v[`p1_${c.config}`] = pct(c.pass1[0]);
  v[`p1lo_${c.config}`] = pct(c.pass1[1]);
  v[`p1hi_${c.config}`] = pct(c.pass1[2]);
  v[`pk_${c.config}`] = pct(c.passk[0]);
  v[`tok_${c.config}`] = int(c.tokens);
  v[`turns_${c.config}`] = c.turns.toFixed(1);
}
const src = {
  crash_analysis: blob('results/crash_analysis.json'),
  crash_random: blob('results/crash_scripted_random.jsonl'),
  crash_exhaustive: blob('results/crash_scripted_exhaustive.jsonl'),
  crash_llm: blob('results/crash_llm.jsonl'),
  study: blob('results/study.jsonl'),
  study_summary: blob('results/study_summary.json'),
  study_analysis: blob('results/study_analysis.json'),
  readme: blob('README.md'),
  study_doc: blob('docs/study.md'),
  effects: blob('src/longhaul/effects.py'),
  tools: blob('src/longhaul/tools.py'),
  checkpoint: blob('src/longhaul/checkpoint.py'),
  graph: blob('src/longhaul/graph.py'),
  results_tree: `https://github.com/wi-fi2/longhaul/tree/${sha}/results`,
};
for (const [k, u] of Object.entries(src)) v[`src_${k}`] = u;

// ---------- build-time SVG fragments (charts readable with no JavaScript) ----------
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;');

function pass1Chart() {
  const W = 440, rowH = 46, top = 30, left = 78, right = 22, H = top + rowH * CONFIGS.length + 34;
  const x = (f) => left + f * (W - left - right);
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-labelledby="p1t p1d" class="chart"><title id="p1t">pass@1 by harness configuration, with 95% intervals</title><desc id="p1d">${configStats.map((c) => `${c.config}: ${pct(c.pass1[0])} [${pct(c.pass1[1])}, ${pct(c.pass1[2])}]`).join('; ')}</desc>`;
  for (const t of ticks) s += `<line x1="${x(t)}" x2="${x(t)}" y1="${top - 8}" y2="${H - 30}" class="grid"/><text x="${x(t)}" y="${H - 12}" class="tick" text-anchor="middle">${t * 100}%</text>`;
  configStats.forEach((c, i) => {
    const y = top + i * rowH + rowH / 2;
    s += `<text x="${left - 14}" y="${y + 5}" text-anchor="end" class="lab">${c.config}</text>`;
    s += `<line x1="${x(c.pass1[1])}" x2="${x(c.pass1[2])}" y1="${y}" y2="${y}" class="ci"/>`;
    s += `<line x1="${x(c.pass1[1])}" x2="${x(c.pass1[1])}" y1="${y - 7}" y2="${y + 7}" class="ci"/><line x1="${x(c.pass1[2])}" x2="${x(c.pass1[2])}" y1="${y - 7}" y2="${y + 7}" class="ci"/>`;
    s += `<rect x="${x(c.pass1[0]) - 6}" y="${y - 6}" width="12" height="12" class="pt" transform="rotate(45 ${x(c.pass1[0])} ${y})"/>`;
    s += `<text x="${x(c.pass1[0])}" y="${y - 13}" text-anchor="middle" class="val">${pct(c.pass1[0])}</text>`;
  });
  return s + '</svg>';
}

function tokenChart() {
  const W = 440, rowH = 40, top = 14, left = 78, right = 64, H = top + rowH * CONFIGS.length + 30;
  const max = 30000;
  const x = (n) => left + (n / max) * (W - left - right);
  let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-labelledby="tkt tkd" class="chart"><title id="tkt">Mean tokens per episode by configuration</title><desc id="tkd">${configStats.map((c) => `${c.config}: ${int(c.tokens)}`).join('; ')}</desc>`;
  for (const t of [0, 10000, 20000, 30000]) s += `<line x1="${x(t)}" x2="${x(t)}" y1="${top - 4}" y2="${H - 26}" class="grid"/><text x="${x(t)}" y="${H - 8}" class="tick" text-anchor="middle">${t / 1000}k</text>`;
  configStats.forEach((c, i) => {
    const y = top + i * rowH;
    s += `<text x="${left - 14}" y="${y + 21}" text-anchor="end" class="lab">${c.config}</text>`;
    s += `<rect x="${left}" y="${y + 6}" width="${x(c.tokens) - left}" height="22" class="bar"/>`;
    s += `<text x="${x(c.tokens) + 8}" y="${y + 22}" class="val">${int(c.tokens)}</text>`;
  });
  return s + '</svg>';
}

function heroStrip() {
  // one step of an agent run, as the recorder sees it; counts from crash_analysis.json
  const labels = {
    after_llm: ['model reply', 'arrives'],
    after_intent: ['intent', 'committed'],
    after_effect: ['write', 'applied'],
    after_receipt: ['receipt', 'committed'],
    after_checkpoint: ['checkpoint', 'committed'],
  };
  return byPoint
    .map((b, i) => {
      const [a, c] = labels[b.point];
      const hit = b.naiveDup > 0;
      return `<li class="station${hit ? ' hit' : ''}">
  <svg class="tick" viewBox="0 0 40 40" aria-hidden="true"><line x1="20" y1="0" x2="20" y2="40"/>${hit ? '<path d="M12 8 L28 32 M28 8 L12 32"/>' : '<circle cx="20" cy="20" r="5"/>'}</svg>
  <p class="st-name"><span class="st-i">${i + 1}</span> ${a} <span class="nb">${c}</span></p>
  <p class="st-kills"><span class="mono">${int(b.crashes)}</span> kills here</p>
  <dl class="st-read">
    <div class="ok"><dt>with op log</dt><dd><span class="mono">${int(b.oplogDup)}</span> wrote twice</dd></div>
    <div class="${hit ? 'bad' : 'ok'}"><dt>without</dt><dd><span class="mono">${int(b.naiveDup)}</span> wrote twice</dd></div>
  </dl>
</li>`;
    })
    .join('\n');
}

function crashTable() {
  return byPoint
    .map((b) => `<tr><th scope="row"><code>${b.point}</code></th><td>${int(b.crashes)}</td><td>${int(b.oplogDup)}</td><td>${int(b.naiveDup)}</td></tr>`)
    .join('');
}

function studyTable() {
  return configStats
    .map(
      (c) =>
        `<tr><th scope="row"><code>${c.config}</code></th><td>${pct(c.passk[0])} <span class="ci-t">[${(c.passk[1] * 100).toFixed(1)}, ${(c.passk[2] * 100).toFixed(1)}]</span></td><td>${pct(c.pass1[0])} <span class="ci-t">[${(c.pass1[1] * 100).toFixed(1)}, ${(c.pass1[2] * 100).toFixed(1)}]</span></td><td>${int(c.tokens)}</td><td>${c.turns.toFixed(1)}</td><td>${c.gateFired}</td></tr>`,
    )
    .join('');
}

const fragments = {
  heroStrip: heroStrip(),
  crashTable: crashTable(),
  pass1Chart: pass1Chart(),
  tokenChart: tokenChart(),
  studyTable: studyTable(),
};

writeFileSync(join(out, 'summary.json'), JSON.stringify({ values: v, crash: crashSummary }, null, 1));
mkdirSync(join(site, '.generated'), { recursive: true });
writeFileSync(join(site, '.generated', 'fragments.json'), JSON.stringify(fragments));
console.log(`build-data: ${crashRecords.length} crash records, ${study.length} episodes, results @ ${shortSha}`);
void esc;
