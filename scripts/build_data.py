#!/usr/bin/env python3
"""Build the site's data from the efe-rl (formerly sirua) split registry, the task dirs, the efe-rsi suite lists and the run index.

  data/site.json              the splits, their suites (benchmarks) and eval lists, counts, build info
  data/tasks-<split>.json     one row per task: what it is (no model results on dev/test, ever)
  data/detail/<split>/<task>.json.gz   lazy: full instruction, task.toml facts, the run's condensed logs
  build/media_plan.json       (not in git) the videos to transcode: source -> media/<file>, for scripts/media.py

Video and log choice, per task, best first:
  1. an oracle run of the task itself (harbor trial, or a port's validation run)       kind=oracle
  1b. an EFE oracle run of the task from the EFE evaluation pool (--efe-pool FILE: public efe-sync videos)  kind=efe-pool-oracle
  2. the EFE official demo of the same EFE instance (EFE site data, MLL-Lab/embodied-exam-data)   kind=efe-demo
     (core tasks and EFE non-core tasks; a cpu_variant uses its original's)
  3. an oracle run of the task's mode twin (privileged <-> standard, same frozen instance)          kind=oracle-twin
  4. a no-op run (the initial scene, nothing moves)                                                kind=initial
  5. the EFE official demo of the EFE task this one was made from (another seed)                  kind=efe-demo-base
  6. never: a model run as the task's own video (the primary video is always oracle / probe / initial / demo)
  With --base-rollouts a task of any split also gets one labelled BASE-MODEL rollout (video + log) beside its primary
  video, from the approved base runs only (runs_index rows with base=True, see scripts/index_runs.py --base-runs).
  With --opus-rollouts a task may also get one labelled EFE-pool model rollout (--efe-pool FILE): Opus 5.5 where the pool has
  one, else another model's (POOL_MODELS: the only models with a label; any other model is left out), labelled with its model
  and harness:
  key opus_rollout / opus_rollout_run, kept public only if scripts/public_filter.py --opus-runs names an approved run
  (off by default: no file, or "approved": false, drops them all).
  No other model run is ever used. scripts/public_filter.py checks the same allowlist again. --limit N keeps N tasks per split (the prototype).

Usage: scripts/build_data.py --registry REG --efe ROOT --suites DIR --runs INDEX --efe-site DIR [--limit N] [--out .]
"""
from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import json
import os
import re
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

SPLITS = [('train', 'Train', 'train'), ('val', 'Dev', 'dev'), ('test', 'Test', 'test')]
SPLIT_NOTE = {
    'train': 'What RL, SFT and the task builder may learn from. Videos are oracle runs where one is on record, else the initial state.',
    'val': 'Held out for checkpoint and arm selection (aggregate scores only). Shown here: the task and its oracle or initial-state video; no model results.',
    'test': 'Held out, reported once at the end: EFE core tasks that run without RT cores, CPU-render variants and MuJoCo 4 ports of the RTX-only ones (RTX-only originals are not shown). Shown here: the task and its oracle, validation-probe or initial-state video; no model results.',
}
# the simulator a published task is shown on: the gate's image -> service result (decision 54), never the task's
# [metadata] simulator (migrated variants keep their parent's string)
SERVICE_LABEL = {'S1 mj4': 'MuJoCo 4.0.1', 'S2 newton': 'Newton 1.9 + MuJoCo-Warp 4.1', 'S3 isaac51': 'Isaac Sim 5.1',
                 'S4 sapien3': 'SAPIEN 3.0.3 (ManiSkill 3.0.1)', 'S5 topogym': 'RoboARC topogym (MuJoCo raster)'}
PENDING_LABEL = 'original simulator (migration pending)'   # decision 67: listed without a video, not on a service yet
GATE_NOTE = {
    'train': 'What RL, SFT and the task builder may learn from. Shown: the tasks that passed the publishing gate (validated, a scripted-oracle video, a final split); more follow as they qualify.',
    'val': 'Held out for checkpoint and arm selection (aggregate scores only). Shown: the tasks that passed the publishing gate, with their oracle video; no model results.',
    'test': 'Held out, reported once at the end. Shown: the EFE core tasks and LIBERO test tasks that passed the publishing gate, with their oracle video; no model results.',
}
SUBSET_LABEL = {
    'train:a': 'efe-train port (new seed of an EFE family)', 'train:b': 'task builder (EFE-RL)', 'train:b-v2': 'task builder v2',
    'train:b-env': 'task builder, new environments', 'train:b-div': 'task builder, diversified', 'train:c': 'EFE non-core task',
    'train:c+': 'EFE seed variant', 'val:a': 'efe-train port', 'val:b': 'task builder (held-out groups)', 'val:b-div': 'task builder, diversified',
    'val:c': 'EFE non-core task', 'val:v1_frozen': 'val v1 (frozen)', 'val:family_holdout': 'family hold-out',
    'val:family_holdout:new_bench': 'family hold-out, new benchmark', 'test': 'primary test (arm, fixed base)',
    'test_core_other': 'EFE core (other)', 'test_rtx': 'EFE core, RTX-only', 'test_optional': 'EFE core, optional',
    'cpu_variant': 'CPU-render variant of a core task', 'test_ext': 'LIBERO test task (PEAR / Fast-RUA protocol), clean seeds', 'mujoco_port': 'MuJoCo 4 port of an RTX-only core task',
}
MODES = ('standard', 'privileged', 'realtime')
# benchmarks that are not EFE suites (EFE suites take their name and code from the EFE site's data/exam.json)
EXTRA_BENCHES = {
    'sirua-tb': {'name': 'EFE-RL task builder', 'code': 'STB', 'blurb': 'Procedurally generated MuJoCo tasks from sirua\'s task builder (taskbuilder/).'},
    'robouniverse': {'name': 'RoboUniverse', 'code': 'RU', 'blurb': 'efe-train port of RoboUniverse scenes.'},
}
KIND_LABEL = {
    'oracle': 'Oracle run: the reference solution, replayed in the task\'s own simulator',
    'efe-demo': 'EFE official demo of this task instance (from the EFE site)',
    'efe-pool-oracle': 'EFE oracle run of this task (the reference solution, from the EFE evaluation pool)',
    'oracle-twin': 'Oracle run of the same frozen instance in the other mode',
    'initial': 'Initial state: a no-op run (nothing is commanded)',
    'probe': 'Initial state: a validation probe run (scripted test motions, not a solution)',
    'efe-demo-base': 'EFE official demo of the EFE task this one was made from (another seed or instance: the scene differs)',
    'nop-preview': 'Scene preview (no-action run): the task\'s scene on its simulator service with nothing commanded; not a solution',
    'model': 'MODEL ROLLOUT (not a reference solution): an agent\'s attempt from an eval run',
}


