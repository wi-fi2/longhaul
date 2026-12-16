// Crash-point explorer: pick a study, task, crash point and step; see the same kill with and
// without the operation log. The outcome fields are the recorded values from results/*.jsonl.
// The step-by-step sequence is re-enacted from the five named crash points.

interface Rec {
  s: 'random' | 'exhaustive';
  t: string;
  o: 0 | 1;
  p: number;
  st: number;
  dup: string[];
  cl: number;
  ce: number;
  tok: number;
  res: number;
  done: 0 | 1;
  pass: 0 | 1;
  rep: number;
}
interface CrashData {
  points: string[];
  records: Rec[];
}

const NAMES = ['after a model reply', 'after a write intent', 'after the write', 'after its receipt', 'after the checkpoint'];
const SHORT = ['reply', 'intent', 'write', 'receipt', 'checkpoint'];

const el = (tag: string, attrs: Record<string, string> = {}, html = '') => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (html) e.innerHTML = html;
  return e;
};
const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');
const n = (x: number) => x.toLocaleString('en-US');
const badge = (cls: string, text: string) => `<span class="badge ${cls}">${text}</span>`;

export async function mount(root: HTMLElement) {
  const res = await fetch(`${import.meta.env.BASE_URL}data/crash.json`);
  if (!res.ok) throw new Error(`crash.json: HTTP ${res.status}`);
  const data = (await res.json()) as CrashData;
  const recs = data.records;
  const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  const tasksOf = (s: string) => [...new Set(recs.filter((r) => r.s === s).map((r) => r.t))].sort();
  const state = { s: 'exhaustive' as Rec['s'], t: tasksOf('exhaustive')[0], p: 2, st: 0, rep: -1 };

  root.innerHTML = '';
  const controls = el('div', { class: 'controls' });
  controls.innerHTML = `
    <label>Study<select id="cx-s">
      <option value="exhaustive">Exhaustive: every point at every step</option>
      <option value="random">Random: 4 kills per task</option>
    </select></label>
    <label>Task<select id="cx-t"></select></label>
    <label>Crash point<select id="cx-p">${data.points.map((p, i) => `<option value="${i}">${i + 1}. ${NAMES[i]}</option>`).join('')}</select></label>
    <label>Step<select id="cx-st"></select></label>
    <label id="cx-rep-l" hidden>Kill<select id="cx-rep"></select></label>`;
  root.append(controls);

  const mapWrap = el('div', { class: 'map-wrap' });
  root.append(mapWrap);
  root.append(
    el('p', { class: 'legend' }, `<span><span class="x">×</span> the run without the op log wrote twice here</span><span>● a recorded kill</span><span>Empty: no kill recorded at that point and step</span>`),
  );
  const lanes = el('div', { class: 'lanes' });
  root.append(lanes);
  const live = el('p', { class: 'readout', 'aria-live': 'polite' });
  root.append(live);
  root.append(
    el('p', { class: 'reenact' }, 'Re-enacted: each record stores where the kill landed and what the resumed run ended with, not an event log. The sequence follows the five named crash points; every value under it is recorded.'),
  );

  const $ = <T extends HTMLElement>(id: string) => root.querySelector<T>(`#${id}`)!;
  const sSel = $('cx-s') as HTMLSelectElement;
  const tSel = $('cx-t') as HTMLSelectElement;
  const pSel = $('cx-p') as HTMLSelectElement;
  const stSel = $('cx-st') as HTMLSelectElement;
  const repSel = $('cx-rep') as HTMLSelectElement;
  const repLab = $('cx-rep-l');

  const inTask = () => recs.filter((r) => r.s === state.s && r.t === state.t);
  const steps = () => [...new Set(inTask().map((r) => r.st))].sort((a, b) => a - b);

  function fillTasks() {
    tSel.innerHTML = tasksOf(state.s).map((t) => `<option>${t}</option>`).join('');
    tSel.value = state.t;
  }
  function fixSelection() {
    const here = inTask();
    if (!here.some((r) => r.p === state.p && r.st === state.st)) {
      // keep the point if possible, else take the first recorded kill
      const samePoint = here.filter((r) => r.p === state.p).sort((a, b) => a.st - b.st);
      const pick = samePoint[0] ?? here.sort((a, b) => a.p - b.p || a.st - b.st)[0];
      state.p = pick.p;
      state.st = pick.st;
    }
    const reps = [...new Set(here.filter((r) => r.p === state.p && r.st === state.st).map((r) => r.rep))];
    if (!reps.includes(state.rep)) state.rep = reps[0];
  }

  function renderMap() {
    const here = inTask();
    const st = steps();
    const cells = new Map<string, Rec[]>();
    for (const r of here) {
      const k = `${r.p}:${r.st}`;
      if (!cells.has(k)) cells.set(k, []);
      cells.get(k)!.push(r);
    }
    let h = `<table class="map" role="grid" aria-label="Crash map for task ${esc(state.t)}: crash points by step"><thead><tr><th scope="col"><span class="sr-only">point</span></th>${st.map((s) => `<th scope="col">${s}</th>`).join('')}</tr></thead><tbody>`;
    data.points.forEach((_, p) => {
      h += `<tr><th scope="row">${p + 1} ${SHORT[p]}</th>`;
      for (const s of st) {
        const rs = cells.get(`${p}:${s}`);
        if (!rs) {
          h += '<td><button class="none" tabindex="-1" aria-hidden="true" disabled></button></td>';
          continue;
        }
        const dup = rs.some((r) => !r.o && r.dup.length > 0);
        const sel = p === state.p && s === state.st;
        const label = `Step ${s}, ${NAMES[p]}${dup ? ': the run without the op log wrote twice' : ''}`;
        h += `<td><button data-p="${p}" data-st="${s}" class="${dup ? 'dup' : ''}${sel ? ' sel' : ''}" tabindex="${sel ? 0 : -1}" aria-pressed="${sel}" aria-label="${label}">${dup ? '<span class="dot" aria-hidden="true">×</span>' : '<span class="dot" aria-hidden="true"></span>'}</button></td>`;
      }
      h += '</tr>';
    });
    mapWrap.innerHTML = h + '</tbody></table>';
  }

  function lane(r: Rec, withLog: boolean): string {
    const p = r.p;
    const steps: string[] = [`Step ${r.st} runs ${NAMES[p]}.`, `${badge('b-killed', 'KILLED')} <code>SIGKILL</code>. The process is gone.`];
    if (withLog) {
      if (p === 0) steps.push('Resumed from disk. The reply arrived but had no receipt yet, so the model is asked again.');
      if (p === 1) steps.push(`${badge('b-intent', 'INTENT')} found with no receipt, and the write never happened. The same plan is applied once.`);
      if (p === 2) steps.push(`${badge('b-intent', 'INTENT')} found with no receipt. The same plan is applied again: the file is already in its "after" state, so compare-and-swap does nothing. ${badge('b-noop', 'NO-OP')}`);
      if (p === 3) steps.push(`Receipt found. The recorded result is returned and the tool is not called. ${badge('b-noop', 'NO-OP')}`);
      if (p === 4) steps.push(`Resumed from the checkpoint at step ${r.st}. Nothing is repeated.`);
    } else {
      if (p === 0) steps.push('Resumed from the last checkpoint. The step runs again and the model is asked again.');
      if (p === 1) steps.push('Resumed from the last checkpoint. The write had not happened yet, so the re-run applies it once.');
      if (p === 2 || p === 3)
        steps.push(
          r.dup.length
            ? `Resumed from the last checkpoint, which predates the write. The step runs again and so does the write. ${badge('b-dup', 'DUPLICATE')}`
            : 'Resumed from the last checkpoint. The step runs again; this record shows no repeated write.',
        );
      if (p === 4) steps.push(`Resumed from the checkpoint at step ${r.st}. Nothing is repeated.`);
    }
    steps.push(r.done ? 'The run finishes.' : 'The run does not finish.');
    const dupText = r.dup.length ? r.dup.map((d) => `<code>${esc(d)}</code>`).join(', ') : 'none';
    return `<div class="lane${r.dup.length ? ' bad' : ''}">
      <h4>${withLog ? 'With the operation log' : 'Without it, same checkpoints'}</h4>
      <ol>${steps.map((s) => `<li>${s}</li>`).join('')}</ol>
      <dl>
        <dt>writes applied twice</dt><dd>${dupText}</dd>
        <dt>changelog entries</dt><dd>${n(r.ce)}, ${n(r.cl)} repeated</dd>
        <dt>tokens re-spent</dt><dd>${n(r.tok)}</dd>
        <dt>resumes</dt><dd>${n(r.res)}</dd>
        <dt>completed</dt><dd>${r.done ? 'yes' : 'no'}</dd>
        <dt>hidden tests</dt><dd>${r.pass ? 'pass' : 'fail'}</dd>
      </dl>
    </div>`;
  }

  function render(flash = false) {
    fixSelection();
    fillTasks();
    pSel.value = String(state.p);
    const st = [...new Set(inTask().filter((r) => r.p === state.p).map((r) => r.st))].sort((a, b) => a - b);
    stSel.innerHTML = st.map((s) => `<option value="${s}">${s}</option>`).join('');
    stSel.value = String(state.st);
    const reps = [...new Set(inTask().filter((r) => r.p === state.p && r.st === state.st).map((r) => r.rep))];
    repLab.hidden = reps.length < 2;
    repSel.innerHTML = reps.map((r, i) => `<option value="${r}">${i + 1} of ${reps.length}</option>`).join('');
    repSel.value = String(state.rep);
    renderMap();
    const pair = inTask().filter((r) => r.p === state.p && r.st === state.st && r.rep === state.rep);
    const withLog = pair.find((r) => r.o === 1)!;
    const without = pair.find((r) => r.o === 0)!;
    lanes.innerHTML = lane(withLog, true) + lane(without, false);
    live.textContent = `Task ${state.t}, step ${state.st}, killed ${NAMES[state.p]}. With the op log: ${withLog.dup.length ? 'wrote twice' : 'no write applied twice'}. Without: ${without.dup.length ? `wrote twice (${without.dup.join(', ')})` : 'no write applied twice'}.`;
    if (flash && !reduce) {
      lanes.querySelectorAll('.lane').forEach((l) => {
        l.classList.remove('flash');
        void (l as HTMLElement).offsetWidth;
        l.classList.add('flash');
      });
    }
  }

  sSel.addEventListener('change', () => {
    state.s = sSel.value as Rec['s'];
    state.t = tasksOf(state.s)[0];
    render(true);
  });
  tSel.addEventListener('change', () => {
    state.t = tSel.value;
    render(true);
  });
  pSel.addEventListener('change', () => {
    state.p = Number(pSel.value);
    render(true);
  });
  stSel.addEventListener('change', () => {
    state.st = Number(stSel.value);
    render(true);
  });
  repSel.addEventListener('change', () => {
    state.rep = Number(repSel.value);
    render(true);
  });
  mapWrap.addEventListener('click', (e) => {
    const b = (e.target as HTMLElement).closest<HTMLButtonElement>('button[data-p]');
    if (!b) return;
    state.p = Number(b.dataset.p);
    state.st = Number(b.dataset.st);
    render(true);
    mapWrap.querySelector<HTMLButtonElement>('button.sel')?.focus();
  });
  // roving focus over the crash map with arrow keys
  mapWrap.addEventListener('keydown', (e) => {
    const keys: Record<string, [number, number]> = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] };
    const d = keys[e.key];
    if (!d) return;
    e.preventDefault();
    const st = steps();
    let pi = state.p;
    let si = st.indexOf(state.st);
    const has = (p: number, s: number) => inTask().some((r) => r.p === p && r.st === st[s]);
    for (let i = 0; i < 64; i++) {
      pi += d[0];
      si += d[1];
      if (pi < 0 || pi > 4 || si < 0 || si >= st.length) return;
      if (has(pi, si)) break;
    }
    if (!has(pi, si)) return;
    state.p = pi;
    state.st = st[si];
    render(true);
    const sel = mapWrap.querySelector<HTMLButtonElement>('button.sel');
    sel?.focus();
    sel?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
  });

  // open on the most instructive case: a kill right after a write
  const firstDup = recs.find((r) => r.s === 'exhaustive' && !r.o && r.dup.length > 0);
  if (firstDup) {
    state.t = firstDup.t;
    state.p = firstDup.p;
    state.st = firstDup.st;
  }
  render();
}
