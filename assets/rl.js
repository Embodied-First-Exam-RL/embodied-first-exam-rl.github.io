'use strict';
// EFE-RL unified task pool site (no train / dev / test split grouping):
//   suites/ (and /)                        every benchmark as one unified suite
//   suite/?id=<bench>                      one unified benchmark suite and all its tasks
//   suite/<split>-<bench>/                 legacy stub -> opens the same unified benchmark suite
//   tasks/?task=<split>-<bench>/<task id>  one task: video, instruction, facts, run logs
// Data: data/site.json, data/covers.json, data/tasks-{train,dev,test}.json, data/media.json, data/detail/<split>/<task>.json.gz;
// videos and posters from the Hugging Face dataset named in data/hf_media.json. No model results.

const MARK_SVG = `<svg viewBox="0 0 32 32" fill="none" stroke-linecap="round" stroke-linejoin="round">
  <defs><mask id="efe-holes"><rect width="32" height="32" fill="#fff"/><circle cx="15" cy="24" r="1.3" fill="#000"/><circle cx="15" cy="9" r="1.3" fill="#000"/></mask></defs>
  <g mask="url(#efe-holes)"><rect x="8.5" y="25.6" width="13" height="3.6" rx="1.8" fill="currentColor"/><rect x="12.6" y="9" width="4.8" height="15.5" fill="currentColor"/>
    <path d="M15 9L8.6 15.4" stroke="currentColor" stroke-width="4.4"/><path d="M10.3 17.1L6.9 13.7M10.3 17.1L8.5 18.9M6.9 13.7L5.1 15.5" stroke="currentColor" stroke-width="2.2"/>
    <circle cx="15" cy="24" r="3.5" fill="currentColor"/><circle cx="15" cy="9" r="3.5" fill="var(--std)"/></g>
  <path d="M21.2 20.4L24 23.2L29.2 16.8" stroke="var(--priv)" stroke-width="3.2"/></svg>`;
const MOON = '<svg class="moon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/></svg>';
const MENU = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h16"/></svg>';
const SUN = '<svg class="sun" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M4.6 4.6 6 6M18 18l1.4 1.4M2.5 12h2M19.5 12h2M4.6 19.4 6 18M18 6l1.4-1.4"/></svg>';

/* --------------------------------------------------------------------------------------------- basics */

const BASE = new URL('../', import.meta.url).pathname;
const PAGE = document.body.dataset.page || 'home';
const Q = new URLSearchParams(location.search);
const dec = (x) => { try { return decodeURIComponent(x); } catch (e) { return x; } };
const SEGS = (location.pathname.startsWith(BASE) ? location.pathname.slice(BASE.length) : location.pathname).split('/').filter(Boolean).map(dec);
/** "<split>-<bench>" -> [split, bench] (legacy data key resolver). */
const splitId = (k) => { const m = /^(train|dev|test)-(.+)$/.exec(k || ''); return m ? [m[1], m[2]] : ['', k || '']; };
const TASKQ = Q.get('task') || '';
const [SPLIT, SUITE] = PAGE === 'suite'
  ? (Q.get('id') ? ['', Q.get('id')] : splitId(SEGS[1]))
  : PAGE === 'tasks' ? splitId(TASKQ.split('/')[0]) : ['', ''];
const TASK = PAGE === 'tasks' ? TASKQ.split('/').slice(1).join('/') : '';
const STILL = matchMedia('(prefers-reduced-motion: reduce)').matches;
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const int = (n) => Number(n || 0).toLocaleString('en-US');
const url = (p) => BASE + (p || '');
const plural = (n, w) => `${int(n)} ${w}${n === 1 ? '' : 's'}`;
const dataVersion = new URL(import.meta.url).searchParams.get('v');
const getJSON = async (p) => {
  const path = dataVersion && /^data\/(site|seeds|tasks-\w+)\.json$/.test(p) ? `${p}?v=${encodeURIComponent(dataVersion)}` : p;
  const r = await fetch(url(path));
  if (!r.ok) throw new Error(`${p}: HTTP ${r.status}`);
  return r.json();
};
async function getGz(p) {
  if (!p) throw new Error('no details for this task');
  const r = await fetch(url(p));
  if (!r.ok) throw new Error(`${p}: HTTP ${r.status}`);
  const buf = new Uint8Array(await r.arrayBuffer());
  if (buf.length > 2 && buf[0] === 0x1f && buf[1] === 0x8b) return JSON.parse(await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('gzip'))).text());
  return JSON.parse(new TextDecoder().decode(buf));
}
function setUrl(u) { try { history.replaceState(null, '', u); } catch (e) { /* rate-limited */ } }

let markN = 0;
const markSvg = () => MARK_SVG.replaceAll('efe-holes', `efe-holes-${++markN}`);
const DATA_BUCKETS = ['train', 'dev', 'test'];   // internal storage buckets in data/tasks-<bucket>.json
const KIND = { oracle: 'oracle', 'oracle-twin': 'twin oracle', probe: 'probe', initial: 'initial scene', 'efe-demo': 'EFE demo', 'efe-pool-oracle': 'EFE oracle', 'efe-demo-base': 'base demo', 'nop-preview': 'scene preview' };
const MODES = ['standard', 'privileged', 'realtime'];
const baseOf = (id) => String(id).replace(/-(standard|privileged|realtime)$/, '');
function groupModes(tasks) {
  const g = new Map();
  for (const t of tasks) { const k = `${t.bench}|${baseOf(t.id)}`; if (!g.has(k)) g.set(k, []); g.get(k).push(t); }
  return [...g.values()].map((ms) => {
    if (ms[0].bench === 'behavior-1k') {
      // Open a ready mode first, preferring Standard even when only its twin has media.
      const rank = (t) => {
        const ready = t.readiness?.modes?.[t.mode]?.ready === true;
        const held = behaviorEvidence(t)?.held.includes(t.mode);
        return (ready ? (held ? 3 : 0) : 6) + MODES.indexOf(t.mode);
      };
      ms.sort((a, b) => rank(a) - rank(b));
    } else {
      ms.sort((a, b) => (!!mediaOf(b._sp, b) - !!mediaOf(a._sp, a)) || MODES.indexOf(a.mode) - MODES.indexOf(b.mode));
    }
    return Object.assign(Object.create(ms[0]), { rep: ms[0], members: ms });
  });
}
const modesLine = (ms) => MODES.filter((m) => ms.some((x) => x.mode === m)).map((m) => `${esc(m)} ✓`).join(' · ');
const MK = { privileged: 'p', standard: 's', realtime: 's' };
const BASE_LABEL = 'BASE MODEL ROLLOUT — an untrained base model; an attempt, not a reference solution';
const H100_NOTE = 'Runs on H100 (no RT cores). Harness deviation: the RTX-only GPU list is overridden.';

/* --------------------------------------------------------------------------------------------- unified pool merge */

function mergeSuites(site, cov) {
  const map = new Map();
  for (const sp of (site.splits || [])) {
    for (const s of (sp.suites || [])) {
      let u = map.get(s.id);
      if (!u) {
        u = {
          id: s.id, tasks: 0, with_video: 0, with_log: 0, h100: 0,
          robots: new Set(), subsets: new Set(), buckets: [], sims: new Set(),
          readiness: { tasks: 0, labelled: 0, task_ready: 0, oracle_ready: 0, oracle_carried: 0 },
          coverSp: null,
        };
        map.set(s.id, u);
      }
      u.tasks += Number(s.tasks || 0);
      u.with_video += Number(s.with_video || 0);
      u.with_log += Number(s.with_log || 0);
      u.h100 += Number(s.h100 || 0);
      (s.robots || []).forEach((x) => u.robots.add(x));
      (s.subsets || []).forEach((x) => u.subsets.add(x));
      if (!u.buckets.includes(sp.id)) u.buckets.push(sp.id);
      (cov?.sims?.[sp.id]?.[s.id] || []).forEach((x) => u.sims.add(x));
      if (s.readiness && Number.isFinite(s.readiness.tasks)) {
        u.readiness.tasks += Number(s.readiness.tasks || 0);
        u.readiness.labelled += Number(s.readiness.labelled || 0);
        u.readiness.task_ready += Number(s.readiness.task_ready || 0);
        u.readiness.oracle_ready += Number(s.readiness.oracle_ready || 0);
        u.readiness.oracle_carried += Number(s.readiness.oracle_carried || 0);
      }
      if (!u.coverSp && coverOf(cov, sp.id, s.id)) u.coverSp = sp.id;
    }
  }
  return [...map.values()].map((u) => ({
    ...u,
    robots: [...u.robots],
    subsets: [...u.subsets],
    sims: [...u.sims],
    coverSp: u.coverSp || u.buckets[0] || 'train',
  }));
}

