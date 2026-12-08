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
import json
import os
import subprocess
from pathlib import Path

VIDEO_CANDIDATES = ('verifier/replay.mp4', 'artifacts/data/replay.mp4', 'verifier/live.mp4', 'artifacts/data/live.mp4',
                    'verifier/replay.first.mp4', 'artifacts/data/replay.first.mp4')
ORACLE_AGENTS = ('oracle', 'nop', 'probe')
SKIP_DIRS = ('/_superseded/', '/INVALID', '/_incoming/')   # replaced or invalid runs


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


def trial_row(d: str, r: dict, split: str | None, origin: str) -> dict:
    vr = (r.get('verifier_result') or {}).get('rewards') or {}
    mi = (r.get('agent_info') or {}).get('model_info') or {}
    agent = (r.get('agent_info') or {}).get('name') or '?'
    if agent == 'oracle' and os.path.isdir(os.path.join(d, 'artifacts/app/output/probe')):
        agent = 'probe'                                  # a port-validation probe run in place of the solution, not the oracle
    return dict(dir=d, task=str(r.get('task_name') or '').rsplit('/', 1)[-1], split=split, origin=origin,
                agent=agent, model=mi.get('name') if isinstance(mi, dict) else None,
                video=first_video(d), success=vr.get('success', vr.get('reward')), exception=bool(r.get('exception_info')),
                finished=r.get('finished_at'))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--registry', required=True)
    ap.add_argument('--roots', nargs='*', default=[])
    ap.add_argument('--model-roots', nargs='*', default=[])
    ap.add_argument('--port-roots', nargs='*', default=[])
    ap.add_argument('--gen-roots', nargs='*', default=[], help='runs made for the site by scripts/gen/ (<root>/<task>/<probe>/run.json)')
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
