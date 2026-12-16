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
import re
from pathlib import Path

# EFE core benchmarks whose original sim service needs RTX (docs/rtx_tasks_audit.md in the efe-rl repo).
# Matched on the task's simulator field, so MuJoCo ports of these benchmarks (simulator 'mujoco-4.0.1 (robodojo port)',
# 'robolab-mujoco4', ...) are kept.
RTX_SERVICE_LABEL = 'Isaac Sim 5.1'   # build_data.SERVICE_LABEL['S3 isaac51']: RTX ray tracing, emulated on H100
RTX_SIMS = {'robodojo', 'robolab', 'yamlab', 'embodiedswe', 'ambench', 'maniguard', 'ispatialgym', 'behavior', 'roboarc'}
NON_RTX_SUBSETS = {'cpu_variant', 'mujoco_port'}   # ports / variants that replace the RTX originals
# Fail closed: only these run / media kinds may be published; anything else (a model agent, an unknown kind) is removed.
SAFE_AGENTS = {'oracle', 'probe', 'nop', 'noop'}
SAFE_MEDIA_KINDS = {'oracle', 'oracle-twin', 'initial', 'probe', 'efe-demo', 'efe-pool-oracle', 'efe-demo-base', 'nop-preview'}


def read_allowlist(path) -> set:
    if not path:
        return set()
    p = Path(path)
    if not p.is_file():
        print(f'h100 allowlist {path} not found: no RTX-only task is kept')
        return set()
    # a line is a task name or its path (tasks/<bench>/<name>, as eval/efe/splits/h100_verified.txt has them)
    return {ln.split('#', 1)[0].strip().rstrip('/').rsplit('/', 1)[-1] for ln in p.read_text().splitlines()} - {''}


NON_RTX_FORM_SERVICES = {'S1 mj4', 'S2 newton', 'S4 sapien3', 'S5 topogym'}   # lead 12-14: a row shown as its service form on these needs no RT cores (only S3 does)


