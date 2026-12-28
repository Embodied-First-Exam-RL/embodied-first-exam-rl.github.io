"""Project sanitized BEHAVIOR evidence onto site tasks, without editing QA or registry state."""
import argparse
import json
from pathlib import Path


def project(data, summary):
    evidence = {x['activity']: x for x in summary}
    if len(evidence) != len(summary):
        raise ValueError('duplicate activity')
    seeds = json.loads((data / 'seeds.json').read_text())
    rows = {}
    for bucket in ('train', 'dev', 'test'):
        for t in json.loads((data / f'tasks-{bucket}.json').read_text()):
            if t['bench'] != 'behavior-1k':
                continue
            key = 'behavior-1k/' + t['id'].rsplit('-', 1)[0]
            pair = (t['family'], t['readiness'])
            if rows.setdefault(key, pair) != pair:
                raise ValueError('mode twins disagree: ' + key)
    if {x[0] for x in rows.values()} != set(evidence) or len(rows) != len(evidence):
        raise ValueError('require an exact activity join')
    details = {}
    for key, (activity, rd) in sorted(rows.items()):
        x = evidence[activity]
        ready = [m for m in ('standard', 'privileged') if rd['modes'].get(m, {}).get('ready') is True]
        held = x['held_eligible_modes']
        if ready != x['eligible_modes'] or not set(held) <= set(ready) or rd['task_ready'] != bool(ready):
            raise ValueError('stale readiness: ' + activity)
        chosen = x['selected_mode']
        if chosen != next(iter(ready), None) or x['instance_id'] != 301 or not x['source_binding_verified']:
            raise ValueError('unexpected source selection: ' + activity)
        smoke = bool(chosen and x['selected_newton_source_verified'] and x['historical_smoke'] is True)
        # Smoke is not an oracle pass. Require evidence on the same eligible mode.
        success = bool(smoke and chosen not in held and chosen in x['successful_robot_modes'] and
                       rd['modes'][chosen]['oracle'] and x['smoke_instance_ok'] == 1 and
                       (x['live_robot_success'] or x['robot_replay_success']))
        details[activity] = {'smoke': smoke, 'held': held, 'available': bool(set(ready) - set(held))}
        seeds['tasks'][key] = int(success)
    total = sum(seeds['tasks'][k] for k in rows)
    seeds['benches']['behavior-1k'] = {
        'seeds_ready': total, 'site_listed_seeds': total,
        'note': 'Default starts with a recorded robot success and a no-op check in the same eligible mode. Smoke tests alone do not count.',
        'smoke_starts': sum(v['smoke'] for v in details.values()),
        'unheld_tasks': sum(v['available'] for v in details.values()),
        'activities': details,
    }
    seeds['total_seeds_ready'] = sum(v['seeds_ready'] for v in seeds['benches'].values())
    return seeds


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('summary', type=Path)
    parser.add_argument('--data', type=Path, default=Path('data'))
    args = parser.parse_args()
    out = project(args.data, json.loads(args.summary.read_text()))
    (args.data / 'seeds.json').write_text(json.dumps(out, separators=(',', ':')) + '\n')