/* --------------------------------------------------------------------------------------------- media (Hugging Face) */

let HF = null;
let SEEDS = null;   // data/seeds.json: verified seeds ready per benchmark and per base task
const benchSeeds = (b) => {
  const v = SEEDS?.benches?.[b];
  return v && Number.isFinite(v.seeds_ready) ? v.seeds_ready : null;
};
const behaviorEvidence = (t) => t.bench === 'behavior-1k' ? SEEDS?.benches?.[t.bench]?.activities?.[t.family] : null;
const taskSeeds = (t) => {
  if (!t) return null;
  if (t.bench !== 'behavior-1k' && Array.isArray(t.seeds) && t.seeds.length) return t.seeds.length;
  const k = `${t.bench}/${baseOf(t.id)}`;
  const v = SEEDS?.tasks?.[k];
  return Number.isFinite(v) ? v : null;
};
function mediaOf(sp, t) {
  const m = t?.media;
  if (!m || !KIND[m.kind] || m.model || !m.video || !m.poster) return null;
  const h = HF?.tasks?.[sp]?.[t.id];
  return { ...m, videoUrl: h ? HF.base + h.video : url(m.video), posterUrl: h ? HF.base + h.poster : url(m.poster) };
}
function rolloutOf(sp, t) {
  const r = t?.rollout, h = HF?.rollouts?.[sp]?.[t?.id];
  if (!r || r.base !== true || r.model || !h) return null;
  return { verdict: r.verdict === 'success' ? 'success' : 'fail', videoUrl: HF.base + h.video, posterUrl: HF.base + h.poster };
}
const POOL_LABEL_RE = /^([A-Z0-9][A-Z0-9 .-]{1,30}) ROLLOUT — [A-Za-z ()-]{2,40}, (low|medium|high|xhigh) effort, an attempt, not a reference solution$/;
function opusOf(sp, t) {
  const r = t?.opus_rollout, h = HF?.opus_rollouts?.[sp]?.[t?.id];
  const m = typeof r?.label === 'string' ? r.label.match(POOL_LABEL_RE) : null;
  if (!r || r.opus !== true || r.base || r.model || !h || !m) return null;
  const name = m[1].toLowerCase().replace(/(^|[ -])([a-z])/g, (x) => x.toUpperCase());
  return { verdict: r.verdict === 'success' ? 'success' : 'fail', label: r.label, name, videoUrl: HF.base + h.video, posterUrl: HF.base + h.poster };
}
function coverOf(cov, sp, b) {
  const c = cov?.covers?.[sp]?.[b];
  if (!c || !KIND[c.kind] || c.model || !c.img || !c.video) return null;
  const h = HF?.covers?.[sp]?.[b], v = HF?.tasks?.[sp]?.[c.task];
  return { ...c, imgUrl: h ? HF.base + h : url(c.img), videoUrl: v ? HF.base + v.video : url(c.video) };
}
const hfFolder = (sp, b) => (HF?.tree ? `${HF.tree}site/${encodeURIComponent(sp)}/${encodeURIComponent(b)}` : '');

/* --------------------------------------------------------------------------------------------- chrome */

function chrome() {
  const nav = $('#nav');
  const on = PAGE === 'suites' || PAGE === 'home' || PAGE === 'suite' || PAGE === 'tasks';
  if (nav) nav.outerHTML = `<nav class="nav always" aria-label="Sections">
      <a class="wordmark" href="${url()}"><span class="mark" aria-hidden="true">${markSvg()}</span>EFE-RL Tasks</a>
      <div class="nav-links"><a href="${url('suites/')}"${on ? ' class="active"' : ''}>Suites</a><a href="${url('mj4-pool/')}"${PAGE === 'mj4-pool' ? ' class="active"' : ''}>MuJoCo 4 Pool</a><a href="${url('suites/')}#about">About</a><a href="${url('robo_rsi/')}"${PAGE === 'robo_rsi' ? ' class="active"' : ''}>${esc(ROBO_RSI_TITLE)}</a></div>
      <button class="icon-btn menu-btn" id="menu-toggle" type="button" aria-label="Menu" aria-expanded="false">${MENU}</button>
      <button class="icon-btn" id="theme-toggle" type="button" aria-label="Switch between day and night">${MOON}${SUN}</button>
    </nav>`;
  $('#menu-toggle')?.addEventListener('click', (e) => {
    const open = e.currentTarget.closest('.nav').classList.toggle('open');
    e.currentTarget.setAttribute('aria-expanded', String(open));
  });
  $('#theme-toggle')?.addEventListener('click', () => {
    const cur = document.documentElement.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
    const t = cur === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem('rl-theme', t); } catch (e) { /* private mode */ }
  });
  document.addEventListener('error', (e) => {
    const im = e.target;
    if (im.tagName === 'VIDEO' && im.dataset.ph !== undefined) { const d = document.createElement('div'); d.className = 'placeholder-art'; d.innerHTML = `<span>${esc(im.dataset.ph)}</span><small>video unavailable</small>`; im.replaceWith(d); return; }
    if (im.tagName === 'SOURCE') return;
    if (im.tagName !== 'IMG') return;
    if (im.dataset.ph !== undefined) { const d = document.createElement('div'); d.className = 'placeholder-art'; d.innerHTML = `<span>${esc(im.dataset.ph)}</span><small>no picture</small>`; im.replaceWith(d); }
    else if (im.closest('.wt')) im.closest('.wt').remove();
  }, true);
}

function footer(site) {
  const f = $('#footer');
  if (!f) return;
  const r = site.registry || {};
  f.outerHTML = `<footer class="footer"><div class="footer-grid">
    <div>
      <a class="wordmark" href="${url()}"><span class="mark" aria-hidden="true">${markSvg()}</span>EFE-RL Tasks</a>
      <div class="tagline">Unified CPU + H100/B200 robot task pool of EFE-RL, for expert review of task quality. Not the official Embodied First Exam; that is <a class="link" href="https://www.embodied-first-exam.ai/">embodied-first-exam.ai</a>.</div>
      <div class="prov">Registry ${esc(r.created || '')} · sha256 ${esc((r.content_sha256 || '').slice(0, 12))} · EFE @ ${esc(r.efe_commit || '')} · built ${esc((site.built || '').slice(0, 10))}</div>
      <div class="copy">Built on the <a class="link" href="https://www.embodied-first-exam.ai/">Embodied First Exam</a> site.</div>
    </div>
    <div><h5>Pool</h5><ul><li><a href="${url('suites/')}">All suites</a></li><li><a href="${url('mj4-pool/')}">MuJoCo 4 expansion</a></li><li><a href="${url('robo_rsi/')}">${esc(ROBO_RSI_TITLE)}</a></li></ul></div>
    <div><h5>Media</h5><ul>${HF?.repo ? `<li><a href="https://huggingface.co/datasets/${esc(HF.repo)}">Videos on Hugging Face</a></li>` : ''}<li><a href="${url('suites/')}#about">About the pool</a></li></ul></div>
    <div><h5>Upstream</h5><ul><li><a href="https://www.embodied-first-exam.ai/">Embodied First Exam</a></li><li><a href="https://github.com/mll-lab-nu/embodied-first-exam">EFE on GitHub</a></li></ul></div>
  </div></footer>`;
}

/* --------------------------------------------------------------------------------------------- shared pieces */

const bench = (site, b) => site.benches?.[b] || {};
const benchName = (site, b) => bench(site, b).name || b;
const benchCode = (site, b) => bench(site, b).code || b.slice(0, 3).toUpperCase();
const codeMark = (site, b) => `<span class="code-mark" title="${esc(benchName(site, b))}">${esc(benchCode(site, b))}</span>`;
const unifiedSuiteUrl = (b) => url(`suite/?id=${encodeURIComponent(b)}`);
const taskUrl = (sp, t) => url(`tasks/?task=${encodeURIComponent(`${sp}-${t.bench}`)}/${encodeURIComponent(t.id)}`);
const img = (src, ph) => `<img src="${esc(src)}" alt="" loading="lazy" decoding="async" data-ph="${esc(ph)}">`;
const placeholder = (code, note = 'no video yet') => `<div class="placeholder-art"><span>${esc(code)}</span><small>${esc(note)}</small></div>`;
const shortTitle = (s) => String(s || '').replace(/^efe-train · [^·]+ · /, '');
const crumbs = (parts) => `<nav class="crumbs" aria-label="Breadcrumb">${parts.map(([label, href], i) => (href && i < parts.length - 1
  ? `<a href="${esc(href)}">${esc(label)}</a>` : `<span aria-current="page">${esc(label)}</span>`)).join('<span class="sep" aria-hidden="true">›</span>')}</nav>`;
