#!/usr/bin/env python3
"""Make the built site public-safe, in place (run after `make data && make media`).

1. Drops every task that needs RT cores (Isaac Sim / OmniGibson RTX rendering): the RTX-only EFE core benchmarks.
   Their MuJoCo 4 ports and CPU-render variants stay. Rule: every task on the site must run without RT cores.
   Exception (optional): --h100-verified FILE, one task name per line ('#' comments allowed), lists RTX-only tasks verified to
   run on an H100 (no RT cores, start hashes matching). Those are kept and marked `h100: true` (the pages badge them: runs on
   H100, harness deviation: the RTX-only GPU list is overridden), and their suite gets `h100: <count>` in site.json.
   A missing FILE changes nothing. With --h100-json (h100_verified.json beside it), a task recorded there as
   "COVERED BY TWIN" whose twin is in FILE (its instance byte-identical to the verified standard twin) is kept too,
   marked `h100: true, h100_via: "twin"` (the pages add: verified via its standard twin).
2. Drops model rollouts (output of our own deployed model): the `run` / `rollout_run` logs whose agent is a model,
   and their videos. Only oracle / probe / no-op runs and initial-state videos remain.
   Exception (optional): --base-runs FILE (JSON, kept outside the repo: weights, revision, agent, runs) names the approved
   BASE-model runs. A task's `rollout` (and its detail's `rollout_run`) is kept only if it comes from one of those runs
   (rollout.base is true, rollout.run is listed; rollout_run.origin is base-run:<listed run> and its agent is the file's
   agent). Every other model run is removed, as before. Without the file no rollout is kept.
   Opus 5.5 rollouts (key opus_rollout / detail opus_rollout_run, Claude Code runs from the EFE pool): kept only with
   --opus-runs FILE (JSON outside the repo) that says "approved": true (the owner's explicit approval, via the
   coordinator) and lists the rollout's run; the rollout must say opus: true and its log's origin opus-run:<listed run>.
   Off by default: no file, or approved false, drops every Opus rollout and its log.
3. Deletes media files no longer referenced, rewrites data/media.json and the per-bench lists in site.json.

Idempotent. Prints what it removed.
"""
import argparse
import gzip
import json
from pathlib import Path

# EFE core benchmarks whose original sim service needs RTX (docs/rtx_tasks_audit.md in the efe-rl repo).
# Matched on the task's simulator field, so MuJoCo ports of these benchmarks (simulator 'mujoco-4.0.1 (robodojo port)',
# 'robolab-mujoco4', ...) are kept.
RTX_SIMS = {'robodojo', 'robolab', 'yamlab', 'embodiedswe', 'ambench', 'maniguard', 'ispatialgym', 'behavior', 'roboarc'}
NON_RTX_SUBSETS = {'cpu_variant', 'mujoco_port'}   # ports / variants that replace the RTX originals
# Fail closed: only these run / media kinds may be published; anything else (a model agent, an unknown kind) is removed.
SAFE_AGENTS = {'oracle', 'probe', 'nop', 'noop'}
SAFE_MEDIA_KINDS = {'oracle', 'oracle-twin', 'initial', 'probe', 'efe-demo', 'efe-pool-oracle', 'efe-demo-base'}


def read_allowlist(path) -> set:
    if not path:
        return set()
    p = Path(path)
    if not p.is_file():
        print(f'h100 allowlist {path} not found: no RTX-only task is kept')
        return set()
    # a line is a task name or its path (tasks/<bench>/<name>, as eval/efe/splits/h100_verified.txt has them)
    return {ln.split('#', 1)[0].strip().rstrip('/').rsplit('/', 1)[-1] for ln in p.read_text().splitlines()} - {''}


def needs_rtx(t: dict) -> bool:
    base = (t.get('subset') or '').split(':')[0]
    if base in NON_RTX_SUBSETS:
        return False
    return base == 'test_rtx' or (t.get('simulator') or '').lower() in RTX_SIMS


def unsafe_run(run) -> bool:
    return run is not None and not (isinstance(run, dict) and run.get('agent') in SAFE_AGENTS
                                    and not str(run.get('origin', '')).startswith('model'))


