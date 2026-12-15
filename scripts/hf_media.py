#!/usr/bin/env python3
"""Stage the site's public videos and posters for the Hugging Face dataset that serves them, and write the manifest the
pages read (run after `make public`, which also makes the covers).

Layout of the dataset (as the EFE site's MLL-Lab/embodied-exam-data):
  site/<split>/<suite>/<task>.mp4 | .jpg     each task's web video and poster
  site/covers/<split>/<suite>.jpg            each suite's cover (scripts/covers.py)
  README.md                                  the dataset card, linking back to the website

Every file is rewritten without metadata (ffmpeg -map_metadata -1; JPEGs re-encoded, so no EXIF). Reads only the public
data (data/tasks-<split>.json, data/covers.json) and the public media files under media/. Writes the staging folder
(--stage) and data/hf_media.json: the dataset's resolve URL base and, per split and task / suite, the file path with a
?v=<content hash> for cache-busting.

Upload the staging folder from the upload host (see the Makefile's hf-upload target); never from here.

Usage: scripts/hf_media.py --stage DIR [--repo Embodied-First-Exam-RL/efe-rl-site-media] [--root .]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import urllib.parse
from pathlib import Path

SITE_URL = 'https://embodied-first-exam-rl.github.io/'
SLUG = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')
SAFE_KINDS = {'oracle', 'oracle-twin', 'initial', 'probe', 'efe-demo', 'efe-pool-oracle', 'efe-demo-base', 'nop-preview'}


def sha1(p: Path) -> str:
    return hashlib.sha1(p.read_bytes()).hexdigest()


def clean_copy(src: Path, dst: Path, done: dict, rel: str) -> None:
    """`src` to `dst` without metadata: mp4 video stream only (stream-copied), jpg re-encoded (drops EXIF / comments).
    Skipped when `dst` was made from a source with the same content (`done`: rel -> source sha1)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    h = sha1(src)
    if done.get(rel) == h and dst.is_file() and dst.stat().st_size > 0:
        return
    tmp = dst.with_name(dst.stem + '.part' + dst.suffix)
    video = src.suffix.lower() == '.mp4'
    cmd = ['nice', '-n', '10', 'ffmpeg', '-nostdin', '-v', 'error', '-y', '-threads', '1', '-i', str(src),
           '-map_metadata', '-1', '-map_chapters', '-1', '-fflags', '+bitexact', '-flags', '+bitexact']
    cmd += (['-map', '0:v:0', '-an', '-sn', '-dn', '-c', 'copy', '-movflags', '+faststart', '-metadata:s:v', 'handler_name=', '-metadata', 'encoder=']
            if video else ['-frames:v', '1', '-update', '1', '-q:v', '3'])
    try:
        subprocess.run(cmd + [str(tmp)], check=True)
        tmp.replace(dst)
    finally:
        tmp.unlink(missing_ok=True)
    done[rel] = h


def vhash(p: Path) -> str:
    return hashlib.sha1(p.read_bytes()).hexdigest()[:8]


def media_file(root: Path, rel) -> Path | None:
    if not isinstance(rel, str) or not rel.startswith('media/'):
        return None
    p = (root / rel).resolve()
    return p if p.is_relative_to((root / 'media').resolve()) and p.is_file() else None