const modePill = (m) => `<span class="pill ${MK[m] || ''}">${esc(m)}</span>`;
const h100Tag = (n) => (n ? `<span class="name-tag h100" title="${esc(H100_NOTE)}"><i aria-hidden="true">✦</i>runs on H100</span>` : '');

const svcLabels = (site) => (Array.isArray(site.service_labels) ? site.service_labels : []).concat(typeof site.pending_label === 'string' ? [site.pending_label] : []);
const badgePills = (t) => (Array.isArray(t.badges) ? t.badges.filter((b) => typeof b === 'string').map((b) => `<span class="pill ${b.startsWith('ready:') ? 'ok' : 'fail'}">${esc(b)}</span>`).join('') : '');
const originally = (up, label) => (up && !up.toLowerCase().includes(label.split(' (')[0].toLowerCase()) ? `originally: ${up}` : '');
function originalLine(site, t) {
  const up = bench(site, t.bench).simulator || '', os = typeof t.original_simulator === 'string' ? t.original_simulator : '';
  if (!os || os === t.simulator) return originally(up, t.simulator);
  const name = os.split(' (')[0].trim().replace(/\s+v?\d+(?:\.\d+)*$/, '').toLowerCase();
  return `originally: ${up && name && up.toLowerCase().includes(name) ? up : (up ? `${up} (${os})` : os)}`;
}
function simOf(site, b, sims) {
  const up = bench(site, b).simulator || '';
  if (sims.length > 0 && sims.every((s) => svcLabels(site).includes(s))) {
    const svc = [...new Set(sims)];
    return { main: svc.join(' · '), sub: svc.length === 1 ? originally(up, svc[0]) : (up ? `originally: ${up}` : ''), port: false };
  }
  const port = sims.length > 0 && sims.every((s) => /mujoco-?4|port|-mujoco\b/i.test(s));
  if (port && up && !/mujoco 4/i.test(up)) return { main: 'MuJoCo 4 port', sub: `upstream: ${up}`, port: true };
  return { main: up || sims.join(', '), sub: '', port: false };
}

const RD_TASK_TITLE = 'Task ready: every mode of this task (standard and privileged; realtime where it has one) is ready';
const RD_ORACLE_TITLE = 'Oracle ready: every mode of this task has its own oracle (a scripted solution that passes the verifier)';
const RD_SEED_TITLE = 'Seeds ready: verified initial states / samples available for this task (canonical start + validated diverse seeds)';
function rdModes(t) {
  const r = t?.readiness;
  return r && typeof r === 'object' && r.modes && typeof r.modes === 'object' ? MODES.filter((m) => r.modes[m]) : [];
}
function readyPills(t) {
  const r = t?.readiness, ms = rdModes(t);
  if (!ms.length) return '';
  const miss = ms.filter((m) => r.modes[m].ready !== true);
  const behavior = t.bench === 'behavior-1k';
  const taskTitle = behavior ? 'One ready mode is enough. Standard is preferred; Privileged also counts.' : RD_TASK_TITLE;
  const oracleTitle = behavior ? 'A scripted solution must pass the verifier in at least one ready mode.' : RD_ORACLE_TITLE;
  const passed = ms.filter((m) => r.modes[m].ready === true);
  const tr = r.task_ready === true ? `<span class="pill ok rd" title="${esc(taskTitle)}">task ready ✓${behavior ? ` · ${esc(passed.join(' + '))}` : ''}</span>`
    : `<span class="pill fail rd" title="${esc(taskTitle)}">task ready ✗${miss.length ? ` · ${esc(miss.join(', '))} not ready` : ''}</span>`;
  const or = `<span class="pill ${r.oracle_ready === true ? 'ok' : 'fail'} rd" title="${esc(oracleTitle)}">oracle ready ${r.oracle_ready === true ? '✓' : '✗'} · ${ms.map((m) => `${esc(m)} ${r.modes[m].oracle === true ? '✓' : '✗'}`).join(' · ')}</span>`;
  const ns = taskSeeds(t);
  const seedTitle = behavior ? SEEDS?.benches?.[t.bench]?.note : RD_SEED_TITLE;
  const sr = ns !== null ? `<span class="pill ${ns > 0 ? 'ok' : 'fail'} rd" title="${esc(seedTitle)}">${plural(ns, 'seed')} ready</span>` : '';
  const ev = behaviorEvidence(t);
  const hold = ev?.held.length ? `<span class="pill fail rd">${esc(ev.held.join(' + '))} evaluation on hold</span>` : '';
  const smoke = ev?.smoke ? '<span class="pill rd" title="Historical render, 300 steps and negative no-op; not proof of success">default start smoke-tested</span>' : '';
  return tr + or + sr + smoke + hold;
}
const CARRIED = 'carried over from an earlier version with identical physics';
const rdLine = (x, overrideSeeds = null) => {
  const r = x?.readiness;
  if (!r || !Number.isFinite(r.tasks) || r.labelled <= 0) return '';
  const ns = overrideSeeds !== null ? overrideSeeds : (x?.id ? benchSeeds(x.id) : null);
  const evidence = x?.id === 'behavior-1k' ? SEEDS?.benches?.[x.id] : null;
  const checks = Number.isFinite(evidence?.smoke_starts) ? ` · ${int(evidence.smoke_starts)} default starts smoke-tested · ${int(evidence.unheld_tasks)} tasks with a ready mode off hold` : '';
  const sPart = ns !== null ? `, ${plural(ns, 'seed')} ${x?.id ? 'ready' : 'reported by suites'}${checks}` : '';
  return `${int(r.task_ready)}/${int(r.tasks)} tasks ready, ${int(r.oracle_ready)}/${int(r.tasks)} oracle ready${sPart}${r.oracle_carried > 0 ? ` (${int(r.oracle_carried)} ${CARRIED})` : ''}${r.labelled < r.tasks ? ` (${int(r.tasks - r.labelled)} not labelled)` : ''}`;
};
const robotsLine = (rs) => (rs.length > 1 ? `${rs[0]} and ${rs.length - 1} more` : rs[0] || '');
const nameTag = (b, sim) => (b === 'sirua-tb' ? '<span class="name-tag"><i aria-hidden="true">✦</i>task builder</span>' : sim.port ? '<span class="name-tag port"><i aria-hidden="true">✦</i>MuJoCo 4 port</span>' : '');

function behaviorPanel(s, tasks = null) {
  if (s?.id !== 'behavior-1k') return '';
  const r = s.readiness, e = SEEDS?.benches?.[s.id];
  if (!r?.tasks || !Number.isFinite(e?.smoke_starts)) return '';
  const metrics = [['Task ready', `${int(r.task_ready)}/${int(r.tasks)}`],
    ['Oracle ready', `${int(r.oracle_ready)}/${int(r.tasks)}`], ['Seed ready', int(e.seeds_ready)]];
  const detail = tasks && groupModes(tasks);
  const byMode = (m) => detail.filter((g) => g.rep.readiness?.modes?.[m]?.ready === true).length;
  const examples = detail?.filter((g) => taskSeeds(g.rep) > 0).map(({ rep: t }) =>
    `<a class="link" href="${esc(taskUrl(t._sp, t))}">${esc(shortTitle(t.title))}</a>`);
  const both = detail && byMode('standard') + byMode('privileged') - r.task_ready;
  return `<section class="behavior-status" id="behavior-readiness" aria-label="BEHAVIOR-1K readiness">
    <div class="behavior-label">${detail ? 'Activity readiness' : `<a class="link" href="${esc(unifiedSuiteUrl(s.id))}">BEHAVIOR-1K ↗</a>`}</div>
    <dl>${metrics.map(([label, count]) => `<div><dt>${label}</dt><dd>${count}</dd></div>`).join('')}</dl>
    <p>${detail ? `${int(both)} activities are ready in both modes, ${int(byMode('standard') - both)} in Standard only and ${int(byMode('privileged') - both)} in Privileged only. ` : ''}Each activity counts once. One ready mode is enough; Standard is preferred.</p>
    <p>${int(e.smoke_starts)} default starts passed the 300-step smoke check. ${int(e.unheld_tasks)} activities have a ready mode available for evaluation. Only a scripted success with a negative no-op check counts toward seed readiness.${examples?.length ? ` Verified: ${examples.join(', ')}.` : ''}</p>
    ${detail ? `<p>${int(r.tasks - r.task_ready)} activities still need a ready mode. A smoke check confirms that the scene runs, not that the robot can solve the task.</p>` : ''}
  </section>`;
}

