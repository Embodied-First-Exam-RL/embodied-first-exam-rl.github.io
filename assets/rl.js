// EFE-RL splits: the pages of the sirua train / dev / test task splits, for expert review of task quality.
// Data: data/site.json (splits, suites, benchmark names), data/tasks-<split>.json (one row per task), data/media.json
// (each web video's length and speed-up), and per task, fetched when its drawer opens, data/detail/<split>/<task>.json.gz
// (the full instruction, task.toml facts, the oracle run's condensed logs). All written by scripts/build_data.py and
// scripts/media.py. No model results are shown for dev or test; a train task may show a model rollout, always labelled.

const BASE = new URL('../', import.meta.url).pathname;
const PAGE = document.body.dataset.page || 'home';
const SPLIT = document.body.dataset.split || '';
const Q = new URLSearchParams(location.search);
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const int = (n) => Number(n || 0).toLocaleString('en-US');
const url = (p) => BASE + p;
const plural = (n, w) => `${int(n)} ${w}${n === 1 ? '' : 's'}`;
const getJSON = async (p) => (await fetch(url(p))).json();

/** A .json.gz: GitHub Pages serves it as application/gzip (no Content-Encoding), so it is unpacked here; a server that
 *  already decoded it hands over plain JSON, which is read as it is. */
async function getGz(p) {
  const buf = new Uint8Array(await (await fetch(url(p))).arrayBuffer());
  if (buf[0] === 0x1f && buf[1] === 0x8b) {
    const s = new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'));
    return JSON.parse(await new Response(s).text());
  }
  return JSON.parse(new TextDecoder().decode(buf));
}

const MARK = `<svg viewBox="0 0 32 32" fill="none" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="26" height="26" rx="7" fill="currentColor"/><path d="M9 21.5h14M9 16h9M9 10.5h14" stroke="var(--bg)" stroke-width="2.6"/></svg>`;
const SPLITS = [['train', 'Train'], ['dev', 'Dev'], ['test', 'Test']];
const KIND_SHORT = { oracle: 'oracle', 'efe-demo': 'EFE demo', 'oracle-twin': 'twin oracle', initial: 'initial state', probe: 'probe', 'efe-demo-base': 'base-task demo', model: 'MODEL ROLLOUT' };

function chrome() {
  const nav = $('#nav');
  if (nav) nav.outerHTML = `<nav class="nav always" aria-label="Sections">
    <a class="wordmark" href="${url('')}"><span class="mark" aria-hidden="true">${MARK}</span>EFE-RL Splits<span class="rl-tag" title="sirua's own splits; not the official Embodied First Exam">sirua · unofficial</span></a>
    <div class="nav-links">${SPLITS.map(([id, label]) => `<a href="${url(id + '/')}"${SPLIT === id ? ' class="active"' : ''}>${label}</a>`).join('')}<a href="${url('')}#about"${PAGE === 'home' ? '' : ''}>About</a></div>
    <button class="icon-btn" id="theme-toggle" type="button" aria-label="Switch between day and night">◐</button>
  </nav>`;
  $('#theme-toggle')?.addEventListener('click', () => {
    const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem('rl-theme', t); } catch (e) { /* private mode */ }
  });
}

function footer(site) {
  const f = $('#footer');
  if (!f) return;
  const r = site.registry || {};
  f.outerHTML = `<footer class="footer"><div class="footer-grid">
    <div><a class="wordmark" href="${url('')}"><span class="mark" aria-hidden="true">${MARK}</span>EFE-RL Splits</a>
      <div class="tagline">The train / dev / test task splits of sirua (EFE-RL), for expert review. This is not the official Embodied First Exam site:
        that is <a class="link" href="https://www.embodied-first-exam.ai/">embodied-first-exam.ai</a>.</div>
      <div class="prov">Split registry ${esc(r.created || '')} · sha256 ${esc((r.content_sha256 || '').slice(0, 12))} · EFE @ ${esc(r.efe_commit || '')} · built ${esc(site.built || '')}</div></div>
    <div><h5>Splits</h5><ul>${SPLITS.map(([id, l]) => `<li><a href="${url(id + '/')}">${l}</a></li>`).join('')}</ul></div>
    <div><h5>Upstream</h5><ul><li><a href="https://www.embodied-first-exam.ai/">Embodied First Exam</a></li><li><a href="https://github.com/mll-lab-nu/embodied-first-exam">EFE on GitHub</a></li></ul></div>
  </div></footer>`;
}

