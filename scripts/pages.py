#!/usr/bin/env python3
"""Write the static page stubs that give every suite its own URL, as on the EFE site (run after `make public`):

  suite/<split>-<bench>/index.html   one suite of one split and its tasks (the task opens at tasks/?task=<split>-<bench>/<id>)

Each stub is ~1 KB: the shared stylesheet and assets/rl.js, which reads the suite from the URL path and renders it from
data/. Every subdirectory of suite/ is generated: removed and rewritten, so a suite that left the public data loses its
page. Reads only the public data (data/site.json, data/tasks-<split>.json).

Usage: scripts/pages.py [--root .]
"""
from __future__ import annotations

import argparse
import html
import json
import re
import shutil
from pathlib import Path

SLUG = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')
FONTS = ('https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:opsz,wght@12..96,400..800'
         '&family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500;600&display=swap')
THEME = ("<script>try{var t=new URLSearchParams(location.search).get('theme')||localStorage.getItem('rl-theme');"
         "if(t==='dark'||t==='light')document.documentElement.dataset.theme=t;}catch(e){}</script>")


def stub(depth: int, page: str, title: str) -> str:
    up = '../' * depth
    return (f'<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">'
            f'<title>{html.escape(title)} · EFE-RL Splits</title><link rel="stylesheet" href="{html.escape(FONTS)}">'
            f'<link rel="stylesheet" href="{up}assets/exam.css"><link rel="stylesheet" href="{up}assets/rl.css">{THEME}<script type="module" src="{up}assets/rl.js"></script></head>\n'
            f'<body data-page="{page}"><div id="nav"></div><main id="app"><noscript>This page needs JavaScript.</noscript></main>'
            f'<div id="footer"></div></body></html>\n')


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default='.')
    root = Path(ap.parse_args().root)
    site = json.loads((root / 'data/site.json').read_text())
    names = {b: (v or {}).get('name') or b for b, v in (site.get('benches') or {}).items()}
    want = {}
    for sp in ('train', 'dev', 'test'):   # read and check everything before touching suite/
        for b in sorted({t['bench'] for t in json.loads((root / f'data/tasks-{sp}.json').read_text())}):
            if not SLUG.match(b):
                raise SystemExit(f'suite id not usable as a path: {b!r}')
            want[f'{sp}-{b}'] = stub(2, 'suite', f'{names.get(b, b)} · {sp.capitalize()}')
    d = root / 'suite'
    d.mkdir(exist_ok=True)
    for sub in d.iterdir():               # every subdirectory here is generated: the ones no longer wanted go
        if sub.name not in want and (sub.is_symlink() or sub.is_dir()):
            sub.unlink() if sub.is_symlink() else shutil.rmtree(sub)
    for name, html_ in want.items():
        (d / name).mkdir(exist_ok=True)
        (d / name / 'index.html').write_text(html_)
    n_suite = len(want)
    print(f'pages: {n_suite} suites')


if __name__ == '__main__':
    main()