def resolve_task_path(p: str, efe: Path, efe_rl: Path | None) -> Path:
    """A registry task path: '@efe/<rel>' and 'tasks/<rel>' under the EFE checkout, '@<name>/<rel>' under the workspace dir
    efe-rl's efe_rl/paths.py LAYOUT names (efe-rl/data/<...>, the task builder's data/tasks), an absolute path as is.
    An unknown anchor raises (fail closed)."""
    if p.startswith('/'):
        return Path(p)
    if p.startswith('@'):
        anchor, rel = p[1:].split('/', 1)
        if anchor == 'efe':
            return Path(efe) / rel
        roots = {'ports': 'data/ports', 'train': 'data/train', 'train_work': 'data/train_work', 'variants': 'data/variants',
                 'v2': 'data/v2', 'runs': 'exps/runs', 'baseline': 'exps/baseline'}
        if efe_rl is not None and anchor in roots:
            return Path(efe_rl) / roots[anchor] / rel
        if efe_rl is not None and anchor == 'tb_data':
            return Path(efe_rl).parent / 'efe-rl-taskbuilder/data/tasks' / rel
        if efe_rl is not None and anchor == 'efe-rl':
            return Path(efe_rl) / rel
        raise SystemExit(f'task path {p}: anchor @{anchor} cannot be resolved (give --efe-rl)')
    return Path(efe) / p


def readiness_of(rdn: dict | None, sp: str, name: str, bench: str) -> dict | None:
    """Decision 87b: the task-level labels of the task this mode dir belongs to (the gate's readiness section): booleans
    and mode names only. Test: via the registry's core mode dir -> task map; train / dev: (benchmark, base name)."""
    if not rdn:
        return None
    if sp == 'test' or 'mode_dirs' in (rdn.get(sp) or {}):   # train / dev from numbers_all.py: row -> root task (owner 12-16)
        t = ((rdn.get(sp) or {}).get('mode_dirs') or {}).get(name)
        v = ((rdn.get(sp) or {}).get('tasks') or {}).get(t) if t else None
    else:
        v = ((rdn.get(sp) or {}).get('tasks') or {}).get(f"{bench}|{re.sub(r'-(standard|privileged|realtime)$', '', name)}")
    if not isinstance(v, dict):
        return None
    # tier (train / dev, lead 12-16): 'own' / 'recorded' / 'carried' for a mode with oracle, else absent
    # BEHAVIOR counts an activity once. A successful oracle must belong to
    # a ready mode; do not combine proof from two different modes.
    task_ready, oracle_ready = v['task_ready'] is True, v['oracle_ready'] is True
    if bench == 'behavior-1k':
        ready = [x for m, x in v['modes'].items() if m in ('standard', 'privileged') and x.get('ready') is True]
        task_ready = bool(ready)
        oracle_ready = any(x.get('oracle') is True for x in ready)
    return {'task_ready': task_ready, 'oracle_ready': oracle_ready,
            'modes': {m: {'ready': x.get('ready') is True, 'oracle': x.get('oracle') is True,
                          **({'tier': x['tier']} if x.get('oracle') is True and x.get('tier') in ('own', 'recorded', 'carried') else {})}
                      for m, x in sorted(v['modes'].items())}}


def norm(s: str) -> str:
    return re.sub(r'[^a-z0-9]', '', s.lower())


def mode_of(name: str, prov: dict) -> str:
    for m in MODES:
        if re.search(rf'-{m}(-mj)?$', name) or f'-{m}-' in name:
            return m
    return prov.get('mode') or 'standard'


def twin_of(name: str, mode: str) -> str | None:
    other = {'standard': 'privileged', 'privileged': 'standard'}.get(mode)
    return re.sub(rf'-{mode}$', f'-{other}', name) if other else None


def read_toml(p: Path) -> dict:
    try:
        return tomllib.loads(p.read_text())
    except Exception:
        return {}


def first_para(md: str) -> str:
    """The goal sentence: the first prose paragraph of instruction.md, after the headings."""
    lines, out = md.splitlines(), []
    for l in lines:
        s = l.strip()
        if not s:
            if out:
                break
            continue
        if s.startswith('#') or s.startswith('|') or s.startswith('```') or s.startswith('<'):
            if out:
                break
            continue
        out.append(s)
    t = ' '.join(out)
    return t[:600] + ('…' if len(t) > 600 else '')