const benchName = (site, b) => site.benches?.[b]?.name || b;
const codeMark = (site, b) => `<span class="code-mark" title="${esc(benchName(site, b))}">${esc(site.benches?.[b]?.code || b.slice(0, 3).toUpperCase())}</span>`;
const kindMark = (m) => (m ? `<span class="kind-mark k-${esc(m.kind)}" title="${esc(m.label)}">${esc(KIND_SHORT[m.kind] || m.kind)}</span>` : '<span class="kind-mark k-none">no video yet</span>');

/* --------------------------------------------------------------------------------------------- home */

function home(site) {
  const el = $('#splits');
  el.innerHTML = site.splits.map((s) => {
    const v = s.suites.reduce((n, x) => n + x.with_video, 0), lg = s.suites.reduce((n, x) => n + x.with_log, 0);
    return `<a class="suite-card split-card" href="${url(s.id + '/')}">
      <div class="body"><p class="kicker">${esc(s.label)} <small>(registry: ${esc(s.registry_split)})</small></p>
        <h4>${int(s.tasks_registry)} tasks · ${int(s.suites_registry)} suites</h4><p>${esc(s.note)}</p>
        <div class="meta">${site.prototype ? `prototype: ${int(s.tasks)} shown · ` : ''}${int(v)} with a video · ${int(lg)} with run logs · ${int(s.groups)} groups</div></div></a>`;
  }).join('');
  if (site.prototype) $('#proto')?.removeAttribute('hidden');
}

/* --------------------------------------------------------------------------------------------- a split */

