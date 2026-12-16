#!/usr/bin/env python3
"""Pick one cover per (split, suite) and write a small cover thumbnail for it (run after `make public`).

The cover is a frame of the suite's best video in that split. Deterministic choice, best first:
media kind (oracle > EFE-pool oracle > oracle-twin > EFE demo > probe > base-task demo > initial state), verifier verdict 'solved',
a run log on record, the longer video, then the task id. The frame is taken at 55% of the web video (the run in motion;
the initial state for an initial-state video), at most 640 px wide, as a JPEG under media/covers/<split>-<suite>.jpg.
A frame that is nearly black or white (mean luma outside 35..225) or noisy (JPEG > 0.25 bytes/pixel) is retried at
30% / 80% / the poster, then on the next five candidate tasks; if none passes, the try closest to mid-grey is kept.
A suite with no video in a split gets no entry: the pages draw a generated placeholder for it.
Owner review overrides (lead 12-16): COVER_SKIP task ids are never a cover (their clips show a flaw a cover must not
feature); COVER_PIN fixes a (split, suite) cover to one task and its exact clip, and stops the build if that task no longer
shows that clip (re-check the pin, never a silent re-pick).

Reads only the public data (data/tasks-<split>.json, data/media.json) and the public media files, so a cover can only
show what the site already shows. Writes data/covers.json (covers, and each suite's task-level simulator names) and media/covers/. Idempotent; stale covers are removed.

Usage: scripts/covers.py [--root .]
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from pathlib import Path

RANK = {'oracle': 0, 'efe-pool-oracle': 1, 'oracle-twin': 2, 'efe-demo': 3, 'probe': 4, 'efe-demo-base': 5, 'initial': 6, 'nop-preview': 7}
AT, WIDTH = 0.55, 640
# owner flag 12-16: the maniguard cabinet-pickup oracle clips carry the object with a sticky grasp (visible finger gaps)
COVER_SKIP = re.compile(r'^maniguard-cabinet-pickup-')
# (split, suite) -> (task, its web video, frame position): the jar-transport i13 privileged oracle clip (two-finger grasp),
# at the jar carried in the grasp (13.3 s of the 20 s web video; the owner-reviewed frame)
COVER_PIN = {('test', 'maniguard'): ('maniguard-jar-transport-i13-privileged', 'media/maniguard/39145baad456.mp4', 0.665)}


SLUG = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')


def public_path(root: Path, rel) -> Path | None:
    """`rel` as a file under <root>/media/, or None (absolute paths, '..', anything outside media/ are refused)."""
    if not isinstance(rel, str):
        return None
    p = (root / rel).resolve()
    ok = p.is_relative_to((root / 'media').resolve()) and not p.is_relative_to((root / 'media/covers').resolve())
    return p if ok and p.is_file() else None


def ranked(tasks: list[dict], media: dict) -> list[dict]:
    cands = [t for t in tasks if isinstance(t.get('media'), dict) and t['media'].get('kind') in RANK and not t['media'].get('model')
             and t['media'].get('video') and t['media'].get('poster') and not COVER_SKIP.match(t['id'])]
    return sorted(cands, key=lambda t: (RANK[t['media']['kind']], t['media'].get('verdict') != 'solved', not t.get('has_log'),
                                     -float((media.get(t['media']['video']) or {}).get('s') or 0), t['id']))


def bpp(img: Path) -> float:
    """JPEG bytes per pixel: render noise (a broken camera) compresses badly and stands out (> 0.25; clean frames < 0.16)."""
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', str(img)],
                       capture_output=True, text=True, stdin=subprocess.DEVNULL)
    try:
        w, h = (int(x) for x in r.stdout.strip().split(',')[:2])
        return img.stat().st_size / (w * h) if w > 0 and h > 0 else 9.0
    except ValueError:
        return 9.0


def luma(img: Path) -> float:
    """Mean luma 0..255 of a picture; -1 if it cannot be decoded."""
    r = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', str(img), '-vf', 'signalstats,metadata=print:file=-', '-f', 'null', '-'],
                       capture_output=True, text=True)
    for line in r.stdout.splitlines():
        if 'YAVG=' in line:
            return float(line.split('=')[1])
    return -1.0


def frame(src: Path, out: Path, at_s: float | None) -> bool:
    """One try: the frame of video `src` at `at_s` seconds (None: `src` is the poster picture), scaled, as a fresh `out`."""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    cmd = ['nice', '-n', '10', 'ffmpeg', '-nostdin', '-v', 'error', '-y', '-threads', '1']
    cmd += (['-ss', f'{at_s:.2f}'] if at_s is not None else []) + ['-i', str(src), '-frames:v', '1', '-update', '1',
                                                                   '-map_metadata', '-1', '-fflags', '+bitexact', '-flags', '+bitexact',
                                                                   '-vf', f"scale='trunc(min({WIDTH},iw)/2)*2':-2", '-q:v', '4', str(out)]
    return subprocess.run(cmd).returncode == 0 and out.is_file() and out.stat().st_size > 0


def pick(root: Path, cands: list[dict], media: dict, out: Path, at: float | None = None) -> dict | None:
    """The first candidate frame that is neither too dark / bright nor noisy; else the best-scoring try. Writes `out`."""
    tmp, best = out.with_suffix('.try.jpg'), out.with_suffix('.best.jpg')
    best_score, best_t = None, None
    cands = [t for t in cands if public_path(root, t['media']['video']) or public_path(root, t['media']['poster'])]
    for t in cands[:6]:
        m = t['media']
        video, poster = public_path(root, m['video']), public_path(root, m['poster'])
        dur = float((media.get(m['video']) or {}).get('s') or 0)
        tries = [(video, dur * f) for f in ((at,) if at is not None else (AT, 0.3, 0.8))] if video and dur > 0 and m['kind'] != 'initial' else []
        tries += [(poster, None)] if poster else []
        for src, at_s in tries:
            if not frame(src, tmp, at_s):
                continue
            y, n = luma(tmp), bpp(tmp)
            if 35 <= y <= 225 and n <= 0.25:
                tmp.replace(out)
                best.unlink(missing_ok=True)
                return t
            score = (abs(y - 128) if y >= 0 else 1000) + (200 if n > 0.25 else 0)
            if best_score is None or score < best_score:
                best_score, best_t = score, t
                tmp.replace(best)
    tmp.unlink(missing_ok=True)
    if best_t is None or best_score >= 1000:
        best.unlink(missing_ok=True)
        return None
    best.replace(out)
    return best_t


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default='.')
    root = Path(ap.parse_args().root)
    media = json.loads((root / 'data/media.json').read_text())
    covers: dict[str, dict] = {}
    sims: dict[str, dict] = {}   # per split and suite: the task-level simulator names (for the cards; no task list needed)
    made = set()
    for sp in ('train', 'dev', 'test'):
        tasks = json.loads((root / f'data/tasks-{sp}.json').read_text())
        if not json.loads((root / 'data/site.json').read_text()).get('public_filtered'):
            raise SystemExit('data/ has not been through scripts/public_filter.py (make public)')
        if any((t.get('rollout') and t['rollout'].get('base') is not True) or (t.get('opus_rollout') and t['opus_rollout'].get('opus') is not True) or (t.get('media') or {}).get('model') or (t.get('media') and (t['media'] or {}).get('kind') not in RANK) for t in tasks):
            raise SystemExit(f'data/tasks-{sp}.json still has model rollouts: run scripts/public_filter.py first (make public)')
        by_b: dict[str, list] = {}
        for t in tasks:
            by_b.setdefault(t['bench'], []).append(t)
        covers[sp] = {}
        sims[sp] = {b: sorted({t.get('simulator') or '' for t in bt} - {''}) for b, bt in sorted(by_b.items())}
        for b in sorted(by_b):
            if not SLUG.match(b):
                raise SystemExit(f'suite id not usable as a path: {b!r}')
            rel = f'media/covers/{sp}-{b}.jpg'
            cands, at = ranked(by_b[b], media), None
            if (sp, b) in COVER_PIN:
                want, clip, at = COVER_PIN[(sp, b)]
                cands = [t for t in cands if t['id'] == want and t['media']['video'] == clip]
                if not cands or not public_path(root, clip):
                    raise SystemExit(f'cover pin {sp}/{b}: {want} no longer shows {clip} (or the file is missing): re-check COVER_PIN')
            t = pick(root, cands, media, root / rel, at)
            if (sp, b) in COVER_PIN and not t:
                raise SystemExit(f'cover pin {sp}/{b}: no usable frame from {COVER_PIN[(sp, b)][1]}')
            if not t:
                continue
            m = t['media']
            made.add(rel)
            covers[sp][b] = {'task': t['id'], 'kind': m['kind'], 'img': rel, 'video': m['video'], 'poster': m['poster']}
    for f in sorted((root / 'media/covers').glob('*')) if (root / 'media/covers').is_dir() else []:
        if f.relative_to(root).as_posix() not in made and (f.is_file() or f.is_symlink()):
            f.unlink()
    (root / 'data/covers.json').write_text(json.dumps({'rule': 'oracle > efe-pool-oracle > oracle-twin > efe-demo > probe > efe-demo-base > initial; '
                                                       'then solved, has log, longer video, task id; frame at 55% (30%/80%/poster/next task if too dark, bright or noisy)'
                                                       + ('; pinned: ' + ', '.join(f'{k[0]}/{k[1]}' for k in sorted(COVER_PIN)) if COVER_PIN else ''),
                                                       'covers': covers, 'sims': sims}, separators=(',', ':')))
    n = sum(len(v) for v in covers.values())
    print(f'covers: {n} (' + ', '.join(f'{k} {len(v)}' for k, v in covers.items()) + ')')


if __name__ == '__main__':
    main()