def title_of(name: str, bench: str, readme: Path, instr: str) -> str:
    for src in (readme.read_text(errors='replace') if readme.is_file() else '', instr):
        m = re.search(r'^#\s+(.+)$', src, re.M)
        if m and len(m.group(1)) < 120:
            return m.group(1).strip()
    base = re.sub(r'-(standard|privileged|realtime)(-mj)?$', '', name)
    return base.replace('-', ' ')


MODE_IN_TITLE = re.compile(r'\s*\(\s*(?:standard|privileged|realtime)\s*\)', re.I)              # "pick-and-place (standard) · efe-train"
MODE_AT_END = re.compile(r'(?:\s*[-_·:|/—–]\s*|[-_])(?:standard|privileged|realtime)\s*$', re.I)   # id-style / "Task · standard" (review r41)


ABS_PATH = re.compile(r'file://[^\s)\'"]*|(?<![\w.@-])(?<!:/)(?<!://)(?:~[\w.-]*)?/[\w.-]+(?:/[\w.-]+)+/?')
# a whole absolute filesystem path: /mnt/..., host:/data/..., PATH=/a:/b, ~user/..., file:///...; not http(s) URLs or @anchors (review r45)


def plain_title(t: str | None) -> str:
    """owner 12-14: one row per task, so a title never carries its mode (the Modes field / mode pill shows it)."""
    t = MODE_AT_END.sub('', MODE_IN_TITLE.sub('', t or '').strip()).strip()
    return re.sub(r'\s*·\s*(?:·\s*)+', ' · ', t).strip(' ·')      # no "Foo · · Bar" / dangling "·" left behind


class EfeDemos:
    """The EFE site's per-instance demo videos (its data/tasks.json), found for a task dir by its name."""

    def __init__(self, site_dir: str | None):
        self.by_suite: dict[str, dict[str, dict]] = collections.defaultdict(dict)
        if site_dir and Path(site_dir, 'data/tasks.json').is_file():
            for t in json.load(open(Path(site_dir, 'data/tasks.json'))):
                t = {k: v for k, v in t.items() if k != 'results'}     # never carry the EFE site's model results
                self.by_suite[t['suite']][t['id']] = t

    def find(self, bench: str, name: str) -> dict | None:
        cands = self.by_suite.get(bench) or {}
        if not cands:
            return None
        stem = re.sub(r'-(standard|privileged|realtime)$', '', name)
        stems = [stem, re.sub(r'-i\d\d$', '', stem)]
        m = re.search(r'-i(\d\d)$', stem)
        pre = norm(bench)
        for s in stems:
            ns = norm(s)
            for k, t in cands.items():
                nk = norm(k)
                if ns == nk or ns == pre + nk:
                    return t
        # the instance suffix in the id (e.g. cabinet_pickup_i19), and prefix aliases (ese-, robopaint-oil-bathers -> oil_bathers)
        base = norm(re.sub(r'-i\d\d$', '', stem))
        inst = f'i{m.group(1)}' if m else ''
        best = None
        for k, t in cands.items():
            nk = norm(k)
            if inst and nk.endswith(inst) and base.endswith(nk[:-len(inst)]) and len(nk) > 4:
                return t
            if base.endswith(nk) and len(nk) >= 6 and (best is None or len(nk) > len(norm(best['id']))):
                best = t
        return best