async function splitPage(site) {
  const sp = site.splits.find((s) => s.id === SPLIT);
  const [tasks, media] = await Promise.all([getJSON(`data/tasks-${SPLIT}.json`), getJSON('data/media.json').catch(() => ({}))]);
  $('#split-title').textContent = `${sp.label} split`;
  $('#split-lede').textContent = sp.note;
  $('#split-count').textContent = `${int(sp.tasks_registry)} tasks in ${int(sp.suites_registry)} suites (benchmarks), ${int(sp.groups)} groups`
    + (site.prototype ? ` · prototype: ${int(tasks.length)} tasks shown` : '');
  const index = new Map(tasks.map((t) => [t.id, t]));
  const state = { q: Q.get('q') || '', suite: Q.get('suite') || '', mode: '', subset: '', kind: '', log: '', list: '', limit: 60 };

  // suites: one card per benchmark, its cover the first task with a poster
  const cover = (b) => tasks.find((t) => t.bench === b && t.media)?.media;
  $('#suites').innerHTML = `<div class="suite-grid rl-suites">${sp.suites.map((s) => {
    const c = cover(s.id);
    return `<button class="suite-card" data-suite="${esc(s.id)}"><div class="media">${c ? `<img src="${url(c.poster)}" alt="" loading="lazy" decoding="async">` : '<div class="placeholder-art"></div>'}${codeMark(site, s.id)}</div>
      <div class="body"><h4>${esc(benchName(site, s.id))}</h4><p>${esc(s.subsets.join(' · '))}</p>
      <div class="meta">${plural(s.tasks, 'task')} · ${int(s.with_video)} with video · ${int(s.with_log)} with logs<br>${esc(s.modes.join(', '))} · ${esc(s.robots.slice(0, 3).join(', '))}${s.robots.length > 3 ? ` +${s.robots.length - 3}` : ''}</div></div></button>`;
  }).join('')}</div>`;
  $('#suites').addEventListener('click', (e) => {
    const b = e.target.closest('[data-suite]');
    if (!b) return;
    state.suite = state.suite === b.dataset.suite ? '' : b.dataset.suite;
    $('select[data-f="suite"]').value = state.suite;
    state.limit = 60; draw();
    $('#tasks-head').scrollIntoView({ behavior: 'smooth' });
  });

  const opts = (vals, label) => `<option value="">${label}</option>` + vals.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join('');
  const uniq = (f) => [...new Set(tasks.map(f).filter(Boolean))].sort();
  const f = $('.filters');
  f.innerHTML = `<input type="search" placeholder="Search tasks, instructions, families" value="${esc(state.q)}" data-f="q" aria-label="Search">
    <select data-f="suite" aria-label="Suite">${opts(sp.suites.map((s) => [s.id, benchName(site, s.id)]), 'All suites')}</select>
    <select data-f="mode" aria-label="Mode">${opts(uniq((t) => t.mode).map((m) => [m, m]), 'Any mode')}</select>
    <select data-f="subset" aria-label="Subset">${opts(uniq((t) => t.subset_label).map((m) => [m, m]), 'Any subset')}</select>
    <select data-f="kind" aria-label="Video">${opts([...uniq((t) => t.media?.kind).map((k) => [k, KIND_SHORT[k] || k]), ['none', 'no video yet']], 'Any video')}</select>
    <select data-f="log" aria-label="Logs">${opts([['1', 'with run logs'], ['0', 'without run logs']], 'Logs or not')}</select>
    ${sp.lists.length ? `<select data-f="list" aria-label="Eval list">${opts(sp.lists.map((l) => [l, l]), 'Any eval list')}</select>` : ''}
    <span class="count"></span>`;
  $('select[data-f="suite"]', f).value = state.suite;
  f.addEventListener('input', (e) => { const k = e.target.dataset.f; if (!k) return; state[k] = e.target.value; state.limit = 60; draw(); });

  const match = (t) => (!state.suite || t.bench === state.suite) && (!state.mode || t.mode === state.mode)
    && (!state.subset || t.subset_label === state.subset) && (!state.list || t.lists.includes(state.list))
    && (!state.kind || (state.kind === 'none' ? !t.media : t.media?.kind === state.kind))
    && (!state.log || String(+t.has_log) === state.log)
    && (!state.q || state.q.toLowerCase().split(/\s+/).every((w) => `${t.id} ${t.title} ${t.sentence} ${t.family} ${t.robot} ${t.bench} ${benchName(site, t.bench)}`.toLowerCase().includes(w)));

  const card = (t) => `<button class="task-card" data-task="${esc(t.id)}">
    <div class="media">${t.media ? `<img src="${url(t.media.poster)}" alt="" loading="lazy" decoding="async"><video muted loop playsinline preload="none" data-src="${url(t.media.video)}"></video>` : '<div class="placeholder-art"><small>no video yet</small></div>'}
      ${codeMark(site, t.bench)}${kindMark(t.media)}</div>
    <div class="body"><h4>${esc(t.title)}</h4><p>${esc(t.sentence)}</p>
      <div class="t-meta"><span class="pill mode-${esc(t.mode)}">${esc(t.mode)}</span>${t.variant_of ? '<span class="pill">variant</span>' : ''}${t.has_log ? '<span class="pill">logs</span>' : ''}${t.rollout ? '<span class="pill k-model">+ rollout</span>' : ''}</div></div></button>`;

  function draw() {
    const hits = tasks.filter(match);
    $('#tasks').innerHTML = hits.length ? `<div class="task-grid">${hits.slice(0, state.limit).map(card).join('')}</div>`
      + (hits.length > state.limit ? `<div class="load-more"><button class="btn" data-more>Show ${Math.min(60, hits.length - state.limit)} more of ${int(hits.length - state.limit)}</button></div>` : '')
      : '<div class="empty-state">No task matches these filters.</div>';
    $('.count', f).textContent = `${int(hits.length)} of ${int(tasks.length)} tasks`;
    $('[data-more]')?.addEventListener('click', () => { state.limit += 60; draw(); });
    hoverPlay($$('.task-card', $('#tasks')));
    const u = new URL(location.href);
    state.q ? u.searchParams.set('q', state.q) : u.searchParams.delete('q');
    state.suite ? u.searchParams.set('suite', state.suite) : u.searchParams.delete('suite');
    history.replaceState(null, '', u);
  }
  drawerShell();
  $('#tasks').addEventListener('click', (e) => { const b = e.target.closest('[data-task]'); if (b) openTask(site, index.get(b.dataset.task), media, index); });
  draw();
  const want = Q.get('task');
  if (want && index.has(want)) openTask(site, index.get(want), media, index);
}

