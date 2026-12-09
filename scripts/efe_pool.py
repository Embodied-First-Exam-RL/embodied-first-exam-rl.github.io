#!/usr/bin/env python3
"""The EFE-pool videos the site may use, per task -> a JSON kept outside the repo (default ~/.cache/efe-rl-site/efe_pool.json).

  oracle   an EFE oracle run of the task that the verifier passed (public efe-sync video): a primary-video fallback,
           kind efe-pool-oracle (scripts/build_data.py --efe-pool)
  opus     the task's Opus 5.5 rollout (Claude Code) chosen for its SFT-ready trajectory file (efe-rl sft/per_task.py):
           its public video, verdict and run, and the redacted trajectory file its tool-call log is read from.
           Shown only with build_data.py --opus-rollouts AND public_filter.py --opus-runs naming an approved run.

Inputs: the EFE-pool inventory (efe-rl sft/efe_pool_inventory.py) and the per-task store's split manifests
(<store>/{train,dev,test}/manifest.json). Task IDs are the registry v1 IDs (the site's).

Usage: scripts/efe_pool.py --inventory INV.json --store STORE [--out FILE]
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--inventory', required=True)
    ap.add_argument('--store', required=True)
    ap.add_argument('--display-store', default='', help='optional: a store of display-only records (3P model rollouts of train tasks whose SFT file is our own run)')
    ap.add_argument('--frontier-store', default='', help='optional: per_task_frontier (efe-rl sft.per_task frontier): '
                    'frontier runs, used only for tasks without an EFE-pool rollout, in --frontier-order')
    ap.add_argument('--frontier-order', nargs='*', default=['claude_code-opus_5_5_efereg-high', 'codex-gpt6_2_sol_efereg-high'])
    ap.add_argument('--check-urls', action='store_true', help='HEAD every pool video URL; a dead one (e.g. a file removed '
                    'from the efe-sync dataset) is dropped, so a frontier run can fill the task instead')
    ap.add_argument('--out', default=os.path.expanduser('~/.cache/efe-rl-site/efe_pool.json'))
    a = ap.parse_args()
    tasks: dict[str, dict] = {}
    oracles = sorted((x for x in json.loads(Path(a.inventory).read_text())
                      if x.get('valid') and x.get('harness') == 'oracle' and x.get('verdict') == 'success' and x.get('video_url')),
                     key=lambda x: (str(x.get('trial_finished') or ''), str(x.get('run') or ''), str(x.get('key') or '')), reverse=True)
    for x in oracles:
        tasks.setdefault(x['task'], {}).setdefault('oracle', {'url': x['video_url'], 'poster_url': x.get('poster_url'),
                                                              'run': x['run'], 'verdict': 'success'})
    for store in [Path(a.store)] + ([Path(a.display_store)] if a.display_store else []):
      for sp in ('train', 'dev', 'test'):
        m = store / sp / 'manifest.json'
        if not m.is_file():
            continue
        for r in json.loads(m.read_text())['tasks']:
            v = r.get('video') or {}
            f = r.get('file')
            traj = (store / f).resolve() if isinstance(f, str) and f else None
            if (r.get('source_kind') in ('opus55', 'efe_pool_model') and r.get('run') and v.get('url')
                    and traj and traj.is_relative_to(store.resolve()) and traj.is_file()):
                tasks.setdefault(r['task_v1'], {})['opus'] = {
                    'url': v['url'], 'poster_url': v.get('poster_url'), 'run': r['run'], 'verdict': r.get('verdict'),
                    'model': r.get('model'), 'effort': r.get('effort'), 'harness': r.get('harness'), 'traj': str(traj)}
    if a.check_urls:                                  # dead URLs out before the frontier fill
        import concurrent.futures as cf
        import urllib.request

        def alive(u):
            for _ in range(3):
                try:
                    req = urllib.request.Request(u, method='HEAD')
                    with urllib.request.urlopen(req, timeout=30) as r:
                        return r.status < 400
                except urllib.error.HTTPError as e:
                    if e.code in (404, 410, 403):
                        return False
                except Exception:
                    pass
            return True                               # unknown (network): keep, the media step drops it if it fails
        ent = [(k, v['opus']['url']) for k, v in tasks.items() if v.get('opus', {}).get('url')]
        with cf.ThreadPoolExecutor(8) as ex:
            dead = [k for (k, _), ok in zip(ent, ex.map(lambda e: alive(e[1]), ent)) if not ok]
        for k in dead:
            tasks[k].pop('opus')
        print(f'{len(dead)} pool video URLs dead (dropped): ' + ', '.join(sorted(dead)[:10]) + (' ...' if len(dead) > 10 else ''))
    # frontier runs (efe_eval --frontier on our registry): at most one third-party rollout per task, the EFE pool first,
    # then the runs in --frontier-order; the video is a local file (build_data checks it is under the frontier roots)
    if a.frontier_store:
        fs = Path(a.frontier_store)
        for run in a.frontier_order:
            for sp in ('train', 'dev', 'test'):
                m = fs / run / sp / 'manifest.json'
                if not m.is_file():
                    continue
                for r in json.loads(m.read_text())['tasks']:
                    v = r.get('video') or {}
                    f = r.get('file')
                    traj = (fs / run / sp / f).resolve() if isinstance(f, str) and f else None
                    vp = v.get('path')
                    if (r.get('source_kind') != 'frontier' or not isinstance(vp, str) or not vp.endswith('.mp4')
                            or not Path(vp).is_file() or not traj
                            or not traj.is_relative_to(fs.resolve()) or not traj.is_file()
                            or 'opus' in tasks.get(r['task_v1'], {})):
                        continue
                    tasks.setdefault(r['task_v1'], {})['opus'] = {
                        'src': v['path'], 'run': r['run'], 'verdict': r.get('verdict'), 'model': r.get('model'),
                        'effort': r.get('effort'), 'harness': r.get('harness'), 'traj': str(traj), 'frontier': True,
                        'images_elided': int(r.get('images_elided') or 0) > 0}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps({'note': 'EFE-pool videos per task for the EFE-RL site (scripts/efe_pool.py); kept outside the repo',
                                       'tasks': tasks}, indent=0))
    print(f"{a.out}: {sum('oracle' in t for t in tasks.values())} tasks with an EFE oracle video, "
          f"{sum('opus' in t for t in tasks.values())} with a pool-model rollout "
          f"({sum('opus' in t and t['opus']['model'] == 'claude-opus-5-5' for t in tasks.values())} Opus 5.5, "
          f"{sum('opus' in t and t['opus'].get('frontier') is True for t in tasks.values())} from frontier runs)")


if __name__ == '__main__':
    main()
