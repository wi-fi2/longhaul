// Episode matrix: 12 tasks × 3 trials × 4 configurations from results/study.jsonl.

interface Ep {
  t: string;
  c: string;
  n: number;
  p: 0 | 1;
  s: string;
  turns: number;
  tok: number;
  g: number;
  d: string;
}
interface Stat {
  config: string;
  episodes: number;
  passed: number;
  all3: number;
  pass1: number[];
}
interface StudyData {
  k: number;
  tasks: string[];
  configs: string[];
  episodes: Ep[];
  stats: Stat[];
}

const n = (x: number) => x.toLocaleString('en-US');
const pct = (x: number) => `${(x * 100).toFixed(1)}%`;
const esc = (s: string) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;');

export async function mount(root: HTMLElement) {
  const res = await fetch(`${import.meta.env.BASE_URL}data/study.json`);
  if (!res.ok) throw new Error(`study.json: HTTP ${res.status}`);
  const d = (await res.json()) as StudyData;
  const get = (t: string, c: string, i: number) => d.episodes.find((e) => e.t === t && e.c === c && e.n === i)!;
  const aaChanged = (t: string, i: number) => get(t, 'handoff', i).p !== get(t, 'full', i).p;
  const allPass = (t: string, c: string) => [0, 1, 2].slice(0, d.k).every((i) => get(t, c, i).p === 1);
  const nAA = d.tasks.reduce((a, t) => a + [...Array(d.k).keys()].filter((i) => aaChanged(t, i)).length, 0);

  root.innerHTML = `
    <div class="controls" role="group" aria-label="Highlight">
      <button type="button" data-hl="none" aria-pressed="true">No highlight</button>
      <button type="button" data-hl="aa" aria-pressed="false">A/A pairs that changed (${nAA})</button>
      <button type="button" data-hl="all3" aria-pressed="false">Tasks passed in all ${d.k} trials</button>
    </div>
    <div class="mx-wrap"></div>
    <p class="readout" aria-live="polite">Move over a dot, or focus the matrix and use the arrow keys.</p>
    <details><summary>Show the data as a table</summary><div class="table-wrap mx-table"></div></details>`;
  const wrap = root.querySelector<HTMLElement>('.mx-wrap')!;
  const live = root.querySelector<HTMLElement>('.readout')!;
  let hl = 'none';
  let focus = { r: 0, c: 0 };

  const cols: { c: string; i: number }[] = [];
  d.configs.forEach((c) => {
    for (let i = 0; i < d.k; i++) cols.push({ c, i });
  });

  function describe(e: Ep) {
    return `Task ${e.t}, ${e.c}, trial ${e.n + 1}: ${e.p ? 'passed' : 'failed'}; ${e.s === 'turn_limit' ? 'stopped at the turn limit' : 'the agent finished'} after ${e.turns} turns, ${n(e.tok)} tokens${e.g ? `, ${e.g} gate rejections` : ''}. Scorer: ${e.d}.`;
  }

  function render() {
    let h = `<table class="mx" role="grid" aria-label="Episode outcomes: tasks by configuration and trial"><thead><tr><th scope="col"><span class="sr-only">task</span></th>`;
    d.configs.forEach((c, ci) => {
      if (ci) h += '<th class="gap" aria-hidden="true"></th>';
      h += `<th scope="colgroup" colspan="${d.k}" class="cfg">${c}</th>`;
    });
    h += '</tr></thead><tbody>';
    d.tasks.forEach((t, r) => {
      h += `<tr><th scope="row">${esc(t)}</th>`;
      cols.forEach(({ c, i }, ci) => {
        if (ci && i === 0) h += '<td class="gap"></td>';
        const e = get(t, c, i);
        let cls = e.p ? 'pass' : 'fail';
        if (hl === 'aa') cls += (c === 'handoff' || c === 'full') && aaChanged(t, i) ? ' hl' : ' dim';
        if (hl === 'all3') cls += allPass(t, c) ? ' hl' : ' dim';
        const f = r === focus.r && ci === focus.c;
        h += `<td><button type="button" class="${cls}" data-r="${r}" data-c="${ci}" tabindex="${f ? 0 : -1}" aria-label="${esc(describe(e))}"><span class="dotc" aria-hidden="true">${e.p ? '✓' : ''}</span></button></td>`;
      });
      h += '</tr>';
    });
    h += `</tbody><tfoot><tr><th scope="row">pass@1</th>`;
    d.stats.forEach((s, ci) => {
      if (ci) h += '<td class="gap"></td>';
      h += `<td colspan="${d.k}">${pct(s.pass1[0])}</td>`;
    });
    h += `</tr><tr><th scope="row">all ${d.k} pass</th>`;
    d.stats.forEach((s, ci) => {
      if (ci) h += '<td class="gap"></td>';
      h += `<td colspan="${d.k}">${s.all3} of ${d.tasks.length}</td>`;
    });
    h += '</tr></tfoot></table>';
    wrap.innerHTML = h;
  }

  function table() {
    let h = `<table><caption>✓ passed, ✗ failed; trials 1–${d.k}</caption><thead><tr><th scope="col">task</th>${d.configs.map((c) => `<th scope="col">${c}</th>`).join('')}</tr></thead><tbody>`;
    for (const t of d.tasks) {
      h += `<tr><th scope="row">${esc(t)}</th>${d.configs
        .map((c) => `<td>${[...Array(d.k).keys()].map((i) => (get(t, c, i).p ? '✓' : '✗')).join(' ')}</td>`)
        .join('')}</tr>`;
    }
    root.querySelector('.mx-table')!.innerHTML = h + '</tbody></table>';
  }

  root.querySelectorAll<HTMLButtonElement>('[data-hl]').forEach((b) =>
    b.addEventListener('click', () => {
      hl = b.dataset.hl!;
      root.querySelectorAll('[data-hl]').forEach((x) => x.setAttribute('aria-pressed', String(x === b)));
      render();
      live.textContent =
        hl === 'aa'
          ? `${nAA} of ${d.tasks.length * d.k} handoff/full pairs changed outcome, though the two configurations behave identically in this study.`
          : hl === 'all3'
            ? `Each configuration passed all ${d.k} trials on ${d.stats.map((s) => s.all3).join(', ')} tasks respectively.`
            : 'Highlight cleared.';
    }),
  );
  const show = (b: HTMLButtonElement) => {
    const e = get(d.tasks[Number(b.dataset.r)], cols[Number(b.dataset.c)].c, cols[Number(b.dataset.c)].i);
    live.textContent = describe(e);
  };
  wrap.addEventListener('mouseover', (e) => {
    const b = (e.target as HTMLElement).closest<HTMLButtonElement>('button[data-r]');
    if (b) show(b);
  });
  wrap.addEventListener('focusin', (e) => {
    const b = (e.target as HTMLElement).closest<HTMLButtonElement>('button[data-r]');
    if (b) show(b);
  });
  wrap.addEventListener('click', (e) => {
    const b = (e.target as HTMLElement).closest<HTMLButtonElement>('button[data-r]');
    if (b) {
      focus = { r: Number(b.dataset.r), c: Number(b.dataset.c) };
      show(b);
    }
  });
  wrap.addEventListener('keydown', (e) => {
    const mv: Record<string, [number, number]> = { ArrowUp: [-1, 0], ArrowDown: [1, 0], ArrowLeft: [0, -1], ArrowRight: [0, 1] };
    const m = mv[e.key];
    if (!m) return;
    e.preventDefault();
    focus = { r: Math.max(0, Math.min(d.tasks.length - 1, focus.r + m[0])), c: Math.max(0, Math.min(cols.length - 1, focus.c + m[1])) };
    render();
    const b = wrap.querySelector<HTMLButtonElement>(`button[data-r="${focus.r}"][data-c="${focus.c}"]`);
    b?.focus();
  });

  render();
  table();
}