function suiteCard(site, cov, s, o = {}) {
  const c = coverOf(cov, s.coverSp, s.id);
  const sim = simOf(site, s.id, s.sims || []);
  const b = bench(site, s.id);
  return `<a class="suite-card" href="${esc(o.href || unifiedSuiteUrl(s.id))}">
    <div class="media">${c ? `${img(c.imgUrl, benchCode(site, s.id))}<video muted loop playsinline preload="none" data-src="${esc(c.videoUrl)}" aria-hidden="true"></video>` : placeholder(benchCode(site, s.id))}${o.tag ?? ''}</div>
    <div class="body"><h4>${esc(benchName(site, s.id))}${nameTag(s.id, sim)}${h100Tag(s.h100)}</h4><p>${esc(b.blurb || s.subsets.join(' · '))}</p>
      <div class="meta">${o.meta ?? `${plural(s.tasks, 'task')} · ${int(s.with_video)} with video · ${int(s.with_log)} with logs${s.robots.length ? ` · ${esc(robotsLine(s.robots))}` : ''}`}</div>${rdLine(s) ? `<div class="meta rd-line" title="${esc(SEEDS?.benches?.[s.id]?.note || RD_SEED_TITLE)}">${esc(rdLine(s))}</div>` : ''}</div></a>`;
}

function hoverPlay(cards) {
  const canHover = matchMedia('(hover: hover) and (pointer: fine)'), still = matchMedia('(prefers-reduced-motion: reduce)');
  cards.forEach((a) => {
    const v = $('video[data-src]', a);
    if (!v) return;
    let timer = 0, over = false;
    const stop = () => { over = false; clearTimeout(timer); a.classList.remove('playing'); v.pause(); };
    a.addEventListener('pointerenter', (e) => {
      if (e.pointerType === 'touch' || !canHover.matches || still.matches) return;
      over = true;
      timer = setTimeout(() => {
        if (!v.src) v.src = v.dataset.src;
        v.play().then(() => { if (over) a.classList.add('playing'); else v.pause(); }).catch(() => a.classList.remove('playing'));
      }, 150);
    });
    a.addEventListener('pointerleave', stop);
    a.addEventListener('pointercancel', stop);
    v.addEventListener('error', () => a.classList.remove('playing'));
  });
}

function headWall(site, cov) {
  const head = $('.page-head');
  if (!head || innerWidth < 760) return;
  const seen = new Set();
  const tiles = [];
  for (const sp of DATA_BUCKETS) {
    for (const b of Object.keys(cov?.covers?.[sp] || {})) {
      if (!seen.has(b) && coverOf(cov, sp, b)) { seen.add(b); tiles.push([sp, b]); }
    }
  }
  if (tiles.length < 6) return;
  const still = STILL;
  let seed = [...PAGE].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);
  const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 2 ** 32);
  const pool = tiles.map((t) => [rnd(), t]).sort((a, b) => a[0] - b[0]).map((x) => x[1]);
  while (pool.length < 30) pool.push(...pool.slice(0, 30 - pool.length));
  const n = 6;
  const tile = ([sp, b]) => `<a class="wt" href="${esc(unifiedSuiteUrl(b))}" tabindex="-1"><img src="${esc(coverOf(cov, sp, b).imgUrl)}" alt="" loading="lazy" decoding="async">
    <span class="tag">${esc(benchCode(site, b))}</span><span class="ttl">${esc(benchName(site, b))}</span></a>`;
  const durs = [150, 124, 168, 136, 176, 118];
  head.insertAdjacentHTML('afterbegin', `<div class="head-paper" aria-hidden="true"></div><div class="head-deco" aria-hidden="true">
    <div class="wall head-wall${still ? ' paused' : ''}">${Array.from({ length: n }, (_, i) => {
      const html = pool.filter((_, k) => k % n === i).map(tile).join('');
      return `<div class="wall-col${i % 2 ? ' down' : ''}" style="--dur:${durs[i]}s;--delay:-${((i * 37) % 100) / 100 * durs[i]}s">${html}${html}</div>`;
    }).join('')}</div></div>`);
  const wall = $('.head-wall', head);
  const clear = () => {
    const r = document.createRange();
    const right = Math.max(0, ...$$('h1, .lede, .lead, .kicker', head).map((el) => { r.selectNodeContents(el); return r.getBoundingClientRect().right; }));
    head.style.setProperty('--clear', `${Math.round(right + 48)}px`);
  };
  clear();
  addEventListener('resize', clear);
  document.fonts?.ready.then(clear);
  new IntersectionObserver(([e]) => wall.classList.toggle('paused', still || !e.isIntersecting)).observe(head);
}

const app = () => $('#app');
function notFound(what, back) {
  document.title = 'Not found · EFE-RL Tasks';
  app().innerHTML = `<header class="page-head"><p class="kicker">404</p><h1>Not in the task pool</h1><p class="lede">${what}</p>
    <div class="cta" style="display:flex;flex-wrap:wrap;gap:10px;margin-top:26px"><a class="btn primary" href="${esc(back)}">Go back up <span class="arr">→</span></a><a class="btn" href="${url()}">Home</a></div></header><section class="section"></section>`;
}

/* --------------------------------------------------------------------------------------------- suites (unified pool, no train/dev/test splits) */

function suitesPage(site, cov) {
  const unified = mergeSuites(site, cov);
  unified.sort((a, b) => (!!coverOf(cov, b.coverSp, b.id) - !!coverOf(cov, a.coverSp, a.id)) || benchName(site, a.id).localeCompare(benchName(site, b.id)));
  const totalTasks = unified.reduce((n, s) => n + s.tasks, 0);
  const totalRd = unified.reduce((acc, s) => ({
    tasks: acc.tasks + s.readiness.tasks,
    labelled: acc.labelled + s.readiness.labelled,
    task_ready: acc.task_ready + s.readiness.task_ready,
    oracle_ready: acc.oracle_ready + s.readiness.oracle_ready,
    oracle_carried: acc.oracle_carried + s.readiness.oracle_carried,
  }), { tasks: 0, labelled: 0, task_ready: 0, oracle_ready: 0, oracle_carried: 0 });
  const totalSeeds = Number.isFinite(SEEDS?.total_seeds_ready) ? SEEDS.total_seeds_ready : null;
  $('#home-lede').textContent = `Unified pool of ${int(unified.length)} robot benchmarks (${int(totalTasks)} tasks${totalSeeds !== null ? `, ${int(totalSeeds)} seeds reported by suites` : ''}, no train/dev/test split): Embodied First Exam tasks, CPU MuJoCo 4 ports, Newton ports, and EFE-RL's task builder. Open a suite for its tasks, and a task for its instruction, scripted-oracle video and run logs.`;
  headWall(site, cov);
  $('#chips').innerHTML = `<a class="chip" href="#all-suites">All suites · ${int(unified.length)}</a><a class="chip" href="${url('mj4-pool/')}">MuJoCo 4 Expansion ↗</a><a class="chip" href="#about">About</a>`;
  $('#suites').innerHTML = `${behaviorPanel(unified.find((s) => s.id === 'behavior-1k'))}<div class="suite-group" id="all-suites">
    <h3 class="sg-head">All benchmark suites<small>${plural(unified.length, 'suite')} · ${plural(totalTasks, 'task')}${rdLine({ readiness: totalRd }, totalSeeds) ? ` · ${esc(rdLine({ readiness: totalRd }, totalSeeds))}` : ''}</small></h3>
    <p class="sg-note">All benchmarks are presented in a single unified pool without train, dev, or test partitions. Admission bar: runnable on CPU + H100/B200 compute GPUs (no RT-core dependency).</p>
    <div class="suite-grid">${unified.map((s) => suiteCard(site, cov, s)).join('')}</div></div>`;
  hoverPlay($$('.suite-card'));
  if (site.prototype) $('#proto')?.removeAttribute('hidden');
  if (location.hash) document.getElementById(dec(location.hash.slice(1)))?.scrollIntoView();
}

/** Legacy URLs (/train/, /dev/, /test/, suite/?split=&id=) -> unified suite or suites home. */
async function legacyRedirect(site) {
  const sp = Q.get('split') || (DATA_BUCKETS.includes(SEGS[0]) ? SEGS[0] : '');
  const id = Q.get('id') || Q.get('suite') || (sp === SEGS[0] ? SEGS[1] : '') || '';
  const task = Q.get('task') || (sp === SEGS[0] ? SEGS.slice(2).join('/') : '') || '';
  if (task && sp) {
    const t = (await getJSON(`data/tasks-${sp}.json`).catch(() => [])).find((x) => x.id === task);
    if (t) { location.replace(taskUrl(sp, t)); return; }
  }
  if (id) { location.replace(unifiedSuiteUrl(id)); return; }
  location.replace(url('suites/'));
}

/* --------------------------------------------------------------------------------------------- level 2: unified suite */

