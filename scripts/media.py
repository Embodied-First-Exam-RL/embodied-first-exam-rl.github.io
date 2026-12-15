#!/usr/bin/env python3
"""Make the web copies of the videos build_data.py chose (build/media_plan.json): H.264 mp4 at the source resolution up to 720 px high (never upscaled),
15 fps or the source's if lower (after any speed-up), crf 22,
no audio, at most 20 s (a longer video is sped up to fit, at most 12x; past that its first 240 s are used), plus a poster: the
first frame (the initial state) as a JPEG at the source resolution. Writes media/<bench>/<hash>.{mp4,jpg} and data/media.json (per file: seconds,
speed-up, source seconds, bytes).

Remote sources (EFE official demos) are downloaded once into the cache (--cache). Runs ffmpeg under nice, --jobs at a time
(default 2), 2 threads each. A file already made is kept (delete it to remake it).

Usage: scripts/media.py [--plan build/media_plan.json] [--jobs 2] [--cache ~/.cache/efe-rl-site/src] [--only FILE...]
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

MAX_S, MAX_SPEED, H, FPS = 20.0, 12.0, 720, 15


def probe(p: str) -> tuple[float, int, float]:
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=height,avg_frame_rate:format=duration',
                          '-of', 'json', p], capture_output=True, text=True).stdout
    j = json.loads(out or '{}')
    dur = float((j.get('format') or {}).get('duration') or 0)
    st = (j.get('streams') or [{}])[0]
    h = int(st.get('height') or H)
    try:
        n, d = (str(st.get('avg_frame_rate') or '0/1').split('/') + ['1'])[:2]
        fps = float(n) / float(d) if float(d) else 0.0
    except ValueError:
        fps = 0.0
    return dur, h, fps


def fetch(url: str, cache: Path) -> str:
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / (hashlib.sha1(url.encode()).hexdigest()[:16] + '.mp4')
    if not dest.is_file() or dest.stat().st_size == 0:
        tmp = dest.with_suffix('.part')
        with urllib.request.urlopen(url, timeout=120) as r, open(tmp, 'wb') as f:
            f.write(r.read())
        tmp.rename(dest)
    return str(dest)


def make(item: dict, root: Path, cache: Path) -> tuple[str, dict | None, str | None]:
    out_mp4, out_jpg = root / item['file'], root / item['poster']
    try:
        src = item.get('src') or fetch(item['url'], cache)
        dur, h, src_fps = probe(src)
        if dur <= 0:
            return item['file'], None, f'no duration: {src}'
        use = min(dur, MAX_S * MAX_SPEED)
        speed = max(1.0, use / MAX_S)
        fps = max(1.0, min(FPS, src_fps * speed)) if src_fps > 0 else FPS    # never more frames than the (sped-up) source has
        vf = f"setpts=PTS/{speed:.4f},fps={fps:.3f},scale=-2:'trunc(min({H},ih)/2)*2':flags=bicubic,format=yuv420p"
        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        nice = ['nice', '-n', '19']
        if not out_mp4.is_file():
            tmp = out_mp4.with_suffix('.tmp.mp4')
            r = subprocess.run(nice + ['ffmpeg', '-v', 'error', '-y', '-threads', '2', '-t', f'{use:.3f}', '-i', src, '-vf', vf, '-an',
                                       '-c:v', 'libx264', '-preset', 'slow', '-crf', '22', '-maxrate', '2M', '-bufsize', '4M',
                                       '-profile:v', 'high', '-movflags', '+faststart', tmp], capture_output=True, text=True)
            if r.returncode != 0:
                return item['file'], None, r.stderr[-400:]
            tmp.rename(out_mp4)
        if not out_jpg.is_file():
            subprocess.run(nice + ['ffmpeg', '-v', 'error', '-y', '-threads', '2', '-i', src, '-frames:v', '1',
                                   '-q:v', '3', out_jpg], capture_output=True)
        return item['file'], {'s': round(min(use / speed, MAX_S), 1), 'x': round(speed, 1), 'src_s': round(dur, 1),
                              'bytes': out_mp4.stat().st_size + (out_jpg.stat().st_size if out_jpg.is_file() else 0)}, None
    except Exception as e:                                  # one bad source must not stop the batch
        return item['file'], None, repr(e)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--plan', default='build/media_plan.json')
    ap.add_argument('--jobs', type=int, default=2)
    ap.add_argument('--cache', default=os.path.expanduser('~/.cache/efe-rl-site/src'))
    ap.add_argument('--only', nargs='*')
    a = ap.parse_args()
    root = Path('.').resolve()
    plan = {p['file']: p for p in json.load(open(a.plan))}           # one job per output file
    if a.only:
        plan = {k: v for k, v in plan.items() if k in set(a.only)}
    index_p = root / 'data/media.json'
    index = json.load(open(index_p)) if index_p.is_file() else {}
    errors = []
    with cf.ThreadPoolExecutor(max_workers=max(1, min(a.jobs, 2))) as ex:
        for i, (f, info, err) in enumerate(ex.map(lambda it: make(it, root, Path(a.cache)), plan.values()), 1):
            if info:
                index[f] = info
            else:
                errors.append((f, err))
            if i % 50 == 0:
                print(f'  {i}/{len(plan)}', file=sys.stderr)
    if not a.only:                                          # files the plan no longer names go
        keep = {p['file'] for p in json.load(open(a.plan))} | {p['poster'] for p in json.load(open(a.plan))}
        for f in (root / 'media').rglob('*'):
            if f.is_file() and str(f.relative_to(root)) not in keep:
                f.unlink()
    index = {k: v for k, v in sorted(index.items()) if (root / k).is_file()}
    json.dump(index, open(index_p, 'w'), indent=0)
    total = sum(v['bytes'] for v in index.values())
    print(f'{len(index)} media files, {total / 1e6:.1f} MB; {len(errors)} failed')
    for f, e in errors[:20]:
        print(f'  FAILED {f}: {e}', file=sys.stderr)


if __name__ == '__main__':
    main()
