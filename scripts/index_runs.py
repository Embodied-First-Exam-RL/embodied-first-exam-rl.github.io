#!/usr/bin/env python3
"""Index the existing runs a task's video and logs can come from. Writes a JSON list to --out (a cache, outside git).

What is indexed (and what is not):
  * Harbor trial dirs (result.json + agent_info) under the --roots: the agent's name, the task, the video file.
    For a task that is NOT in the train split, only oracle and nop trials are kept; any other trial is counted and dropped
    unread beyond its agent name (no reward, no path), so no model result on dev/test ever reaches the site.
  * Model-eval run trees (--model-roots, e.g. efe_runs/): only trials whose task (from the jobs/<task>/ path) is in the
    train split are opened at all, except for approved base-model runs (--base-runs FILE): a run listed there whose
    run_config.json pins exactly the file's base weights and revision with no checkpoint override (no manifest) has its
    trials of every split indexed, marked base=True and origin base-run:<run>. Fail closed: anything else is not base.
  * Port validation dirs (efe_ports/*/_validation/<task>/oracle*/, efe_ports/robodojo/validation/<name>/oracle.mp4).

Usage: scripts/index_runs.py --registry REG --roots DIR... --model-roots DIR... --out FILE
"""
from __future__ import annotations

import argparse
import collections
import fnmatch
import json
import os
import subprocess
from pathlib import Path

VIDEO_CANDIDATES = ('verifier/replay.mp4', 'artifacts/data/replay.mp4', 'verifier/live.mp4', 'artifacts/data/live.mp4',
                    'verifier/replay.first.mp4', 'artifacts/data/replay.first.mp4')
ORACLE_AGENTS = ('oracle', 'nop', 'probe')
SKIP_DIRS = ('/_superseded/', '/INVALID', '/_incoming/')   # replaced or invalid runs
BAD_REWARDS = ('infra_error', 'grader_error', 'sim_error', 'sim_crashed_on_call', 'instance_mismatch')


def normal_finish(r: dict) -> bool:
    """A normally finished trial with a real verifier verdict: finished, no exception, a success reward, no infra /
    grader / sim error flag."""
    vr = (r.get('verifier_result') or {}).get('rewards') or {}
    return (bool(r.get('finished_at')) and not r.get('exception_info') and isinstance(vr, dict) and 'success' in vr
            and not any(vr.get(k) for k in BAD_REWARDS))


def lock_digest(trial_dir: str) -> str | None:
    """The digest of the task content the trial ran (Harbor's lock.json task.digest = the registry digest), or None."""
    try:
        return (json.load(open(os.path.join(trial_dir, 'lock.json'))).get('task') or {}).get('digest')
    except Exception:
        return None


def efe_job(trial_dir: str) -> dict:
    """efe_eval's per-attempt record next to the trial (jobs/<task>/r<k>/efe_job.json): lease and seed, else {}."""
    try:
        j = json.load(open(os.path.join(os.path.dirname(trial_dir), 'efe_job.json')))
    except Exception:
        return {}
    t = str(j.get('task') or '')
    return {'lease': j.get('lease'), 'run': j.get('run'), 'seed': int(t.rsplit('@s', 1)[1]) if '@s' in t and t.rsplit('@s', 1)[1].isdigit() else None}


def find(roots: list[str], name: str) -> list[str]:
    if not roots:
        return []
    cmd = ['nice', '-n', '19', 'ionice', '-c3', 'find', *roots, '-name', name, '-type', 'f']
    out = subprocess.run(cmd, capture_output=True, text=True).stdout
    return [l for l in out.splitlines() if l]


def first_video(d: str) -> str | None:
    for c in VIDEO_CANDIDATES:
        p = os.path.join(d, c)
        if os.path.isfile(p) and os.path.getsize(p) > 2000:
            return c
    for root, _, files in os.walk(d):
        for f in sorted(files):
            p = os.path.join(root, f)
            if f.endswith('.mp4') and os.path.getsize(p) > 2000:
                return os.path.relpath(p, d)
    return None