async function suitePage(site, cov) {
  const id = SUITE;
  const unified = mergeSuites(site, cov);
  const s = unified.find((x) => x.id === id);
  if (!s) return notFound(`There is no suite <code>${esc(id || SEGS[1] || '')}</code>.`, url('suites/'));
  const loaded = await Promise.all(s.buckets.map((sp) => getJSON(`data/tasks-${sp}.json`).then((rows) => rows.filter((t) => t.bench === id).map((t) => Object.assign(t, { _sp: sp })))));
  const tasks = loaded.flat();
  const b = bench(site, id), c = coverOf(cov, s.coverSp, id);
  const sim = simOf(site, id, s.sims);
  const coverTask = c && tasks.find((t) => t.id === c.task && t._sp === s.coverSp);
  document.title = `${benchName(site, id)} · EFE-RL Tasks`;
  const modeCount = MODES.map((m) => [m, tasks.filter((t) => t.mode === m).length]).filter(([, n]) => n);
  const facts = [
    ['Simulator', `${esc(sim.main)}${sim.sub ? `<br><span class="dim">${esc(sim.sub)}</span>` : ''}`],
    ['Robot', esc(s.robots.join(', '))],
    ['Modes', modeCount.map(([m, n]) => `${modePill(m)} <span class="dim">${n}</span>`).join(' ')],
    ['Tasks', `${plural(s.tasks, 'task')} · ${int(s.with_video)} with video · ${int(s.with_log)} with logs`],
    rdLine(s) ? ['Readiness', `<b>${esc(rdLine(s))}</b>${id === 'behavior-1k' ? '<br>One ready mode per activity is enough. Standard is preferred; Privileged also counts. Oracle readiness requires a scripted pass in a ready mode.' : ''}`] : null,
    ['Subsets', esc(s.subsets.join(' · '))],
    s.h100 ? ['GPU', esc(H100_NOTE)] : null,
    ['Cover', coverTask ? `${esc(KIND[c.kind] || c.kind)} video of <a class="link" href="${esc(taskUrl(coverTask._sp, coverTask))}">${esc(shortTitle(coverTask.title))}</a>` : '<span class="dim">no video yet</span>'],
  ].filter(Boolean);
  const hfLink = HF?.repo && s.with_video ? `<a class="btn small lk" href="https://huggingface.co/datasets/${esc(HF.repo)}" target="_blank" rel="noopener">Videos on Hugging Face ↗</a>` : '';
  app().innerHTML = `<header class="page-head" id="suite-head"><div class="suite-hero"><div>
      ${crumbs([['Suites', url('suites/')], [benchName(site, id)]])}
      <p class="kicker">${codeMark(site, id)} &nbsp;unified benchmark suite${sim.port ? ' · MuJoCo 4 port' : ''}</p>
      <h1 style="margin:10px 0 0;font:800 clamp(40px,5.6vw,76px)/.95 var(--display);letter-spacing:-.035em">${esc(benchName(site, id))}</h1>
      <p class="lead" style="margin:16px 0 0;font-size:18px;color:var(--ink-2)">${esc(b.blurb || '')}</p>
      <p class="desc">${nameTag(id, sim)}${h100Tag(s.h100)} ${plural(s.tasks, 'task')} of ${esc(benchName(site, id))} in the unified pool: ${esc(s.subsets.join('; '))}. Each task runs in ${modeCount.length === 1 ? `one mode, ${esc(modeCount[0][0])}` : `the modes ${esc(modeCount.map(([m]) => m).join(', '))}`}; its page shows its instruction, its facts and, where one is on record, a video and the logs of its reference run.</p>
      ${behaviorPanel(s, tasks)}
      ${hfLink ? `<div class="link-list">${hfLink}</div>` : ''}
    </div><div>
      <div class="cover frame">${c ? `<video src="${esc(c.videoUrl)}" poster="${esc(c.imgUrl)}" muted loop${STILL ? ' controls' : ' autoplay'} playsinline preload="metadata" data-ph="${esc(benchCode(site, id))}"></video>` : placeholder(benchCode(site, id))}</div>
      <table class="facts-table"><tbody>${facts.map(([k, v]) => `<tr><th>${k}</th><td>${v}</td></tr>`).join('')}</tbody></table>
    </div></div></header>
    <section class="section band"><div class="sec-head"><div class="sec-title"><h2>Tasks</h2><p>${plural(groupModes(tasks).length, 'task')} (${int(tasks.length)} mode dirs)${rdLine(s) ? ` · <b>${esc(rdLine(s))}</b>` : ''} · open one for its video, instruction, facts and run logs</p></div></div>
      <div class="suite-tfilters" id="toolbar"></div><div id="tasks"></div></section>`;
  taskGrid(site, tasks);
}

function taskCard(site, spId, g, extra = '') {
  const t = g.rep, sp = t._sp || spId, m = mediaOf(sp, t);
  return `<a class="task-card" href="${esc(taskUrl(sp, t))}">
    <div class="media">${m ? `${img(m.posterUrl, benchCode(site, t.bench))}<video muted loop playsinline preload="none" data-src="${esc(m.videoUrl)}" aria-hidden="true"></video><span class="watch-mark k-${esc(m.kind)}">▶ ${esc(KIND[m.kind])}</span>` : placeholder('', 'no video yet')}${codeMark(site, t.bench)}${t.h100 ? '<span class="core-mark h100" title="' + esc(H100_NOTE + (t.h100_via === 'twin' ? ' Verified via its standard twin.' : '')) + '">H100</span>' : ''}</div>
    <div class="body"><h4 title="${esc(t.title)}">${esc(shortTitle(t.title))}</h4><p class="t-sentence">${esc(t.sentence)}</p>
      <div class="t-pills">${readyPills(g.members.find((x) => x.readiness) || t)}${g.members.length > 1 ? `<span class="pill" title="Modes available">${modesLine(g.members)}</span>` : modePill(t.mode)}${Array.isArray(t.badges) ? badgePills(t) : (t.nop_pending === true ? '<span class="pill fail" title="Validation incomplete: the no-op (do-nothing) check is still pending">nop pending</span>' : '')}${t.has_log ? '<span class="pill log">log</span>' : ''}${rolloutOf(sp, t) ? `<span class="pill base" title="${esc(BASE_LABEL)}">base: ${rolloutOf(sp, t).verdict}</span>` : ''}${t.variant_of ? '<span class="pill dash">variant</span>' : ''}${extra}</div></div></a>`;
}

function taskGrid(site, modeDirs) {
  const tasks = groupModes(modeDirs);
  const modes = MODES.filter((m) => modeDirs.some((t) => t.mode === m));
  const subsets = [...new Set(tasks.map((t) => t.subset_label).filter(Boolean))].sort();
  const nVid = tasks.filter((t) => t.members.some((x) => mediaOf(x._sp, x))).length;
  const pick = (k, ok) => { const v = Q.get(k) || ''; return ok.includes(v) ? v : ''; };
  const state = { q: Q.get('q') || '', mode: modes.length > 1 ? pick('mode', modes) : '', video: nVid && nVid < tasks.length ? pick('video', ['1', '0']) : '',
    subset: subsets.length > 1 ? pick('subset', subsets) : '', limit: 60 };
  const seg = (k, label, opts) => `<div class="seg lb-set" role="group" aria-label="${label}" data-k="${k}">${opts.map(([v, l]) => `<button type="button" data-v="${esc(v)}" aria-pressed="${state[k] === v}"${state[k] === v ? ' class="on"' : ''}>${esc(l)}</button>`).join('')}</div>`;
  const tb = $('#toolbar');
  tb.innerHTML = `<input class="rl-search" type="search" placeholder="Search ${plural(tasks.length, 'task')}: title, instruction, robot" value="${esc(state.q)}" data-f="q" aria-label="Search the tasks">
    ${modes.length > 1 ? seg('mode', 'Mode', [['', `All · ${tasks.length}`], ...modes.map((m) => [m, `${m} · ${tasks.filter((t) => t.members.some((x) => x.mode === m)).length}`])]) : ''}
    ${nVid && nVid < tasks.length ? seg('video', 'Video', [['', 'Any'], ['1', `Video · ${nVid}`], ['0', `None · ${tasks.length - nVid}`]]) : ''}
    ${subsets.length > 1 ? `<select class="lb-select" data-f="subset" aria-label="Subset"><option value="">All subsets</option>${subsets.map((x) => `<option value="${esc(x)}">${esc(x)}</option>`).join('')}</select>` : ''}
    <span class="tf-note" aria-live="polite"></span>`;
  if (subsets.length > 1) $('select[data-f="subset"]', tb).value = state.subset;
  let typing = 0;
  tb.addEventListener('input', (e) => {
    const k = e.target.dataset.f;
    if (!k) return;
    state[k] = e.target.value; state.limit = 60;
    clearTimeout(typing);
    if (k === 'q') typing = setTimeout(draw, 150); else draw();
  });
  tb.addEventListener('click', (e) => {
    const b = e.target.closest('.seg button');
    if (!b) return;
    state[b.parentElement.dataset.k] = b.dataset.v; state.limit = 60;
    clearTimeout(typing);
    $$('button', b.parentElement).forEach((x) => { x.classList.toggle('on', x === b); x.setAttribute('aria-pressed', String(x === b)); });
    draw();
  });
  const HAY = new Map(tasks.map((t) => [t, [...t.members.map((x) => x.id), t.title, t.sentence, t.family, t.robot, t.subset_label].filter(Boolean).join(' ').toLowerCase()]));
  const match = (t) => (!state.mode || t.members.some((x) => x.mode === state.mode)) && (!state.subset || t.subset_label === state.subset)
    && (!state.video || String(+t.members.some((x) => mediaOf(x._sp, x))) === state.video)
    && (!state.q || state.q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => HAY.get(t).includes(w)));
  const card = (g) => taskCard(site, g.rep._sp, g);
  function draw() {
    const hits = tasks.filter(match);
    const box = $('#tasks');
    box.innerHTML = hits.length ? `<div class="task-grid">${hits.slice(0, state.limit).map(card).join('')}</div>`
      + (hits.length > state.limit ? `<div class="load-more"><button class="btn" type="button" data-more>Show ${Math.min(60, hits.length - state.limit)} more of ${int(hits.length - state.limit)}</button></div>` : '')
      : '<div class="empty-state">No task matches these filters.</div>';
    $('.tf-note', tb).textContent = `${int(hits.length)} of ${plural(tasks.length, 'task')}.`;
    $('[data-more]', box)?.addEventListener('click', () => { state.limit += 60; draw(); });
    hoverPlay($$('.task-card', box));
    const u = new URL(location.href);
    for (const k of ['q', 'mode', 'video', 'subset']) state[k] ? u.searchParams.set(k, state[k]) : u.searchParams.delete(k);
    setUrl(u);
  }
  draw();
}