function hoverPlay(cards) {
  const canHover = matchMedia('(hover: hover) and (pointer: fine)');
  cards.forEach((a) => {
    const v = $('video[data-src]', a);
    if (!v) return;
    a.addEventListener('pointerenter', () => { if (!canHover.matches) return; if (!v.src) v.src = v.dataset.src; a.classList.add('playing'); v.play().catch(() => {}); });
    a.addEventListener('pointerleave', () => { a.classList.remove('playing'); v.pause(); });
  });
}

function drawerShell() {
  if ($('#drawer')) return;
  document.body.insertAdjacentHTML('beforeend', '<div class="drawer-scrim" data-close></div><aside class="drawer" id="drawer" aria-label="Task"><div class="drawer-inner"></div></aside>');
  document.addEventListener('click', (e) => { if (e.target.closest('[data-close]')) closeTask(); });
  addEventListener('keydown', (e) => { if (e.key === 'Escape') closeTask(); });
}

function closeTask() {
  document.body.classList.remove('drawer-open');
  $$('#drawer video').forEach((v) => v.pause());
  const u = new URL(location.href);
  u.searchParams.delete('task');
  history.replaceState(null, '', u);
}

function videoBlock(m, media, extra = '') {
  if (!m) return '<div class="rl-novideo">No video for this task yet.</div>';
  const info = media[m.video] || {};
  const sped = info.x > 1.05 ? ` · sped up ${info.x}× (${info.src_s} s → ${info.s} s)` : info.s ? ` · ${info.s} s` : '';
  return `<div class="media"><video src="${url(m.video)}" poster="${url(m.poster)}" controls muted loop playsinline preload="metadata"></video></div>
    <p class="rl-vlabel k-${esc(m.kind)}"><b>${esc(KIND_SHORT[m.kind] || m.kind)}</b> · ${esc(m.label)}${m.model ? ` (${esc(m.model)})` : ''}${m.verdict ? ` · verifier: <b class="v-${m.verdict === 'solved' ? 'ok' : 'bad'}">${esc(m.verdict)}</b>` : ''}${esc(sped)}${extra}</p>`;
}

const taskLink = (index, id) => (index.has(id) ? `<a class="link mono" href="?task=${encodeURIComponent(id)}" data-open="${esc(id)}">${esc(id)}</a>` : `<span class="mono">${esc(id)}</span>`);

