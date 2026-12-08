#!/usr/bin/env python3
"""Redact the base-model and Opus 5.5 rollout logs before they are published (run right after scripts/public_filter.py).

Model logs carry more than oracle logs (tool calls, sandbox paths, gateway addresses), so every kept `rollout_run`
(data/detail/<split>/<task>.json.gz) goes through the sirua redaction wrapper (tools/redact/sirua_redact.py, which
wraps EFE's efe_redact.py and adds the Meta-infra rules of meta_patterns.json; both run as separate processes, the EFE
redactor loaded as untrusted code). Fail closed: a log the wrapper quarantines, or that still matches one of this
site's sensitive patterns afterwards, is dropped together with the task's rollout video.

Usage: scripts/redact_rollouts.py --root . --redactor sirua_redact.py --efe-redact efe_redact.py --patterns meta_patterns.json
       --scan-patterns FILE --work DIR
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

KEYS = (('rollout', 'rollout_run'), ('opus_rollout', 'opus_rollout_run'))   # (task row key, detail key) of each rollout kind
# this site's own sensitive-string scan (the one run before every push) is read from --scan-patterns, a file kept
# outside the public repository (the patterns name internal hosts and accounts)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default='.')
    ap.add_argument('--redactor', required=True)
    ap.add_argument('--efe-redact', required=True)
    ap.add_argument('--patterns', required=True)
    ap.add_argument('--work', required=True)
    ap.add_argument('--scan-patterns', required=True, help='one regex (case-insensitive) of strings that must not be published')
    a = ap.parse_args()
    if not Path(a.scan_patterns).is_file():
        sys.exit('scan patterns file missing: refusing to publish model logs unchecked')
    sensitive = re.compile(Path(a.scan_patterns).read_text().strip(), re.I)
    root, work = Path(a.root), Path(a.work)
    shutil.rmtree(work, ignore_errors=True)
    src = work / 'in' / 'rollouts'
    todo = []                                              # (split, task row index, detail path, task key, detail key)
    tasks = {}
    for sp in ('train', 'dev', 'test'):
        tasks[sp] = json.loads((root / f'data/tasks-{sp}.json').read_text())
        for i, t in enumerate(tasks[sp]):
            for tk, dk in KEYS:
                if not t.get(tk):
                    continue
                det = root / t['detail']
                d = json.loads(gzip.open(det, 'rt').read())
                rr = d.get(dk)
                if rr is None:
                    t[tk] = None                           # no log: the video does not go up alone
                    continue
                (src / sp).mkdir(parents=True, exist_ok=True)
                (src / sp / f"{t['id']}.{tk}.json").write_text(json.dumps(rr, ensure_ascii=False))
                todo.append((sp, i, det, tk, dk))
    if todo:
        if not all(Path(p).is_file() for p in (a.redactor, a.efe_redact, a.patterns)):
            sys.exit('redactor, efe_redact or patterns file missing: refusing to publish unredacted model logs')
        cmd = [sys.executable, '-I', a.redactor, '--efe-redact', a.efe_redact, '--patterns', a.patterns,
               '--out', str(work / 'out'), '--quarantine', str(work / 'quarantine'), '--jobs', '4', f'rollouts={src}']
        r = subprocess.run(['nice', '-n', '10', *cmd], capture_output=True, text=True)
        if r.returncode not in (0, 1) or not (work / 'out').is_dir():
            sys.exit(f'redactor failed (rc {r.returncode}): {r.stderr[-400:]}')
    kept = dropped = 0
    for sp, i, det, tk, dk in todo:
        t = tasks[sp][i]
        red = work / 'out' / 'rollouts' / sp / f"{t['id']}.{tk}.json"
        d = json.loads(gzip.open(det, 'rt').read())
        text = red.read_text() if red.is_file() else None
        if text is None or sensitive.search(text):
            d[dk], t[tk] = None, None
            dropped += 1
        else:
            d[dk] = json.loads(text)
            d[dk]['redacted'] = True
            if tk == 'opus_rollout' and isinstance(d[dk].get('agent_stdout'), str):   # cut only after redaction and scan
                d[dk]['agent_stdout'] = '\n'.join(l if len(l) <= 300 else l[:299] + '…' for l in d[dk]['agent_stdout'].splitlines())
            kept += 1
        with gzip.open(det, 'wt') as f:
            json.dump(d, f, ensure_ascii=False, separators=(',', ':'))
    for sp in tasks:
        (root / f'data/tasks-{sp}.json').write_text(json.dumps(tasks[sp], separators=(',', ':')))
    print(f'rollout logs redacted and kept: {kept}; dropped (quarantined or still sensitive): {dropped}')


if __name__ == '__main__':
    main()