/* --------------------------------------------------------------------------------------------- level 3: a task */

async function taskPage(site) {
  if (!TASKQ) { location.replace(url('suites/')); return; }
  if (!SPLIT || !SUITE || !TASK) return notFound(`There is no task <code>${esc(TASKQ)}</code>.`, SUITE ? unifiedSuiteUrl(SUITE) : url('suites/'));
  const [all, media] = await Promise.all([getJSON(`data/tasks-${SPLIT}.json`), getJSON('data/media.json').catch(() => ({}))]);
  const index = new Map(all.map((t) => [t.id, t]));
  const t = index.get(TASK);
  if (!t || t.bench !== SUITE) return notFound(`There is no task <code>${esc(TASK)}</code> in ${esc(benchName(site, SUITE))}.`, unifiedSuiteUrl(SUITE));
  document.title = `${t.title} · ${benchName(site, t.bench)} · EFE-RL Tasks`;
  const link = (id) => { const x = index.get(id); return x ? `<a class="link" href="${esc(taskUrl(SPLIT, x))}"><span class="mono">${esc(id)}</span></a>` : `<span class="mono">${esc(id)}</span>`; };
  const siblings = all.filter((x) => x.bench === SUITE);
  const i = siblings.indexOf(t), prev = siblings[i - 1], next = siblings[i + 1];
  const m = mediaOf(SPLIT, t);
  const info = m ? media[m.video] || {} : {};
  const sped = info.x > 1.05 ? ` · sped up ${Number(info.x)}×` : '';
  const facts = [
    ['Suite', `${codeMark(site, t.bench)} <a class="link" href="${esc(unifiedSuiteUrl(t.bench))}">${esc(benchName(site, t.bench))}</a>`],
    ['Robot', esc(t.robot || '')],
    ['Simulator', svcLabels(site).includes(t.simulator) ? `${esc(t.simulator)}${(() => { const o = originalLine(site, t); return o ? `<br><span class="dim">${esc(o)}</span>` : ''; })()}` : esc(t.simulator || '')],
    ['Originally', (() => { const h = HF?.originals?.[SPLIT]?.[t.id]; return t.original && h && h.video
      ? `<a class="link" href="${esc(HF.base + h.video)}">${esc(t.original.label || 'originally (oracle video)')}</a>` : ''; })()],
    ['Readiness', (() => { const ms = rdModes(t), ns = taskSeeds(t); return ms.length ? `task ready ${t.readiness.task_ready === true ? '✓' : '✗'} · oracle ready ${t.readiness.oracle_ready === true ? '✓' : '✗'}${ns !== null ? ` · ${plural(ns, 'seed')} ready` : ''}<br>${ms.map((m) => `<span class="dim">${esc(m)}:</span> ready ${t.readiness.modes[m].ready === true ? '✓' : '✗'}, own oracle ${t.readiness.modes[m].oracle === true ? '✓' : '✗'}${t.readiness.modes[m].oracle === true && t.readiness.modes[m].tier === 'carried' ? ` <span class="dim">(${esc(CARRIED)})</span>` : ''}`).join('<br>')}` : ''; })()],
    ['Mode', modePill(t.mode)],
    ['Modes', (() => { const sib = all.filter((x) => x.bench === t.bench && baseOf(x.id) === baseOf(t.id)); return sib.length > 1
      ? MODES.filter((m) => sib.some((x) => x.mode === m)).map((m) => { const x = sib.find((y) => y.mode === m); return x.id === t.id
        ? `<b>${esc(m)} ✓</b>` : `<a class="link" href="${esc(taskUrl(SPLIT, x))}">${esc(m)} ✓</a>`; }).join(' · ') : ''; })()],
    ['Reference solution', esc({ full: 'Full: the oracle solves it', partial: 'Partial: the oracle reaches part of the goal', none: 'None' }[t.oracle] || t.oracle || '')],
    ['Subset', t.subset_label || t.subset ? `${esc(t.subset_label || '')} <span class="mono dim">(${esc(t.subset || '')})</span>` : ''],
    ['Family', t.family ? `<span class="mono">${esc(t.family)}</span>` : ''], ['Skill', esc(t.skill || '')],
    ['Group', t.group ? `<span class="mono">${esc(t.group)}</span>` : ''],
    ['Variant of', t.variant_of ? link(t.variant_of) : ''], ['Mode twin', t.twin ? link(t.twin) : ''],
    ['Licence', typeof t.licence === 'string' ? esc(t.licence) : ''],
    ['Seeds', Array.isArray(t.seeds) && t.seeds.length ? `${t.seeds.length} validated seeds: <span class="mono">${esc(t.seeds.join(', '))}</span>` : ''],
    ['Eval lists', (t.lists || []).map((l) => `<span class="pill">${esc(l)}</span>`).join(' ')],
    ['GPU', t.h100 ? esc(H100_NOTE) + (t.h100_via === 'twin' ? ' Verified via its standard twin (byte-identical instance).' : '') : ''],
    ['Task id', `<span class="mono">${esc(t.id)}</span>`],
  ].filter(([, v]) => v);
  const step = (x, dir) => (x ? `<a class="btn small" href="${esc(taskUrl(SPLIT, x))}">${dir === 'prev' ? '← ' : ''}${esc(shortTitle(x.title))} · ${esc(x.mode)}${dir === 'next' ? ' →' : ''}</a>` : '');
  app().innerHTML = `<article class="task-page">
    ${crumbs([['Suites', url('suites/')], [benchName(site, t.bench), unifiedSuiteUrl(t.bench)], [shortTitle(t.title)]])}
    <div class="drawer-top"><span class="label">${codeMark(site, t.bench)} ${esc(benchName(site, t.bench))} · task${t.h100 ? ` <span class="core-mark h100" title="${esc(H100_NOTE)}">runs on H100${t.h100_via === 'twin' ? ' · verified via standard twin' : ''}</span>` : ''}</span></div>
    <h1 class="task-title">${esc(t.title)}</h1><p class="sentence">${esc(t.sentence)}</p>
    <div class="t-pills" style="margin-top:12px">${readyPills(t)}${modePill(t.mode)}${Array.isArray(t.badges) ? badgePills(t) : (t.nop_pending === true ? '<span class="pill fail" title="Validation incomplete: the no-op (do-nothing) check is still pending">nop pending</span>' : '')}${m ? `<span class="pill">${esc(KIND[m.kind])} video</span>` : '<span class="pill">no video yet</span>'}${t.has_log ? '<span class="pill log">run log</span>' : ''}</div>
    ${m ? `<div class="media"><video src="${esc(m.videoUrl)}" poster="${esc(m.posterUrl)}" controls muted loop${STILL ? '' : ' autoplay'} playsinline preload="metadata" data-ph="${esc(benchCode(site, t.bench))}"></video></div>
      <p class="vlabel"><b>${esc(KIND[m.kind])}</b>${m.verdict ? ` · verifier: <b>${esc(m.verdict)}</b>` : ''}${esc(sped)} · ${esc(m.label)}${info.src_s && info.x > 1.05 ? ` (${Number(info.src_s)} s shown in ${Number(info.s)} s)` : ''}.${HF?.tree ? ` <a class="link" href="${esc(hfFolder(SPLIT, t.bench))}" target="_blank" rel="noopener">View on Hugging Face ↗</a>` : ''}</p>`
      : `<div class="media novideo">${placeholder(benchCode(site, t.bench), 'no video for this task yet')}</div>`}
    ${(() => { const ro = rolloutOf(SPLIT, t); return ro ? `<section class="rl-rollout" aria-label="Base model rollout">
      <h3>Base model rollout <span class="pill ${ro.verdict === 'success' ? 'log' : 'fail'}">verifier: ${ro.verdict}</span></h3>
      <p class="rl-rollout-label">${esc(BASE_LABEL)}</p>
      <div class="media"><video src="${esc(ro.videoUrl)}" poster="${esc(ro.posterUrl)}" controls muted loop playsinline preload="none" data-ph="${esc(benchCode(site, t.bench))}"></video></div>
      <p class="vlabel">The base model's attempt in this task, as the verifier graded it (${ro.verdict}). Its logs are below, redacted.</p></section>` : ''; })()}
    ${(() => { const op = opusOf(SPLIT, t); return op ? `<section class="rl-rollout" aria-label="${esc(op.name)} rollout">
      <h3>${esc(op.name)} rollout <span class="pill ${op.verdict === 'success' ? 'log' : 'fail'}">verifier: ${op.verdict}</span></h3>
      <p class="rl-rollout-label">${esc(op.label)}</p>
      <div class="media"><video src="${esc(op.videoUrl)}" poster="${esc(op.posterUrl)}" controls muted loop playsinline preload="none" data-ph="${esc(benchCode(site, t.bench))}"></video></div>
      <p class="vlabel">${esc(op.name)}'s attempt in this task, from the Embodied First Exam evaluation pool, as the verifier graded it (${op.verdict}). Its tool calls are below, redacted.</p></section>` : ''; })()}
    <h3>About the task</h3><table class="facts-table"><tbody>${facts.map(([k, v]) => `<tr><th>${k}</th><td>${v}</td></tr>`).join('')}</tbody></table>
    <div id="detail"><p class="watch-run wait"><span class="spin" aria-hidden="true"></span>Loading the instruction and logs…</p></div>
    <div class="link-list task-steps">${step(prev, 'prev')}<a class="btn small primary" href="${esc(unifiedSuiteUrl(t.bench))}">All tasks of ${esc(benchName(site, t.bench))} <span class="arr">→</span></a>${step(next, 'next')}</div>
  </article>`;
  if (SUITE === 'behavior-1k' && !t.detail) {
    $('#detail').remove();
    return;
  }
  try {
    const d = await getGz(t.detail);
    $('#detail').innerHTML = `<h3>Instruction <small>(instruction.md, as the agent reads it)</small></h3><pre class="rl-pre">${esc(d.instruction)}</pre>
      ${d.description ? `<details class="rl-details"><summary>task.toml description</summary><p>${esc(d.description)}</p></details>` : ''}
      ${runBlock(d.run)}
      ${rolloutOf(SPLIT, t) && d.rollout_run ? rolloutBlock(d.rollout_run) : ''}
      ${opusOf(SPLIT, t) && d.opus_rollout_run ? opusBlock(d.opus_rollout_run, opusOf(SPLIT, t).name) : ''}
      <details class="rl-details"><summary>Provenance</summary><pre class="rl-pre">${esc(JSON.stringify(d.provenance, null, 1))}</pre></details>`;
  } catch (e) {
    $('#detail').innerHTML = `<p class="watch-run wait">The details could not be loaded (${esc(e.message)}).</p>`;
  }
}

function rolloutBlock(run) {
  if (!run || run.agent !== 'claude-code' || !String(run.origin || '').startsWith('base-run:') || run.redacted !== true) return '';
  const rw = run.reward || {};
  const keys = REWARD_KEYS.filter((k) => k in rw);
  return `<h3>Base model rollout logs <small>(redacted; an attempt, not a reference solution)</small></h3>
    ${keys.length ? `<table class="facts-table"><tbody>${keys.map((k) => `<tr><th>${esc(k)}</th><td class="mono">${esc(JSON.stringify(rw[k]))}</td></tr>`).join('')}</tbody></table>` : ''}
    ${run.verifier_stdout ? `<details class="rl-details"><summary>Verifier output</summary><pre class="rl-pre">${esc(run.verifier_stdout)}</pre></details>` : ''}
    ${run.agent_stdout ? `<details class="rl-details"><summary>Agent tool calls</summary><pre class="rl-pre">${esc(run.agent_stdout)}</pre></details>` : ''}`;
}

function opusBlock(run, name) {
  if (!run || !['claude-code', 'codex', 'pi-embodied'].includes(run.agent) || !String(run.origin || '').startsWith('opus-run:') || run.redacted !== true) return '';
  return `<h3>${esc(name)} rollout logs <small>(redacted; an attempt, not a reference solution)</small></h3>
    ${run.agent_stdout ? `<details class="rl-details"><summary>The agent's tool calls (first steps)</summary><pre class="rl-pre">${esc(run.agent_stdout)}</pre></details>` : ''}`;
}

const REWARD_KEYS = ['success', 'live_success', 'final_reward', 'reward', 'control_steps', 'calls', 'elapsed_s', 'ended_by', 'reason', 'graded_by_live', 'infra_error', 'sim_error'];
function runBlock(run) {
  if (run && (run.model || run.rollout || !['oracle', 'probe', 'nop', 'noop'].includes(run.agent))) run = null;
  if (!run) return '<h3>Run logs</h3><p class="dim">No oracle run of this task is on record yet.</p>';
  const rw = run.reward || {};
  const keys = REWARD_KEYS.filter((k) => k in rw);
  const ep = run.episode || [];
  const cols = ['t', 'ev', 'path', 'call', 'type', 'rows', 'control_steps', 'now_success', 'reason'];
  return `<h3>Run logs <small>(${esc(run.agent)} · ${esc(run.origin)})</small></h3>
    ${keys.length ? `<table class="facts-table"><tbody>${keys.map((k) => `<tr><th>${esc(k)}</th><td class="mono">${esc(JSON.stringify(rw[k]))}</td></tr>`).join('')}</tbody></table>` : ''}
    ${run.reward ? `<details class="rl-details"><summary>reward.json (verifier verdict, all fields)</summary><pre class="rl-pre">${esc(JSON.stringify(run.reward, null, 1))}</pre></details>` : ''}
    ${run.verifier_stdout ? `<details class="rl-details"><summary>Verifier output</summary><pre class="rl-pre">${esc(run.verifier_stdout)}</pre></details>` : ''}
    ${run.agent_stdout ? `<details class="rl-details"><summary>${run.agent === 'oracle' ? 'Oracle' : 'Agent'} output</summary><pre class="rl-pre">${esc(run.agent_stdout)}</pre></details>` : ''}
    ${ep.length ? `<details class="rl-details"><summary>Sim API calls (${int(ep.length)} events, seconds from start)</summary><div class="rl-scroll"><table class="rl-ep"><thead><tr>${cols.map((c) => `<th>${c}</th>`).join('')}</tr></thead><tbody>
      ${ep.map((e) => `<tr>${cols.map((c) => `<td>${e[c] === undefined || e[c] === null ? '' : esc(typeof e[c] === 'object' ? JSON.stringify(e[c]) : e[c])}</td>`).join('')}</tr>`).join('')}</tbody></table></div></details>` : ''}`;
}

/* --------------------------------------------------------------------------------------------- robo_rsi: unified fixed task set */

const ROBO_RSI_TITLE = 'robo_rsi';
const RR_BUCKET = { train: 'train', val: 'dev', test: 'test' };
const rrUrl = (b) => url(`robo_rsi/${b ? `?suite=${encodeURIComponent(b)}` : ''}`);

async function roboRsiPage(site, cov) {
  const man = await getJSON('robo_rsi/manifest.json');
  const tasks = Array.isArray(man.tasks) ? man.tasks : [];
  const suites = (Array.isArray(man.suites) ? man.suites : []).slice().sort((a, b) => benchName(site, a).localeCompare(benchName(site, b)));
  const tot = (b) => tasks.filter((r) => !b || r.suite === b).length;
  const rd = (b) => { const k = tot(b); return { readiness: { tasks: k, labelled: k, task_ready: k, oracle_ready: k } }; };
  const coverSp = (b) => DATA_BUCKETS.find((ssp) => coverOf(cov, ssp, b)) || 'train';
  const day = String(man.frozen_at || '').slice(0, 10);
  const note = `<p class="rl-note">Fixed unified task set (frozen ${esc(day)}, registry ${esc(String(man.registry_commit || '').slice(0, 10))}).
    Download: <a class="link" href="${esc(url('robo_rsi/manifest.json'))}">manifest.json</a> · <a class="link" href="${esc(url('robo_rsi/tasks.csv'))}">tasks.csv</a></p>`;
  const about = `<section class="section band" id="about"><div class="sec-head"><div class="sec-title"><h2>About this set</h2></div></div><div class="rl-prose">
      <p><b>Task ready</b>: every mode of the task (standard and privileged, and realtime where it has one) has a live form, not stale and not on hold, on MuJoCo 4.0.1 or Newton.</p>
      <p><b>Oracle ready</b>: every mode's ready form has its own oracle, a scripted solution that gets reward 1 on that form.</p>
      <p>${esc(man.verified || '')}</p></div></section>`;
  const id = Q.get('suite') || '';
  if (!id) {
    document.title = `${ROBO_RSI_TITLE} · EFE-RL Tasks`;
    app().innerHTML = `<header class="page-head"><p class="kicker">EFE-RL · ${esc(ROBO_RSI_TITLE)}</p><h1>${esc(ROBO_RSI_TITLE)}</h1>
      <p class="lede">${esc(plural(tot(''), 'task'))} across ${esc(suites.map((b) => benchName(site, b)).join(', '))}, all task ready and oracle ready in a single unified pool.</p>${note}</header>
      <section class="section tight"><div class="suite-group"><h3 class="sg-head">Suites<small>${plural(tot(''), 'task')} · ${plural(suites.length, 'suite')}</small></h3>
      <div class="suite-grid">${suites.map((b) => suiteCard(site, cov, { id: b, coverSp: coverSp(b), tasks: tot(b), subsets: [], robots: [], sims: [] },
        { href: rrUrl(b), tag: '', meta: esc(`${plural(tot(b), 'task')} · ${int(tot(b))}/${int(tot(b))} ready, ${int(tot(b))}/${int(tot(b))} oracle ready`) })).join('')}</div></div></section>${about}`;
    headWall(site, cov);
    hoverPlay($$('.suite-card'));
    return;
  }
  if (!suites.includes(id)) return notFound(`There is no suite <code>${esc(id)}</code> in ${esc(ROBO_RSI_TITLE)}.`, rrUrl(''));
  const rows = await Promise.all(DATA_BUCKETS.map((ssp) => getJSON(`data/tasks-${ssp}.json`)));
  const idx = Object.fromEntries(DATA_BUCKETS.map((ssp, i) => [ssp, new Map(rows[i].map((t) => [t.id, t]))]));
  const mine = tasks.filter((r) => r.suite === id);
  const ms = (r) => MODES.filter((m) => r.modes?.[m]);
  const rows_ = (r, ssp) => ms(r).map((m) => idx[ssp].get(r.modes[m].site_id)).filter(Boolean);
  const card = (r) => {
    const ssp = RR_BUCKET[r.split] || 'train';
    const rdy = { task_ready: true, oracle_ready: true, modes: Object.fromEntries(ms(r).map((m) => [m, { ready: true, oracle: true }])) };
    const found = rows_(r, ssp).map((x) => Object.assign(Object.create(x), { readiness: rdy, _sp: ssp }));
    const eng = [...new Set(ms(r).map((m) => r.modes[m].engine))].join(' · ');
    if (!found.length) return `<div class="task-card"><div class="media">${placeholder('', 'not listed')}${codeMark(site, r.suite)}</div><div class="body"><h4>${esc(r.task)}</h4><div class="t-pills">${readyPills({ readiness: rdy })}<span class="pill">${esc(eng)}</span></div></div></div>`;
    found.sort((a, b) => (!!mediaOf(ssp, b) - !!mediaOf(ssp, a)) || MODES.indexOf(a.mode) - MODES.indexOf(b.mode));
    return taskCard(site, ssp, Object.assign(Object.create(found[0]), { rep: found[0], members: found }), `<span class="pill" title="Simulator of the ready form">${esc(eng)}</span>`);
  };
  const b = bench(site, id), csp = coverSp(id), c = coverOf(cov, csp, id);
  const engines = [...new Set(mine.flatMap((r) => ms(r).map((m) => r.modes[m].engine)))];
  const robots = [...new Set(mine.flatMap((r) => rows_(r, RR_BUCKET[r.split] || 'train').map((x) => x.robot)).filter(Boolean))];
  const modeCount = MODES.map((m) => [m, mine.filter((r) => r.modes?.[m]).length]).filter(([, k]) => k);
  const facts = [
    ['Set', `<a class="link" href="${esc(rrUrl(''))}">${esc(ROBO_RSI_TITLE)}</a> <span class="dim">(fixed, frozen ${esc(day)})</span>`],
    ['Simulator', esc(engines.join(' · '))],
    ['Robot', esc(robots.join(', '))],
    ['Modes', modeCount.map(([m, k]) => `${modePill(m)} <span class="dim">${k}</span>`).join(' ')],
    ['Tasks', esc(plural(mine.length, 'task'))],
    ['Readiness', `<b>${esc(rdLine(rd(id)))}</b>`],
  ];
  document.title = `${benchName(site, id)} · ${ROBO_RSI_TITLE} · EFE-RL Tasks`;
  app().innerHTML = `<header class="page-head" id="suite-head"><div class="suite-hero"><div>
      ${crumbs([[ROBO_RSI_TITLE, rrUrl('')], [benchName(site, id)]])}
      <p class="kicker">${codeMark(site, id)} &nbsp;a suite of the ${esc(ROBO_RSI_TITLE)} set</p>
      <h1 style="margin:10px 0 0;font:800 clamp(40px,5.6vw,76px)/.95 var(--display);letter-spacing:-.035em">${esc(benchName(site, id))}</h1>
      <p class="lead" style="margin:16px 0 0;font-size:18px;color:var(--ink-2)">${esc(b.blurb || '')}</p>
      <p class="desc">${esc(plural(mine.length, 'task'))} of ${esc(benchName(site, id))}, each both task ready and oracle ready. Open a task for its video, instruction, facts and run logs.</p>
      <div class="link-list"><a class="btn small lk" href="${esc(unifiedSuiteUrl(id))}">Full ${esc(benchName(site, id))} suite <span class="arr">→</span></a></div>
    </div><div>
      <div class="cover frame">${c ? `<video src="${esc(c.videoUrl)}" poster="${esc(c.imgUrl)}" muted loop${STILL ? ' controls' : ' autoplay'} playsinline preload="metadata" data-ph="${esc(benchCode(site, id))}"></video>` : placeholder(benchCode(site, id))}</div>
      <table class="facts-table"><tbody>${facts.map(([k, v]) => `<tr><th>${k}</th><td>${v}</td></tr>`).join('')}</tbody></table>
    </div></div></header>
    <section class="section band"><div class="sec-head"><div class="sec-title"><h2>Tasks</h2><p>${plural(mine.length, 'task')}</p></div></div>
      <div class="task-grid">${mine.map(card).join('')}</div></section>`;
  hoverPlay($$('.task-card'));
}

/* --------------------------------------------------------------------------------------------- 404 / old URLs */

async function missingPage(site) {
  if (Q.get('split') || Q.get('task') || Q.get('suite') || Q.get('id')) return legacyRedirect(site);
  if (DATA_BUCKETS.includes(SEGS[0])) return legacyRedirect(site);
  if (SEGS[0] === 'suite' && SEGS[1]) return notFound(`There is no suite <code>${esc(SEGS[1])}</code>.`, url('suites/'));
  return notFound('This page is not part of the EFE-RL task pool. It may have moved.', url('suites/'));
}

/* --------------------------------------------------------------------------------------------- start */

(async () => {
  chrome();
  try {
    const [site, cov, hf, seeds] = await Promise.all([getJSON('data/site.json'), getJSON('data/covers.json').catch(() => ({})), getJSON('data/hf_media.json').catch(() => null), getJSON('data/seeds.json').catch(() => null)]);
    HF = hf;
    SEEDS = seeds;
    footer(site);
    if (PAGE === 'home' || PAGE === 'suites') suitesPage(site, cov);
    if (PAGE === 'suite') await suitePage(site, cov);
    if (PAGE === 'tasks') await taskPage(site);
    if (PAGE === 'robo_rsi') await roboRsiPage(site, cov);
    if (PAGE === 'legacy') await legacyRedirect(site);
    if (PAGE === 'missing') await missingPage(site);
  } catch (e) {
    const slot = $('#app') || $('main');
    if (slot) slot.insertAdjacentHTML('afterbegin', `<header class="page-head"><p class="rl-note">The data could not be loaded (${esc(e.message)}). Reload to try again.</p></header>`);
  }
})();