def obs_clean(d: str, r: dict) -> tuple[bool, str]:
    """Lead 12-15 (the auditor's obs gate, one rule): an obs-agent trial counts as nop-0 evidence only if agent/obs.json
    is the obs agent's, applicable is not false, coverage.stepped and coverage.rendered (rendered false only in solution /
    program mode with a render_note and a replay video), no host poll error, exec_rc 0, no OOM kill / restart / exit,
    infra_events false, no exception, success 0 and no grader / sim / infra / instance error. Anything else: not clean."""
    try:
        obs = json.load(open(os.path.join(d, 'agent/obs.json')))
    except Exception as x:
        return False, f'obs.json unreadable: {type(x).__name__}'
    if not isinstance(obs, dict):
        return False, 'obs.json not an object'
    rw = (r.get('verifier_result') or {}).get('rewards') or {}
    cov = obs.get('coverage')
    vd = os.path.join(d, 'verifier')
    replay = any(f.startswith('replay') and f.endswith('.mp4') and os.path.isfile(os.path.join(vd, f))
                 and os.path.getsize(os.path.join(vd, f)) > 0 for f in (os.listdir(vd) if os.path.isdir(vd) else []))
    note = cov.get('render_note') if isinstance(cov, dict) else None
    dict_zero = lambda v: v in (None, {}) or (isinstance(v, dict) and not any(v.values()))   # a non-dict value: not clean
    checks = [
        (obs.get('agent') == 'obs', 'not the obs agent'),
        (obs.get('applicable') is not False, 'applicable false'),
        (isinstance(cov, dict), 'no coverage block'),
        (isinstance(cov, dict) and cov.get('stepped') is True, 'coverage.stepped not true'),
        (isinstance(cov, dict) and (cov.get('rendered') is True or (cov.get('rendered') is False
                                                                     and obs.get('interface') in ('solution', 'program')
                                                                     and isinstance(note, str) and note.strip() and replay)),
         'coverage.rendered not true (and no solution/program render_note + replay video)'),
        (not obs.get('host_poll_errors'), 'host poll errors'),
        (obs.get('exec_rc') == 0 and not isinstance(obs.get('exec_rc'), bool), 'exec_rc not 0'),
        (dict_zero(obs.get('oom_kills')), 'oom kill'),
        (dict_zero(obs.get('restarts')), 'restart'),
        (not obs.get('exits'), 'exits'),
        (obs.get('infra_events') is False, 'infra events'),
        (not r.get('exception_info'), 'exception'),
        (rw.get('success') in (0, 0.0) and not isinstance(rw.get('success'), bool), 'success not 0'),
        (not any(rw.get(k) for k in ('grader_error', 'sim_error', 'infra_error', 'instance_mismatch')), 'grader / sim / infra error'),
    ]
    bad = [why for ok, why in checks if not ok]
    return (not bad), '; '.join(bad)