CARD = """---
license: other
pretty_name: EFE-RL splits, site media
tags:
- robotics
- embodied-ai
---

# EFE-RL splits: site media

The short web videos and posters shown on the EFE-RL splits website, <{url}>: one per published task of the train / dev /
test splits, and one cover per suite and split. Scripted-oracle videos only: each is the reference solution, replayed by
a verifier-passed oracle trial of the task's current version, for tasks on the 5 simulator services the project uses. A
task is published once it is validated, has such a video, and its split is final; more follow as they qualify. No model
rollouts, demos or initial-state videos.

Layout: `site/<split>/<suite>/<task>.mp4|.jpg`, `site/covers/<split>/<suite>.jpg`. Videos are H.264, at most 720p (never upscaled) and
20 s (longer runs are sped up). The website links each task to its files here.

Not the official Embodied First Exam; that is <https://www.embodied-first-exam.ai/>.
"""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default='.')
    ap.add_argument('--stage', required=True)
    ap.add_argument('--repo', default='Embodied-First-Exam-RL/efe-rl-site-media')
    a = ap.parse_args()
    root, stage = Path(a.root), Path(a.stage)
    site = json.loads((root / 'data/site.json').read_text())
    if not site.get('public_filtered'):
        raise SystemExit('data/ has not been through scripts/public_filter.py (make public): nothing is staged')
    stage_site = (stage / 'site').resolve() if (stage / 'site').exists() else (stage.resolve() / 'site')
    done_p = stage / '.sources.json'
    done = json.loads(done_p.read_text()) if done_p.is_file() else {}

    def target(rel: str) -> Path:
        d = (stage / rel).resolve()
        if not d.is_relative_to(stage_site):
            raise SystemExit(f'refusing to stage outside {stage_site}: {rel}')
        return d
    out = {'repo': a.repo, 'base': f'https://huggingface.co/datasets/{a.repo}/resolve/main/',
           'tree': f'https://huggingface.co/datasets/{a.repo}/tree/main/', 'tasks': {}, 'covers': {}, 'rollouts': {}, 'opus_rollouts': {}, 'originals': {}}
    keep = set()
    for sp in ('train', 'dev', 'test'):
        out['tasks'][sp] = {}
        for t in json.loads((root / f'data/tasks-{sp}.json').read_text()):
            ro = t.get('rollout')
            if (ro and not (isinstance(ro, dict) and ro.get('base') is True and not ro.get('model'))) or \
                    (isinstance(t.get('media'), dict) and (t['media'].get('model') or t['media'].get('kind') not in SAFE_KINDS)):
                raise SystemExit(f'{t["id"]}: a model rollout or unknown video kind in data/tasks-{sp}.json: run make public first')
            oro = t.get('opus_rollout')
            if oro and not (isinstance(oro, dict) and oro.get('opus') is True and not oro.get('model') and not oro.get('base')):
                raise SystemExit(f'{t["id"]}: an unknown rollout under opus_rollout in data/tasks-{sp}.json: run make public first')
            m = t.get('media')
            if not (SLUG.match(t['bench']) and SLUG.match(t['id'])):
                raise SystemExit(f'not usable as a path: {t["bench"]}/{t["id"]}')
            if isinstance(ro, dict):                       # the approved base-model rollout: <task>.base.mp4 / .jpg
                rv, rp = media_file(root, ro.get('video')), media_file(root, ro.get('poster'))
                if rv and rp:
                    ent = out['rollouts'].setdefault(sp, {})[t['id']] = {}
                    for src, ext, key in ((rv, '.base.mp4', 'video'), (rp, '.base.jpg', 'poster')):
                        rel = f"site/{sp}/{t['bench']}/{t['id']}{ext}"
                        clean_copy(src, target(rel), done, rel)
                        keep.add(rel)
                        ent[key] = f'{urllib.parse.quote(rel)}?v={vhash(stage / rel)}'
            if isinstance(oro, dict):                      # an approved Opus 5.5 rollout: <task>.opus.mp4 / .jpg
                rv, rp = media_file(root, oro.get('video')), media_file(root, oro.get('poster'))
                if rv and rp:
                    ent = out['opus_rollouts'].setdefault(sp, {})[t['id']] = {}
                    for src, ext, key in ((rv, '.opus.mp4', 'video'), (rp, '.opus.jpg', 'poster')):
                        rel = f"site/{sp}/{t['bench']}/{t['id']}{ext}"
                        clean_copy(src, target(rel), done, rel)
                        keep.add(rel)
                        ent[key] = f'{urllib.parse.quote(rel)}?v={vhash(stage / rel)}'
            og = t.get('original')                         # lead 12-15: the core's own oracle video: <task>.orig.mp4 / .jpg
            if isinstance(og, dict):
                ov_, op_ = media_file(root, og.get('video')), media_file(root, og.get('poster'))
                if ov_ and op_:
                    ent = out['originals'].setdefault(sp, {})[t['id']] = {}
                    for src, ext, key in ((ov_, '.orig.mp4', 'video'), (op_, '.orig.jpg', 'poster')):
                        rel = f"site/{sp}/{t['bench']}/{t['id']}{ext}"
                        clean_copy(src, target(rel), done, rel)
                        keep.add(rel)
                        ent[key] = f'{urllib.parse.quote(rel)}?v={vhash(stage / rel)}'
            if not isinstance(m, dict):
                continue
            v, p = media_file(root, m.get('video')), media_file(root, m.get('poster'))
            if not v or not p:
                continue
            entry = {}
            for src, ext, key in ((v, '.mp4', 'video'), (p, '.jpg', 'poster')):
                rel = f"site/{sp}/{t['bench']}/{t['id']}{ext}"
                clean_copy(src, target(rel), done, rel)
                keep.add(rel)
                entry[key] = f'{urllib.parse.quote(rel)}?v={vhash(stage / rel)}'
            out['tasks'][sp][t['id']] = entry
    covers = json.loads((root / 'data/covers.json').read_text()).get('covers', {})
    for sp, by_b in covers.items():
        if sp not in out['tasks']:
            continue
        out['covers'][sp] = {}
        for b, c in by_b.items():
            if not SLUG.match(b) or c.get('task') not in out['tasks'][sp] or c.get('kind') not in SAFE_KINDS:
                continue   # a cover shows a staged public task's video, nothing else
            src = (root / c['img']).resolve()
            if not src.is_relative_to((root / 'media/covers').resolve()) or not src.is_file():
                continue
            rel = f'site/covers/{sp}/{b}.jpg'
            clean_copy(src, target(rel), done, rel)
            keep.add(rel)
            out['covers'][sp][b] = f'{urllib.parse.quote(rel)}?v={vhash(stage / rel)}'
    # anything staged earlier that the public data no longer names is removed, so an upload with delete mirrors the site
    for f in sorted((stage / 'site').rglob('*')) if (stage / 'site').is_dir() else []:
        if (f.is_file() or f.is_symlink()) and f.relative_to(stage).as_posix() not in keep:
            f.unlink()
    for d in sorted((stage / 'site').rglob('*'), reverse=True) if (stage / 'site').is_dir() else []:
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()
    done_p.write_text(json.dumps({k: v for k, v in done.items() if k in keep}, sort_keys=True))
    (stage / 'README.md').write_text(CARD.format(url=SITE_URL))
    (root / 'data/hf_media.json').write_text(json.dumps(out, separators=(',', ':'), sort_keys=True))
    print(f"staged {len(keep)} files in {stage}; tasks with media: " + ', '.join(f'{k} {len(v)}' for k, v in out['tasks'].items()))


if __name__ == '__main__':
    main()