def needs_rtx(t: dict) -> bool:
    base = (t.get('subset') or '').split(':')[0]
    if t.get('runs_as') == 'S3 isaac51' and t.get('media'):
        return True                                  # owner 12-15: media made on S3 shown on a card labelled with its run form
    if t.get('runs_as') in NON_RTX_FORM_SERVICES and (t.get('media') or {}).get('kind') in (None, 'oracle', 'nop-preview'):
        return False                                 # its test item runs as a MuJoCo 4 / SAPIEN 3 / raster form (oracle video,
                                                     # or decision 74: a ready form's scene preview / no picture yet)
    if base in NON_RTX_SUBSETS or (t.get('raster') is True and base != 'test_rtx'):
        return False                                 # raster variants (zz_rcb_raster.pth) render with MuJoCo raster: no RT cores
    # gated builds name the service (S3 Isaac Sim 5.1 renders with RTX ray tracing, emulated on H100); older builds the
    # benchmark's simulator string
    return base == 'test_rtx' or (t.get('simulator') or '').lower() in RTX_SIMS or t.get('simulator') == RTX_SERVICE_LABEL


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
    kept_base = kept_opus = missing_media = 0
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
    site0 = json.loads((root / 'data/site.json').read_text())
    gated = site0.get('gated') is True
    show_all = gated and site0.get('show_all') is True
    SERVICE_LABELS = set(site0.get('service_labels') or [])   # written by build_data.py (its SERVICE_LABEL), the one source
    if gated and len(SERVICE_LABELS) != 5:
        raise SystemExit('data/site.json: a gated build must list the 5 service labels')
    dropped_novideo = 0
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
            elif needs_rtx(t) and show_all:                 # decision 67: listed, no video, badged
                t['media'] = None
                if t.get('ready') is True:                  # decision 74 (lead 12-14): the RT rule hides the video, not the readiness
                    t['badges'] = [b for b in (t.get('badges') or []) if not b.startswith(('video pending', 'ready:'))] + ['ready: no video (Isaac row not H100-verified)']
                else:
                    t['badges'] = [b for b in (t.get('badges') or []) if not b.startswith('video pending')] + ['needs RT-core GPU (not yet H100-verified)']
                t['rtx_unverified'] = True
            elif needs_rtx(t):
                dropped_rtx += 1
                if det and det.exists():
                    det.unlink()
                continue
            t.pop('runs_as', None)                          # internal to the RT rule above (review r40)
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
            for k in ('media', 'rollout', 'opus_rollout'):   # a video that was never made (e.g. its source URL 404s): no entry
                m = t.get(k)
                if isinstance(m, dict) and (m.get('video') or m.get('poster')) and not all(
                        (root / m[x]).is_file() for x in ('video', 'poster') if m.get(x)):
                    t[k] = None
                    missing_media += 1
            if gated and t.get('simulator') not in SERVICE_LABELS and not (show_all and t.get('simulator') == site0.get('pending_label')
                                                                         and not t.get('media')):   # a service label (decision 67: or pending, no video)
                raise SystemExit(f"{t['id']}: simulator {t.get('simulator')!r} is not a service label")
            if gated:                                       # no model rollout in a gated build, whatever the inputs
                t['rollout'] = t['opus_rollout'] = None
            m = t.get('media')
            if gated and not (show_all and not m and t.get('badges')) and not (
                    isinstance(m, dict) and m.get('video') and (root / m['video']).is_file() and (m.get('kind') == 'oracle' or (
                        m.get('kind') == 'nop-preview' and ({'no scripted oracle (EFE evidence)', 'ready: no oracle video (decision 74)'} & set(t.get('badges') or []))))):   # its oracle video (decision 67: or a badge; a nop preview only beside the no-oracle badge)
                if det and det.exists():
                    det.unlink()
                dropped_novideo += 1
                continue
            o = t.get('original')                           # lead 12-15: the core's own oracle video, as 'originally'
            if o is not None and (not isinstance(o, dict) or t.get('rtx_unverified') or not (root / str(o.get('video'))).is_file()
                                  or not (root / str(o.get('poster'))).is_file()):
                t['original'] = None                        # never on an RT-hidden row, never without its file
            for k in ('media', 'rollout', 'opus_rollout', 'base_demo', 'original'):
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
        base = lambda t: (t['bench'], re.sub(r'-(standard|privileged|realtime)$', '', t['id']))   # one task = its mode dirs
        spl['tasks'] = len({base(t) for t in ts})
        spl['mode_dirs'] = len(ts)
        spl['groups'] = len({t.get('group') or base(t) for t in ts})
        by_b = {}
        for t in ts:
            by_b.setdefault(t['bench'], []).append(t)
        old = {x['id']: x for x in spl.get('suites', [])}
        new = []
        for b, bt in sorted(by_b.items()):
            e = dict(old.get(b, {'id': b}))
            e.update(tasks=len({base(t) for t in bt}), mode_dirs=len(bt), with_video=len({base(t) for t in bt if t.get('media')}),
                     with_log=len({base(t) for t in bt if t.get('has_log')}))
            kinds, best = {}, {}
            rank = {'oracle': 0, 'nop-preview': 1}
            for t in bt:                                 # one kind per task: its best mode's video kind
                k = (t.get('media') or {}).get('kind') or 'none'
                b = base(t)
                if b not in best or rank.get(k, 9) < rank.get(best[b], 9):
                    best[b] = k
            for k in best.values():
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
        # decision 87b: per suite and split, k/n tasks ready and m/n oracle ready (one task = its mode dirs, keyed by base(t) =
        # (bench, base name) as above; every mode dir of a task carries the same task-level labels, build_data.readiness_of)
        def rd_counts(rows):
            per = {}
            for t in rows:
                if isinstance(t.get('readiness'), dict):
                    per[base(t)] = t['readiness']
            # oracle_carried (lead 12-16): oracle-ready tasks with a mode whose oracle is carried over from an earlier version
            return {'tasks': len({base(t) for t in rows}), 'labelled': len(per), 'task_ready': sum(1 for v in per.values() if v.get('task_ready') is True),
                    'oracle_ready': sum(1 for v in per.values() if v.get('oracle_ready') is True),
                    'oracle_carried': sum(1 for v in per.values() if v.get('oracle_ready') is True
                                          and any(isinstance(x, dict) and x.get('tier') == 'carried' for x in (v.get('modes') or {}).values()))}
        for e in spl['suites']:
            e['readiness'] = rd_counts(by_b.get(e['id'], []))
        spl['readiness'] = rd_counts(ts)
    site['public_filtered'] = True   # covers.py / hf_media.py refuse data that has not been through this script
    if isinstance(site.get('registry'), dict):
        site['registry']['tasks_public'] = sum(s['tasks'] for s in site.get('splits', []))
        site['registry']['mode_dirs_public'] = sum(s.get('mode_dirs', s['tasks']) for s in site.get('splits', []))
    sj.write_text(json.dumps(site, separators=(',', ':')))
    print(f'videos never made (dropped entries): {missing_media}; gated tasks dropped for want of their video: {dropped_novideo};')
    print(f'base-model rollouts kept: {kept_base}; Opus 5.5 rollouts kept: {kept_opus} (approved: {bool(opus_runs)});')
    print(f'dropped RTX tasks: {dropped_rtx}; kept as H100-verified: {kept_h100}; model rollouts removed: {dropped_model}; media files removed: {removed}')


if __name__ == '__main__':
    main()