def trial_row(d: str, r: dict, split: str | None, origin: str) -> dict:
    vr = (r.get('verifier_result') or {}).get('rewards') or {}
    mi = (r.get('agent_info') or {}).get('model_info') or {}
    agent = (r.get('agent_info') or {}).get('name') or '?'
    if agent == 'oracle' and os.path.isdir(os.path.join(d, 'artifacts/app/output/probe')):
        agent = 'probe'                                  # a port-validation probe run in place of the solution, not the oracle
    return dict(dir=d, task=str(r.get('task_name') or '').rsplit('/', 1)[-1], split=split, origin=origin,
                agent=agent, model=mi.get('name') if isinstance(mi, dict) else None,
                video=first_video(d), success=vr.get('success', vr.get('reward')), exception=bool(r.get('exception_info')),
                finished=r.get('finished_at'), normal=normal_finish(r), digest=lock_digest(d), **efe_job(d))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--registry', required=True)
    ap.add_argument('--roots', nargs='*', default=[])
    ap.add_argument('--model-roots', nargs='*', default=[])
    ap.add_argument('--port-roots', nargs='*', default=[])
    ap.add_argument('--gen-roots', nargs='*', default=[], help='runs made for the site by scripts/gen/ (<root>/<task>/<probe>/run.json)')
    ap.add_argument('--probe-roots', nargs='*', default=[], help='probe hand-offs: <root>/<task>/artifacts/data/live.mp4 (+ final.json)')
    ap.add_argument('--eval-runs', nargs='*', default=[], help='efe_eval run trees (<root>/<run>/split.json): only the runs '
                    'whose agent is oracle or nop are opened (their jobs/<task>/r<k>/<trial>/result.json)')
    ap.add_argument('--skip-runs', nargs='*', default=[], help='fnmatch patterns of run names never opened (e.g. ports still in validation)')
    ap.add_argument('--base-runs', default='', help='approved base-model runs (JSON: weights, revision, agent, runs)')
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    base = json.load(open(a.base_runs)) if a.base_runs and os.path.isfile(a.base_runs) else None

    def is_base(run: Path) -> bool:
        if not base or run.name not in base.get('runs', []):
            return False
        try:
            m = json.load(open(run / 'run_config.json'))['pinned']['model']
        except Exception:
            return False
        ok = m.get('weights') == base['weights'] and m.get('revision') == base['revision'] and not m.get('manifest_sha256')
        if not ok:
            print(f'not base (pinned model differs): {run.name}')
        return ok
    reg = json.load(open(a.registry))['tasks']
    rows, dropped = [], collections.Counter()

    for p in find(a.roots, 'result.json'):
        if any(x in p for x in SKIP_DIRS):
            continue
        try:
            r = json.load(open(p))
        except Exception:
            continue
        if not isinstance(r, dict) or 'agent_info' not in r:
            continue
        task = str(r.get('task_name') or '').rsplit('/', 1)[-1]
        split = reg.get(task, {}).get('split')
        agent = (r.get('agent_info') or {}).get('name') or '?'
        if split != 'train' and agent not in ORACLE_AGENTS:
            dropped[split or 'unregistered'] += 1
            continue
        rows.append(trial_row(os.path.dirname(p), r, split, 'trial'))

    # efe_eval oracle / nop runs (MAST vn_*, tvfix_*, ...): the run's split.json names its agent; nothing else is opened
    for root in a.eval_runs:
        if not Path(root).is_dir():
            raise SystemExit(f'--eval-runs {root}: not a directory')
        for run in sorted(Path(root).iterdir()):
            if any(fnmatch.fnmatch(run.name, pat) for pat in a.skip_runs) or not (run / 'jobs').is_dir():
                continue
            try:
                agent = json.load(open(run / 'split.json')).get('agent')
            except Exception:
                continue
            if agent not in ('oracle', 'nop', 'obs'):         # obs: nop-0 evidence when clean (lead 12-15)
                continue
            ext = {}                                     # the source digest efe_eval pinned per task (staging may patch the dir)
            try:
                stack = [json.load(open(run / 'run_config.json'))]
                while stack:
                    x = stack.pop()
                    if isinstance(x, dict):
                        if isinstance(x.get('external_task_digests'), dict):
                            ext.update(x['external_task_digests'])
                        stack.extend(x.values())
                    elif isinstance(x, list):
                        stack.extend(x)
            except Exception:
                pass
            for p in find([str(run / 'jobs')], 'result.json'):
                if any(x in p for x in SKIP_DIRS) or len(Path(p).relative_to(run / 'jobs').parts) != 4:
                    continue
                try:
                    r = json.load(open(p))
                except Exception:
                    continue
                if isinstance(r, dict) and (r.get('agent_info') or {}).get('name') == agent:
                    t = str(r.get('task_name') or '').rsplit('/', 1)[-1]
                    row = trial_row(os.path.dirname(p), r, reg.get(t, {}).get('split'), f'eval-run:{run.name}')
                    if agent == 'obs':
                        row['obs_ok'], row['obs_why'] = obs_clean(os.path.dirname(p), r)
                    k = t if t in ext else f"{t}@s{row.get('seed')}"     # per-seed runs pin '<task>@s<seed>'
                    if isinstance(ext.get(k), str):
                        row['pinned_digest'] = ext[k]           # efe_eval's run-level record: informational only;
                                                                # the gate checks the trial's own lock.json digest
                    rows.append(row)

    # model-eval trees: jobs/<task>/r<k>/<trial>/result.json; only train tasks are opened
    for root in a.model_roots:
        for run in sorted(Path(root).iterdir()):
            jobs = run / 'jobs'
            if not jobs.is_dir():
                continue
            b = is_base(run)
            for tdir in jobs.iterdir():
                split = reg.get(tdir.name, {}).get('split')
                if split != 'train' and not (b and split in ('val', 'test')):
                    continue
                for p in tdir.glob('*/*/result.json'):
                    if any(x in str(p) for x in SKIP_DIRS) or p.parent.parent.name.startswith('_'):
                        continue                          # voided / superseded attempts are not runs
                    try:
                        r = json.load(open(p))
                    except Exception:
                        continue
                    if isinstance(r, dict) and 'agent_info' in r:
                        if (r.get('agent_info') or {}).get('name') in ORACLE_AGENTS:
                            continue                      # oracle runs in an eval tree (efe_eval --agent oracle): --roots
                        if b and (r.get('agent_info') or {}).get('name') != base.get('agent'):
                            continue
                        row = trial_row(str(p.parent), r, split, f'{"base-run" if b else "model-run"}:{run.name}')
                        row['base'] = b
                        rows.append(row)

    # port validation (not harbor trials)
    for root in a.port_roots:
        root = Path(root)
        for tdir in sorted(root.glob('*/_validation/*')):
            for probe in ('oracle_final', 'oracle', 'nop'):
                d = tdir / probe
                if d.is_dir():
                    v = first_video(str(d))
                    rows.append(dict(dir=str(d), task=tdir.name, split=reg.get(tdir.name, {}).get('split'), origin='port-validation',
                                     agent='oracle' if probe.startswith('oracle') else 'nop', model=None, video=v,
                                     success=None, exception=False, finished=None))
        for mp4 in sorted(root.glob('robodojo/validation/*/oracle.mp4')):
            name = mp4.parent.name                      # robodojo-align-blocks-i00 -> robodojo-mj4-align-blocks-i00-standard
            task = name.replace('robodojo-', 'robodojo-mj4-', 1) + '-standard'
            rows.append(dict(dir=str(mp4.parent), task=task, split=reg.get(task, {}).get('split'), origin='port-validation',
                             agent='oracle', model=None, video='oracle.mp4', success=None, exception=False, finished=None))

    # probe hand-offs (e.g. the BEHAVIOR group-server tasks): <root>/<task>/artifacts/data/live.mp4, a scripted probe
    for root in a.probe_roots:
        for v in sorted(Path(root).glob('*/artifacts/data/live.mp4')):
            d = v.parent.parent.parent
            if v.stat().st_size > 2000:
                rows.append(dict(dir=str(d), task=d.name, split=reg.get(d.name, {}).get('split'), origin='probe-handoff',
                                 agent='probe', model=None, video='artifacts/data/live.mp4', success=None, exception=False,
                                 finished=None))

    # runs made for this site (scripts/gen/): <root>/<task>/<probe>/run.json
    for root in a.gen_roots:
        for rj in sorted(Path(root).glob('*/*/run.json')):
            try:
                r = json.load(open(rj))
            except Exception:
                continue
            probe, task = rj.parent.name, rj.parent.parent.name
            rows.append(dict(dir=str(rj.parent), task=task, split=reg.get(task, {}).get('split'), origin='site-gen',
                             agent='oracle' if probe.startswith('oracle') else 'nop', model=None, video=first_video(str(rj.parent)),
                             success=r.get('success'), exception=bool(r.get('error')), finished=None))

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(rows, open(a.out, 'w'))
    c = collections.Counter((r['split'], r['agent'] if r['agent'] in ORACLE_AGENTS else 'model', bool(r['video'])) for r in rows)
    print(f'{len(rows)} runs indexed -> {a.out}; dropped (held-out, non-oracle): {dict(dropped)}')
    for k, n in sorted(c.items(), key=lambda x: str(x)):
        print(f'  {n:6d}  split={k[0]} agent={k[1]} video={k[2]}')


if __name__ == '__main__':
    main()