def condense_episode(p: Path, limit: int = 400) -> list:
    """episode.jsonl -> [{t: seconds since start, ev, ...small fields}], arrays and long strings dropped."""
    out, t0 = [], None
    try:
        lines = p.read_text(errors='replace').splitlines()
    except Exception:
        return out
    for l in lines:
        try:
            e = json.loads(l)
        except Exception:
            continue
        ts = e.pop('ts', None)
        if t0 is None and isinstance(ts, (int, float)):
            t0 = ts
        row = {'t': round(ts - t0, 2) if isinstance(ts, (int, float)) and t0 is not None else None}
        for k, v in e.items():
            if isinstance(v, (int, float, bool)) or v is None:
                row[k] = v
            elif isinstance(v, str):
                row[k] = v if len(v) <= 120 else v[:117] + '…'
            elif isinstance(v, list) and len(v) <= 6 and all(isinstance(x, (int, float, str)) for x in v):
                row[k] = v
            elif isinstance(v, dict) and len(json.dumps(v)) <= 200:
                row[k] = v
        out.append(row)
    if len(out) > limit:
        out = out[:limit // 2] + [{'t': None, 'ev': f'… {len(out) - limit} events left out …'}] + out[-limit // 2:]
    return out


def tail(p: Path, n: int = 4000) -> str | None:
    if not p.is_file():
        return None
    b = p.read_bytes()
    s = b[-n:].decode('utf-8', errors='replace')
    return ('…' + s) if len(b) > n else s


def run_logs(run: dict) -> dict:
    """The condensed artifacts of one run: verifier verdict + stdout, the agent/oracle's stdout, the sim API call log."""
    d = Path(run['dir'])
    reward = None
    for c in ('verifier/reward.json', 'verifier/final.json', 'data/final.json', 'artifacts/data/final.json', 'final.json'):
        if (d / c).is_file():
            try:
                reward = json.loads((d / c).read_text())
                break
            except Exception:
                pass
    ep = next((d / c for c in ('artifacts/data/episode.jsonl', 'verifier/episode.jsonl', 'data/episode.jsonl', 'episode.jsonl') if (d / c).is_file()), None)
    agent_out = None
    for c in ('agent/oracle.txt', 'agent/nop.txt'):
        agent_out = agent_out or tail(d / c, 6000)
    if agent_out is None and (d / 'run.json').is_file():          # scripts/gen/ runs: the probe's own output tail
        try:
            agent_out = (json.loads((d / 'run.json').read_text()).get('info') or {}).get('tail')
        except Exception:
            pass
    if run['agent'] not in ('oracle', 'nop', 'probe') and agent_out is None:
        # a model rollout: its tool calls, from the agent's trajectory if the run kept one (first 80 steps, text cut)
        for traj in sorted(d.glob('agent/**/trajectory.json'))[:1]:
            try:
                steps = json.loads(traj.read_text()).get('steps') or []
                agent_out = '\n'.join(f"[{i}] {json.dumps(s.get('tool_calls') or s.get('message') or '', ensure_ascii=False)[:300]}" for i, s in enumerate(steps[:80]))
            except Exception:
                pass
    return {
        'agent': run['agent'], 'origin': run['origin'],
        'reward': reward if isinstance(reward, dict) and len(json.dumps(reward)) < 6000 else None,
        'verifier_stdout': tail(d / 'verifier/grade.log') or tail(d / 'verifier/test-stdout.txt'),
        'agent_stdout': agent_out,
        'episode': condense_episode(ep) if ep else [],
    }


# EFE-pool models whose rollouts may be shown (owner 12-08, via the coordinator): model id -> (display name, harness)
# where frontier rollout videos may come from: $EFE_FRONTIER_ROOTS (':'-separated dirs, set by the builder; kept out of the
# repo); unset = no frontier video is accepted
FRONTIER_ROOTS = tuple(Path(p.strip()).resolve() for p in os.environ.get('EFE_FRONTIER_ROOTS', '').split(':') if p.strip())


def frontier_src(p) -> str | None:
    """A local frontier rollout video: only a real .mp4 file under FRONTIER_ROOTS (resolved; anything else refused)."""
    if not isinstance(p, str) or not FRONTIER_ROOTS:
        return None
    try:
        r = Path(p).resolve()
        if r.suffix.lower() != '.mp4' or not r.is_file():
            return None
    except (OSError, ValueError, RuntimeError):
        return None
    return str(r) if any(r.is_relative_to(root) for root in FRONTIER_ROOTS) else None


POOL_MODELS = {'claude-opus-5-5': 'OPUS 5.5', 'claude-fable-5-2': 'FABLE 5.2', 'openai/gpt-6.2-astra': 'GPT-6.2 ASTRA',
               'openai/gpt-6.1-sol': 'GPT-6.1 SOL',
               'gpt-6.2-sol': 'GPT-6.2 SOL'}   # frontier run; shown only if its run is in the approved --opus-runs list
HARNESS_NAME = {'claude-code': 'Claude Code', 'codex': 'Codex', 'pi-embodied': 'pi (HumanCLAW harness)'}


def pool_label(o: dict) -> str | None:
    m, h = POOL_MODELS.get(o.get('model') or ''), HARNESS_NAME.get(o.get('harness') or '')
    e = o.get('effort') if o.get('effort') in ('low', 'medium', 'high', 'xhigh') else None
    return f'{m} ROLLOUT — {h}, {e} effort, an attempt, not a reference solution' if m and h and e else None


def opus_logs(o: dict) -> dict | None:
    """An Opus 5.5 rollout's condensed log: its tool calls (first 80), from the task's redacted SFT trajectory file
    (efe-rl-traj/1, decrypted and redacted on the lab host, then redacted again with sirua_redact on d16)."""
    calls = []
    p = o.get('traj')
    try:
        rec = json.loads(gzip.decompress(Path(p).read_bytes()))
    except Exception as e:
        print(f"opus rollout {o.get('run')}: trajectory {p} unreadable ({type(e).__name__}): no log, so no rollout", file=sys.stderr)
        return None
    msgs = rec.get('messages') if isinstance(rec, dict) else None
    for m in msgs if isinstance(msgs, list) else []:
        tcs = m.get('tool_calls') if isinstance(m, dict) else None
        for c in tcs if isinstance(tcs, list) else []:
            f = c.get('function') if isinstance(c, dict) else None
            if isinstance(f, dict):
                # one line per call (newlines escaped); cut to 300 characters only after redaction (redact_rollouts.py)
                calls.append(f"[{len(calls)}] {f.get('name')} {str(f.get('arguments'))}".replace('\r', '\\r').replace('\n', '\\n'))
            if len(calls) >= 80:
                break
        if len(calls) >= 80:
            break
    if not calls:
        print(f"opus rollout {o.get('run')}: no tool call in {p}: no log, so no rollout", file=sys.stderr)
        return None
    return {'agent': o['harness'], 'origin': f"opus-run:{o['run']}", 'model': None,
            'reward': {'success': 1 if o.get('verdict') == 'success' else 0},
            'verifier_stdout': None, 'agent_stdout': '\n'.join(calls), 'episode': []}


def verdict(run: dict) -> str | None:
    """The verifier's verdict on an oracle run (task content: whether the reference solution passes), or None."""
    v = run.get('success')
    return None if v is None else ('solved' if v in (1, 1.0, True) else 'not solved')


def scrub(s: str) -> str:
    """Local paths out of the logs: the checkout root, the home dir and any host data dir two levels under /data (a
    verifier or agent log of a host-side probe env, e.g. a traceback; decision 79), with or without a trailing slash."""
    s = re.sub(r'/home/[A-Za-z0-9_.-]+/projects/sirua_all/', '', s)
    # an absolute path only (after a separator, or a JSON escape: scrub runs on the JSON text), not .../pkg/data/... or a URL
    s = re.sub(r'(?:(?<=\\[nrt])|(?<![A-Za-z0-9_./~-]))/data/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*/[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*', '<path>', s)
    return re.sub(r'/home/[A-Za-z0-9_.-]+/', '~/', s)


def pick_run(runs: list[dict], agents: tuple) -> dict | None:
    """The best run of these agents: with a video, succeeded, newest."""
    c = [r for r in runs if r['agent'] in agents and r.get('video')]
    if not c:
        return None
    c.sort(key=lambda r: (r.get('success') in (1, 1.0, True), r['origin'] != 'port-validation' or 'final' in r['dir'], r.get('finished') or ''), reverse=True)
    return c[0]


def suite_lists(dirs: list[str]) -> dict[str, list[str]]:
    """task -> the eval lists (efe-rsi suites/*.txt, efe-rl split lists) it is in."""
    out = collections.defaultdict(list)
    for d in dirs:
        for f in sorted(Path(d).glob('*.txt')):
            for l in f.read_text().splitlines():
                l = l.split('#', 1)[0].strip()
                if l:
                    out[l.rstrip('/').rsplit('/', 1)[-1]].append(f.stem)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--registry', required=True)
    ap.add_argument('--efe', required=True, help='the EFE checkout the registry\'s relative paths are in')
    ap.add_argument('--suites', nargs='*', default=[], help='dirs of suite .txt lists')
    ap.add_argument('--runs', required=True, help='scripts/index_runs.py output')
    ap.add_argument('--efe-site', default=None, help='a checkout of the EFE site (its data/tasks.json: official demos)')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--efe-demos', action='store_true', help='use the EFE official demos (HF MLL-Lab/embodied-exam-data) as a video source')
    ap.add_argument('--base-rollouts', action='store_true', help='also show one labelled base-model rollout per task (approved base runs only)')
    ap.add_argument('--train-rollouts', action='store_true', help=argparse.SUPPRESS)   # old name, same as --base-rollouts
    ap.add_argument('--efe-pool', default='', help='JSON (outside the repo) of EFE-pool videos per task: oracle runs, Opus 5.5 rollouts')
    ap.add_argument('--opus-rollouts', action='store_true', help='also carry one labelled Opus 5.5 rollout per task (public only if approved)')
    ap.add_argument('--gate', default='', help='scripts/gate.py output: only the tasks it publishes, each with its oracle video')
    ap.add_argument('--data', default='', help='efe-rl-data checkout: task dirs at tasks/<split>/<benchmark>/<task>/ (first choice)')
    ap.add_argument('--efe-rl', default='', help='the efe-rl main checkout: resolves @ports/@train/... registry task paths')
    ap.add_argument('--out', default='.')
    a = ap.parse_args()

    sys.path.insert(0, str(Path(a.registry).resolve().parent))
    try:
        import splitreg                                     # verifies the registry's signature
        reg = splitreg.Registry(json.load(open(a.registry)), a.registry).tasks
    except ImportError:
        reg = json.load(open(a.registry))['tasks']
    regdoc = json.load(open(a.registry))
    runs_by_task = collections.defaultdict(list)
    for r in json.load(open(a.runs)):
        runs_by_task[r['task']].append(r)
    demos = EfeDemos(a.efe_site)
    pool = json.load(open(a.efe_pool)).get('tasks', {}) if a.efe_pool and Path(a.efe_pool).is_file() else {}
    lists = suite_lists(a.suites)
    out = Path(a.out)

    gdoc = json.load(open(a.gate)) if a.gate else None
    if gdoc is not None and gdoc.get('registry_sha256') != json.load(open(a.registry)).get('content_sha256'):
        raise SystemExit(f'{a.gate} was made from another registry: re-run scripts/gate.py')
    gate = gdoc['tasks'] if gdoc else None
    rdn = gdoc.get('readiness') if gdoc else None             # decision 87b labels
    show_all = gate is not None and any('show' in (g or {}) for g in gate.values())    # decision 67 build
    names = sorted(reg) if gate is None else sorted(n for n in reg if (gate.get(n) or {}).get('show' if show_all else 'publish') is True)
    if a.limit:                                            # the prototype: a spread of benchmarks per split, media first
        keep = []
        for sp, _, _ in SPLITS:
            by_b = collections.defaultdict(list)
            for n in names:
                if reg[n]['split'] == sp:
                    by_b[reg[n]['benchmark']].append(n)
            for b in by_b:
                by_b[b].sort(key=lambda n: (not any(r['agent'] == 'oracle' and r.get('video') for r in runs_by_task.get(n, [])),
                                            not any(r['agent'] not in ('oracle', 'nop', 'probe') for r in runs_by_task.get(n, [])), n))
            picked, i = [], 0
            while len(picked) < a.limit and any(len(v) > i for v in by_b.values()):
                for b in sorted(by_b, key=lambda b: (-len(by_b[b]), b)):      # the biggest suites first
                    if len(by_b[b]) > i and len(picked) < a.limit:
                        picked.append(by_b[b][i])
                i += 1
            keep += picked
        names = keep

    rows = {sp: [] for sp, _, _ in SPLITS}
    plan, stats = [], collections.Counter()
    for name in names:
        e = reg[name]
        sp = e['split']
        if sp not in rows:
            continue
        prov = e.get('provenance') or {}
        p = e['path']
        tdir = Path(a.data, 'tasks', sp, e['benchmark'], name) if a.data else None
        if tdir is None or not tdir.is_dir() or not (tdir / 'DIGEST').is_file() or (tdir / 'DIGEST').read_text().strip() != e['digest']:
            tdir = resolve_task_path(p, Path(a.efe), Path(a.efe_rl) if a.efe_rl else None)
        if gate is not None and not (tdir / 'task.toml').is_file():
            raise SystemExit(f'{name}: no task dir found ({tdir})')
        toml = read_toml(tdir / 'task.toml')
        meta, task = toml.get('metadata') or {}, toml.get('task') or {}
        instr = (tdir / 'instruction.md').read_text(errors='replace') if (tdir / 'instruction.md').is_file() else ''
        mode = mode_of(name, prov)
        bench = e['benchmark']
        demo = demos.find(bench, e.get('variant_of') or name) if (not e['path'].startswith('/') or e.get('variant_of')) else None
        mine = runs_by_task.get(name, [])
        if e.get('variant_of'):                            # a cpu_variant: its own runs, else its original's oracle
            mine = mine + [dict(r, origin=r['origin'] + ':original') for r in runs_by_task.get(e['variant_of'], []) if r['agent'] == 'oracle']
        twin = twin_of(name, mode)

        media, logrun = None, None
        if gate is not None and gate[name].get('publish') is True:   # the gate's oracle video and nothing else
            gv = gate[name]['video']
            media = {k: gv[k] for k in ('kind', 'src', 'url', 'run') if gv.get(k)}
            via = gate[name].get('via_form')
            if via:                                        # decision 68: the core task's service form
                media['label'] = f"runs as {via['form']} on {SERVICE_LABEL.get(via['service'], via['service'])}"
                logrun = next((x for x in runs_by_task.get(via['form'], []) if x['dir'] == gv.get('dir')), None)
            else:
                logrun = next((x for x in mine if x['dir'] == gv.get('dir')), None)
        elif gate is not None and (gate[name].get('preview') or {}).get('src'):   # lead: the service nop run, as a scene preview
            gp = gate[name]['preview']
            media = {'kind': 'nop-preview', 'src': gp['src']}
            if gp.get('via_form'):                         # decision 68a: the core form's scene preview
                media['label'] = (f"scene preview (no-action run) as {gp['via_form']['form']} on "
                                  f"{SERVICE_LABEL.get(gp['via_form']['service'], gp['via_form']['service'])}")
                logrun = next((x for x in runs_by_task.get(gp['via_form']['form'], []) if x['dir'] == gp.get('dir')), None)
            else:
                logrun = next((x for x in mine if x['dir'] == gp.get('dir')), None)
        ms = gate[name].get('media_service') if gate is not None else None
        if media and ms and gate[name].get('service') and ms != gate[name].get('service'):   # owner 12-15: media of the original, the card on its run form
            what = 'oracle run' if media['kind'] == 'oracle' else 'scene preview (no-action run)'
            media['label'] = (f"{what} on {SERVICE_LABEL.get(ms, ms)}; the task itself now runs on "
                              f"{SERVICE_LABEL.get(gate[name].get('service'), gate[name].get('service'))}")
        r = pick_run(mine, ('oracle',)) if gate is None else None
        if r:
            media, logrun = {'kind': 'oracle', 'src': os.path.join(r['dir'], r['video'])}, r
        po = (pool.get(name) or {}).get('oracle')
        if gate is not None:
            pass
        elif media is None and po and po.get('url') and po.get('verdict') == 'success':
            media = {'kind': 'efe-pool-oracle', 'url': po['url'], 'run': po.get('run')}
        if media is None and gate is None and a.efe_demos and demo and demo.get('media', {}).get('video'):
            media = {'kind': 'efe-demo', 'url': demo['media']['video'], 'poster_url': demo['media'].get('poster')}
        if media is None and gate is None and twin:
            r = pick_run(runs_by_task.get(twin, []), ('oracle',))
            if r:
                media, logrun = {'kind': 'oracle-twin', 'src': os.path.join(r['dir'], r['video'])}, r
        if media is None and gate is None:
            r = pick_run(mine, ('nop',)) or pick_run(mine, ('probe',))
            if r:
                media, logrun = {'kind': 'initial' if r['agent'] == 'nop' else 'probe', 'src': os.path.join(r['dir'], r['video'])}, r
        if media is None and gate is None:                 # an EFE demo of the base instance this task was made from
            base = prov.get('efe_path') or (prov.get('upstream') or {}).get('efe_task') if isinstance(prov.get('upstream'), dict) or prov.get('efe_path') else None
            bd = demos.find(bench, base.rstrip('/').rsplit('/', 1)[-1]) if base else (demos.find(bench, prov['base_task']) if prov.get('base_task') else None)
            if a.efe_demos and bd and bd.get('media', {}).get('video'):
                media = {'kind': 'efe-demo-base', 'url': bd['media']['video'], 'base': f"{bd['suite']}/{bd['id']}"}
        base_runs = [x for x in runs_by_task.get(name, []) if x.get('base') is True and str(x.get('origin', '')).startswith('base-run:')]
        rollout = pick_run(base_runs, tuple({x['agent'] for x in base_runs})) if base_runs and (a.base_rollouts or a.train_rollouts) and gate is None else None
        if logrun is None and gate is None:                                 # a demo video, but the logs can still come from an oracle run
            logrun = pick_run(mine, ('oracle',))
        assert not media or media['kind'] != 'model', name
        assert not logrun or logrun['agent'] in ('oracle', 'nop', 'probe'), name

        # media file names: by the source's hash, so twins sharing one demo share one file
        opus = (pool.get(name) or {}).get('opus') if a.opus_rollouts and gate is None else None
        if opus and opus.get('src'):                       # a frontier run's local video (efe_eval --frontier)
            opus = dict(opus, src=frontier_src(opus['src'])) if not opus.get('url') else None
        opus = opus if opus and (opus.get('url') or opus.get('src')) and opus.get('run') and pool_label(opus) else None
        opus_run = opus_logs(opus) if opus else None
        opus = opus if opus_run else None                  # no log: the video does not go up alone
        opus_media = ({'kind': 'opus-rollout', 'src': opus['src']} if opus.get('src') else {'kind': 'opus-rollout', 'url': opus['url']}) if opus else None
        ov = (gate[name].get('original_video') or {}) if gate is not None else {}
        original_media = {'kind': 'oracle', 'src': ov['src'], 'service': ov.get('service')} if ov.get('src') else None   # lead 12-15
        for m in (media, rollout_media := ({'kind': 'base-rollout', 'src': os.path.join(rollout['dir'], rollout['video'])} if rollout else None), opus_media, original_media):
            if m:
                key = m.get('src') or m.get('url')
                h = hashlib.sha1(key.encode()).hexdigest()[:12]
                m['file'], m['poster'] = f'media/{bench}/{h}.mp4', f'media/{bench}/{h}.jpg'
                plan.append({'file': m['file'], 'poster': m['poster'], 'src': m.get('src'), 'url': m.get('url'), 'kind': m['kind']})
        stats[(sp, bench, media['kind'] if media else 'none', bool(logrun))] += 1

        site_split = dict((s, c) for s, _, c in SPLITS)[sp]
        detail_rel = f'data/detail/{site_split}/{name}.json.gz'
        detail = {
            'id': name, 'instruction': instr[:20000], 'description': task.get('description'),
            'toml': {k: meta.get(k) for k in ('task_type', 'simulator', 'robot', 'family', 'dynamics', 'protocol', 'oracle', 'instance_seed', 'expert_time_estimate_hours') if k in meta},
            'keywords': task.get('keywords'), 'provenance': {k: ABS_PATH.sub('<path>', v) if isinstance(v, str) else v
                                                            for k, v in prov.items() if isinstance(v, (str, int, float)) and k not in ('digest',)},   # no host path ever (release 36)
            'run': run_logs(logrun) if logrun else None,
            'rollout_run': run_logs(rollout) if rollout_media else None,
            'opus_rollout_run': opus_run,
        }
        (out / detail_rel).parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(out / detail_rel, 'wt', compresslevel=9) as f:
            f.write(scrub(json.dumps(detail, ensure_ascii=False, separators=(',', ':'))))

        rows[sp].append({
            'id': name, 'bench': bench, 'subset': e['subset'], 'subset_label': SUBSET_LABEL.get(e['subset'].split(':privileged')[0].split(':realtime')[0], e['subset']),
            'source': prov.get('source'), 'group': e.get('group'), 'skill': e.get('skill'), 'variant_of': e.get('variant_of') if gate is None or (gate.get(e.get('variant_of')) or {}).get('publish') else None,
            'twin': twin if twin in reg and (gate is None or (gate.get(twin) or {}).get('publish')) else None,
            'mode': mode, 'robot': meta.get('robot') or prov.get('robot') or prov.get('embodiment'),
            'simulator': (SERVICE_LABEL.get(gate[name].get('service')) or (PENDING_LABEL if show_all and not gate[name].get('publish') else None))
                         if gate is not None else meta.get('simulator'),
            # owner 12-15: a ready task is shown on its run form's engine; the service the original ran on, for 'originally'
            'original_simulator': (SERVICE_LABEL.get(gate[name].get('original_service'))
                                   if gate is not None and gate[name].get('sim_label_rule') else None),
            'badges': (gate[name].get('badges') or None) if gate is not None else None,
            'family': meta.get('family') or prov.get('family'), 'oracle': meta.get('oracle') or prov.get('oracle'),
            'title': plain_title((demo or {}).get('title')) or plain_title(title_of(name, bench, tdir / 'README.md', instr)),
            'sentence': (demo or {}).get('sentence') if mode != 'privileged' and (demo or {}).get('sentence') else first_para(instr),
            'lists': sorted(set(lists.get(name, []))),
            'media': ({'video': media['file'], 'poster': media['poster'], 'kind': media['kind'], 'label': media.get('label') or KIND_LABEL[media['kind']], 'model': media.get('model'),
                       'verdict': verdict(logrun) if media['kind'] in ('oracle', 'oracle-twin') and logrun else None} if media else None),
            'rollout': ({'video': rollout_media['file'], 'poster': rollout_media['poster'], 'base': True, 'run': rollout['origin'].split(':', 1)[1],
                         'verdict': 'success' if rollout.get('success') in (1, 1.0, True) else 'fail'} if rollout_media else None),
            'opus_rollout': ({'video': opus_media['file'], 'poster': opus_media['poster'], 'opus': True, 'run': opus['run'],
                              'label': pool_label(opus), 'model_name': POOL_MODELS[opus['model']],
                              'verdict': 'success' if opus.get('verdict') == 'success' else 'fail'} if opus_media else None),
            'base_demo': media.get('base') if media else None,
            'seeds': (gate[name].get('seeds') or {}).get('listed') if gate is not None else None,
            'raster': (tdir / 'environment/sim/zz_rcb_raster.pth').is_file() or None,   # a RoboARC raster variant: MuJoCo raster, no RT cores
            'licence': (lic if isinstance(lic := prov.get('licence') or prov.get('license'), str) and lic.strip() else None),   # information only (decision 62a)
            'nop_pending': True if gate is not None and gate[name].get('nop_pending') is True else None,
            # the core's own oracle video when the item runs as a form without one (lead 12-15: shown as 'originally')
            'original': ({'video': original_media['file'], 'poster': original_media['poster'],
                          'label': f"originally: {name} on {SERVICE_LABEL.get(original_media.get('service'), 'its own simulator')} (oracle video)"}
                         if original_media else None),
            'ready': True if gate is not None and gate[name].get('ready') is True and gate[name].get('publish') is not True else None,   # decision 74
            # decision 68 + lead 12-14: the service of the core form whose oracle video this row shows (public_filter's RT rule)
            'runs_as': ((ms if media and ms else None)          # owner 12-15: the service the kept media was made on
                        or ((gate[name].get('via_form') or {}).get('service') or None
                         if gate is not None and gate[name].get('publish') is True and media and media.get('kind') == 'oracle' else None)
                        # decision 74: a ready item runs as its registered form (its scene preview, or no picture yet)
                        or ((gate[name].get('ready_form') or {}).get('service') or None
                            if gate is not None and gate[name].get('ready') is True and gate[name].get('publish') is not True
                            and (not media or media.get('kind') == 'nop-preview') else None)),
            'has_log': bool(logrun), 'detail': detail_rel,
            'readiness': readiness_of(rdn, sp, name, bench),
        })

    if gate is not None:                                   # build check: every shown task names one of the 5 services
        bad = [t['id'] for sp in rows for t in rows[sp] if not (t['simulator'] in SERVICE_LABEL.values()
                                                                or (t['simulator'] == PENDING_LABEL and not t['media']))]
        if bad:
            raise SystemExit(f'{len(bad)} gated tasks without a service simulator label, e.g. {bad[:5]}')
    (out / 'data').mkdir(exist_ok=True)
    splits = []
    for sp, label, code in SPLITS:
        rs = rows[sp]
        by_b = collections.defaultdict(list)
        for t in rs:
            by_b[t['bench']].append(t)
        all_sp = [n for n, e in reg.items() if e['split'] == sp]
        splits.append({
            'id': code, 'registry_split': sp, 'label': label, 'note': GATE_NOTE[sp] if gate is not None else SPLIT_NOTE[sp], 'tasks': len(rs), 'tasks_registry': len(all_sp),
            'groups': len({reg[n].get('group') or n for n in all_sp}), 'suites_registry': len({reg[n]['benchmark'] for n in all_sp}),
            'suites': [{'id': b, 'tasks': len(ts), 'with_video': sum(1 for t in ts if t['media']), 'with_log': sum(1 for t in ts if t['has_log']),
                        'kinds': dict(collections.Counter(t['media']['kind'] if t['media'] else 'none' for t in ts)),
                        'robots': sorted({t['robot'] for t in ts if t['robot']}), 'modes': sorted({t['mode'] for t in ts}),
                        'subsets': sorted({t['subset_label'] for t in ts})} for b, ts in sorted(by_b.items())],
            'lists': sorted({l for t in rs for l in t['lists']}),
        })
        json.dump(rs, open(out / f'data/tasks-{code}.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    benches = {}
    if a.efe_site and Path(a.efe_site, 'data/exam.json').is_file():
        for su in json.load(open(Path(a.efe_site, 'data/exam.json'))).get('suites', []):
            benches[su['id']] = {'name': su.get('name'), 'code': su.get('code'), 'blurb': su.get('blurb'), 'simulator': su.get('simulator')}
    benches.update({k: v for k, v in EXTRA_BENCHES.items() if k not in benches})
    json.dump({
        'name': 'EFE-RL splits', 'benches': benches, 'about': 'The train / dev / test task splits of EFE-RL, for expert review of task quality. Not the official Embodied First Exam.',
        'registry': {'created': regdoc.get('created'), 'content_sha256': regdoc.get('content_sha256'), 'efe_commit': regdoc.get('efe_commit'),
                     'split_seed': regdoc.get('split_seed'), 'tasks': len(reg)},
        'built': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), 'gated': gate is not None, 'service_labels': list(SERVICE_LABEL.values()) if gate is not None else [],
        'pending_label': PENDING_LABEL if show_all else None, 'show_all': show_all, 'prototype': bool(a.limit), 'efe_demos': a.efe_demos, 'kinds': KIND_LABEL, 'splits': splits,
    }, open(out / 'data/site.json', 'w'), ensure_ascii=False, indent=1)
    (out / 'build').mkdir(exist_ok=True)
    json.dump(plan, open(out / 'build/media_plan.json', 'w'), indent=0)
    json.dump({'|'.join(map(str, k)): v for k, v in stats.items()}, open(out / 'build/availability.json', 'w'), indent=0)
    print(f'{sum(len(v) for v in rows.values())} tasks; media plan {len(plan)} entries ({len({p["file"] for p in plan})} files)')


if __name__ == '__main__':
    main()