def unsafe_media(m) -> bool:
    return m is not None and not (isinstance(m, dict) and m.get('kind') in SAFE_MEDIA_KINDS and not m.get('model'))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default='.')
    ap.add_argument('--base-runs', default='', help='optional JSON: the approved base-model runs whose rollouts may stay')
    ap.add_argument('--opus-runs', default='', help='optional JSON: {"approved": true, "runs": [...]}: the Opus 5.5 runs whose rollouts may stay')
    ap.add_argument('--h100-json', default='', help='optional h100_verified.json: privileged twins covered by a verified standard twin')
    ap.add_argument('--h100-verified', default='', help='optional file: RTX-only task names verified on H100, kept and badged')
    a = ap.parse_args()
    root = Path(a.root)
    h100 = read_allowlist(a.h100_verified)
    h100_twin = set()
    if h100 and a.h100_json and Path(a.h100_json).is_file():
        res = json.loads(Path(a.h100_json).read_text()).get('results') or {}
        h100_twin = {k for k, v in res.items() if isinstance(v, dict) and str(v.get('status', '')).startswith('COVERED BY TWIN')
                     and v.get('twin') in h100} - h100
    base = json.loads(Path(a.base_runs).read_text()) if a.base_runs and Path(a.base_runs).is_file() else None
    base_runs = set(base.get('runs', [])) if base else set()
    kept_base = kept_opus = 0
    opus = json.loads(Path(a.opus_runs).read_text()) if a.opus_runs and Path(a.opus_runs).is_file() else None
    if opus is not None and not (isinstance(opus, dict) and isinstance(opus.get('approved'), bool) and isinstance(opus.get('runs'), list)
                                 and all(isinstance(r, str) for r in opus['runs'])):
        raise SystemExit(f'{a.opus_runs}: expected {{"approved": true|false, "runs": ["<run>", ...]}}')
    opus_runs = set(opus['runs']) if opus and opus.get('approved') is True else set()

    def opus_rollout_ok(m) -> bool:
        return (isinstance(m, dict) and m.get('opus') is True and m.get('run') in opus_runs and not m.get('model')
                and isinstance(m.get('label'), str) and m['label'].endswith(' ROLLOUT — ' + m['label'].split(' ROLLOUT — ', 1)[-1])
                and m['label'].endswith(', an attempt, not a reference solution')
                and not m.get('base') and bool(m.get('video')))

    def opus_run_ok(run) -> bool:
        return (isinstance(run, dict) and run.get('agent') in ('claude-code', 'codex', 'pi-embodied') and not run.get('model')
                and str(run.get('origin', '')).startswith('opus-run:') and run['origin'].split(':', 1)[1] in opus_runs)

    def base_rollout_ok(m) -> bool:
        return isinstance(m, dict) and m.get('base') is True and m.get('run') in base_runs and not m.get('model') and bool(m.get('video'))

    def base_run_ok(run) -> bool:
        return (isinstance(run, dict) and base is not None and run.get('agent') == base.get('agent')
                and str(run.get('origin', '')).startswith('base-run:') and run['origin'].split(':', 1)[1] in base_runs)
    dropped_rtx, dropped_model, kept_h100 = 0, 0, 0
    kept_media = set()
    for sp in ('train', 'dev', 'test'):
        p = root / f'data/tasks-{sp}.json'
        tasks = json.loads(p.read_text())
        out = []
        for t in tasks:
            det = root / t['detail'] if t.get('detail') else None
            t.pop('h100', None)
            t.pop('h100_via', None)
            if needs_rtx(t) and (t['id'] in h100 or t.get('name') in h100):
                t['h100'] = True
                kept_h100 += 1
            elif needs_rtx(t) and t['id'] in h100_twin:
                t['h100'], t['h100_via'] = True, 'twin'
                kept_h100 += 1
            elif needs_rtx(t):
                dropped_rtx += 1
                if det and det.exists():
                    det.unlink()
                continue
            if unsafe_media(t.get('media')):
                t['media'] = None
                dropped_model += 1
            if t.get('rollout') is not None:
                if base_rollout_ok(t['rollout']):
                    kept_base += 1
                else:
                    t['rollout'] = None
                    dropped_model += 1
            if t.get('opus_rollout') is not None:
                if opus_rollout_ok(t['opus_rollout']):
                    kept_opus += 1
                else:
                    t['opus_rollout'] = None
                    dropped_model += 1
            if det and det.exists():
                with gzip.open(det, 'rt') as f:
                    d = json.load(f)
                changed = False
                if unsafe_run(d.get('run')):
                    d['run'] = None
                    changed = True
                rr = d.get('rollout_run')
                if rr is not None and not (t.get('rollout') and base_run_ok(rr)):
                    d['rollout_run'] = None
                    changed = True
                orr = d.get('opus_rollout_run')
                if orr is not None and not (t.get('opus_rollout') and opus_run_ok(orr)
                                            and orr.get('origin') == f"opus-run:{t['opus_rollout'].get('run')}"):
                    d['opus_rollout_run'] = None
                    changed = True
                if t.get('opus_rollout') and not d.get('opus_rollout_run'):   # no matching log: the video goes too
                    t['opus_rollout'] = None
                    kept_opus -= 1
                    dropped_model += 1
                if changed:
                    with gzip.open(det, 'wt') as f:
                        json.dump(d, f, separators=(',', ':'))
                    if not d.get('run') and not d.get('rollout_run') and not d.get('opus_rollout_run'):
                        t['has_log'] = False
            if t.get('opus_rollout') and not (det and det.exists()):   # no detail, so no log: the video goes too
                t['opus_rollout'] = None
                kept_opus -= 1
                dropped_model += 1
            for k in ('media', 'rollout', 'opus_rollout', 'base_demo'):
                m = t.get(k)
                if isinstance(m, dict):
                    kept_media.update(v for v in (m.get('video'), m.get('poster')) if v)
            out.append(t)
        p.write_text(json.dumps(out, separators=(',', ':')))
    # media
    mj = root / 'data/media.json'
    media = json.loads(mj.read_text())
    removed = 0
    for f in sorted((root / 'media').rglob('*')):
        if f.is_file() and str(f.relative_to(root)) not in kept_media:
            f.unlink()
            removed += 1
    mj.write_text(json.dumps({k: v for k, v in media.items() if k in kept_media}, separators=(',', ':')))
    for d in sorted((root / 'media').glob('*'), reverse=True):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    # site.json: drop benches with no remaining task
    sj = root / 'data/site.json'
    site = json.loads(sj.read_text())
    present = set()
    for sp in ('train', 'dev', 'test'):
        present |= {t['bench'] for t in json.loads((root / f'data/tasks-{sp}.json').read_text())}
    if isinstance(site.get('benches'), dict):
        site['benches'] = {k: v for k, v in site['benches'].items() if k in present}
    site['kinds'] = {k: v for k, v in site.get('kinds', {}).items() if k in SAFE_MEDIA_KINDS}
    # recompute the per-split counts from the filtered task lists (same fields build_data.py writes)
    for spl in site.get('splits', []):
        ts = json.loads((root / f"data/tasks-{spl['id']}.json").read_text())
        spl['tasks'] = len(ts)
        spl['groups'] = len({t.get('group') or t['id'] for t in ts})
        by_b = {}
        for t in ts:
            by_b.setdefault(t['bench'], []).append(t)
        old = {x['id']: x for x in spl.get('suites', [])}
        new = []
        for b, bt in sorted(by_b.items()):
            e = dict(old.get(b, {'id': b}))
            e.update(tasks=len(bt), with_video=sum(1 for t in bt if t.get('media')), with_log=sum(1 for t in bt if t.get('has_log')))
            kinds = {}
            for t in bt:
                k = (t.get('media') or {}).get('kind') or 'none'
                kinds[k] = kinds.get(k, 0) + 1
            e['kinds'] = kinds
            e['subsets'] = sorted({t['subset_label'] for t in bt})
            n_h100 = sum(1 for t in bt if t.get('h100'))
            if n_h100:
                e['h100'] = n_h100
            else:
                e.pop('h100', None)
            new.append(e)
        spl['suites'] = new
    site['public_filtered'] = True   # covers.py / hf_media.py refuse data that has not been through this script
    if isinstance(site.get('registry'), dict):
        site['registry']['tasks_public'] = sum(s['tasks'] for s in site.get('splits', []))
    sj.write_text(json.dumps(site, separators=(',', ':')))
    print(f'base-model rollouts kept: {kept_base}; Opus 5.5 rollouts kept: {kept_opus} (approved: {bool(opus_runs)});')
    print(f'dropped RTX tasks: {dropped_rtx}; kept as H100-verified: {kept_h100}; model rollouts removed: {dropped_model}; media files removed: {removed}')


if __name__ == '__main__':
    main()