function openTask(site, t, media, index) {
  const facts = [
    ['Task id', `<span class="mono">${esc(t.id)}</span>`],
    ['Suite (benchmark)', `${codeMark(site, t.bench)} ${esc(benchName(site, t.bench))}`],
    ['Split', `${esc(SPLITS.find(([id]) => id === SPLIT)?.[1] || SPLIT)}`],
    ['Subset', `${esc(t.subset_label)} <span class="mono dim">(${esc(t.subset)})</span>`],
    ['Mode', `<span class="pill mode-${esc(t.mode)}">${esc(t.mode)}</span>`],
    ['Embodiment', esc(t.robot || '')], ['Simulator', esc(t.simulator || '')], ['Family', `<span class="mono">${esc(t.family || '')}</span>`],
    ['Reference solution', esc(t.oracle || '')], ['Group', `<span class="mono">${esc(t.group || '')}</span>`], ['Skill', esc(t.skill || '')],
    ['Variant of', t.variant_of ? taskLink(index, t.variant_of) : ''], ['Mode twin', t.twin ? taskLink(index, t.twin) : ''],
    ['Eval lists', t.lists.map((l) => `<span class="pill">${esc(l)}</span>`).join(' ')],
    ['Video base', t.base_demo ? `<span class="mono">${esc(t.base_demo)}</span> (EFE)` : ''],
  ].filter(([, v]) => v);
  $('#drawer .drawer-inner').innerHTML = `
    <div class="drawer-top"><span class="label">${esc(benchName(site, t.bench))} · ${esc(SPLIT)} task</span><button class="icon-btn" data-close aria-label="Close">✕</button></div>
    <h2>${esc(t.title)}</h2><p class="sentence">${esc(t.sentence)}</p>
    ${videoBlock(t.media, media)}
    <h3>About the task</h3><table class="facts-table"><tbody>${facts.map(([k, v]) => `<tr><th>${k}</th><td>${v}</td></tr>`).join('')}</tbody></table>
    <div id="drawer-detail"><p class="watch-run wait"><span class="spin"></span>Loading the instruction and logs…</p></div>`;
  $('#drawer .drawer-inner').onclick = (e) => {
    const a = e.target.closest('[data-open]');
    if (a && index.has(a.dataset.open)) { e.preventDefault(); openTask(site, index.get(a.dataset.open), media, index); $('#drawer').scrollTop = 0; }
  };
  document.body.classList.add('drawer-open');
  const u = new URL(location.href);
  u.searchParams.set('task', t.id);
  history.replaceState(null, '', u);
  getGz(t.detail).then((d) => {
    const slot = $('#drawer-detail');
    if (!slot || !$('#drawer h2') || $('#drawer h2').textContent !== t.title) return;
    slot.innerHTML = `<h3>Instruction <small>(instruction.md, as the agent reads it)</small></h3><pre class="rl-pre rl-instr">${esc(d.instruction)}</pre>
      ${d.description ? `<details><summary>task.toml description</summary><p class="rl-desc">${esc(d.description)}</p></details>` : ''}
      ${runBlock(d.run, t.media?.kind === 'model' ? 'Model rollout logs (not a reference solution)' : 'Run logs')}
      ${t.rollout ? `<h3 class="k-model-h">Model rollout <small>(train only; an agent's attempt, not the reference solution)</small></h3>${videoBlock({ ...t.rollout, kind: 'model' }, media)}${runBlock(d.rollout_run, 'Model rollout logs')}` : ''}
      <details><summary>Provenance (split registry)</summary><pre class="rl-pre">${esc(JSON.stringify(d.provenance, null, 1))}</pre></details>`;
  }).catch((e) => { const s = $('#drawer-detail'); if (s) s.innerHTML = `<p class="watch-run wait">The details could not be loaded (${esc(e.message)}).</p>`; });
}

const REWARD_KEYS = ['success', 'live_success', 'final_reward', 'reward', 'control_steps', 'calls', 'elapsed_s', 'ended_by', 'reason', 'graded_by_live', 'infra_error', 'sim_error'];

function runBlock(run, title) {
  if (!run) return `<h3>${esc(title)}</h3><p class="dim">No oracle run of this task is on record yet: the video above, if any, is a demo without logs.</p>`;
  const rw = run.reward || {};
  const keys = REWARD_KEYS.filter((k) => k in rw);
  const ep = run.episode || [];
  const cols = ['t', 'ev', 'path', 'call', 'type', 'rows', 'control_steps', 'now_success', 'reason'];
  return `<h3>${esc(title)} <small>(${esc(run.agent)} · ${esc(run.origin)})</small></h3>
    ${keys.length ? `<table class="facts-table rl-reward"><tbody>${keys.map((k) => `<tr><th>${esc(k)}</th><td class="mono">${esc(JSON.stringify(rw[k]))}</td></tr>`).join('')}</tbody></table>` : ''}
    ${run.reward ? `<details><summary>reward.json (verifier verdict, all fields)</summary><pre class="rl-pre">${esc(JSON.stringify(run.reward, null, 1))}</pre></details>` : ''}
    ${run.verifier_stdout ? `<details><summary>Verifier output</summary><pre class="rl-pre">${esc(run.verifier_stdout)}</pre></details>` : ''}
    ${run.agent_stdout ? `<details><summary>${run.agent === 'oracle' ? 'Oracle' : 'Agent'} output</summary><pre class="rl-pre">${esc(run.agent_stdout)}</pre></details>` : ''}
    ${ep.length ? `<details><summary>Sim API calls (${int(ep.length)} events, seconds from start)</summary><div class="rl-scroll"><table class="rl-ep"><thead><tr>${cols.map((c) => `<th>${c}</th>`).join('')}</tr></thead><tbody>
      ${ep.map((e) => `<tr>${cols.map((c) => `<td>${e[c] === undefined || e[c] === null ? '' : esc(typeof e[c] === 'object' ? JSON.stringify(e[c]) : e[c])}</td>`).join('')}</tr>`).join('')}</tbody></table></div></details>` : ''}`;
}

/* --------------------------------------------------------------------------------------------- start */

(async () => {
  try { const t = localStorage.getItem('rl-theme'); if (t) document.documentElement.dataset.theme = t; } catch (e) { /* private mode */ }
  chrome();
  const site = await getJSON('data/site.json');
  footer(site);
  if (PAGE === 'home') home(site);
  if (PAGE === 'split') await splitPage(site);
})();
