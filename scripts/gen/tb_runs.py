#!/usr/bin/env python3
"""Oracle and no-op runs of efe-rl (formerly sirua) task-builder tasks for the site, with task-named outputs.

Uses efe-rl's taskbuilder.validate fast path (the task's own sim service as a local process, no containers) and keeps
each probe's data dir as OUT/<task>/<probe>/ (replay.mp4, final.json, episode.jsonl) plus run.json (probe verdict and
the oracle's output tail). Renders on the CPU (Mesa EGL, llvmpipe: NVIDIA EGL on d16 lands on GPU 0, not ours).
A task already done (run.json present for every probe) is skipped.

Usage (efe-rl's MuJoCo 4 env):  nice -n 19 envs/mj4port/bin/python scripts/gen/tb_runs.py --efe-rl EFE_RL --out OUT TASKDIR...
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

PROBES = ('oracle', 'nop_finish')


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--efe-rl', '--sirua', dest='sirua', required=True, help='the efe-rl checkout (efe_rl_all/efe-rl); --sirua is the old name')
    ap.add_argument('--out', required=True)
    ap.add_argument('--menagerie', default=os.path.join(os.environ.get('ROOT') or os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..')), 'assets/menagerie_tbimg'),
                    help="the task image's /opt/menagerie (MuJoCo Menagerie at the builder's pinned commit)")
    ap.add_argument('tasks', nargs='+')
    a = ap.parse_args()
    os.environ['TB_MENAGERIE'] = a.menagerie
    os.environ['MUJOCO_GL'] = 'egl'                          # Mesa's EGL (llvmpipe, CPU), never NVIDIA's
    os.environ['PYOPENGL_PLATFORM'] = 'egl'
    os.environ['__EGL_VENDOR_LIBRARY_FILENAMES'] = '/usr/share/glvnd/egl_vendor.d/50_mesa.json'
    os.environ['GALLIUM_DRIVER'] = 'llvmpipe'
    os.environ['LIBGL_ALWAYS_SOFTWARE'] = '1'
    for k in ('OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'LP_NUM_THREADS'):
        os.environ.setdefault(k, '2')
    sys.path.insert(0, a.sirua)
    from taskbuilder import validate as V                     # noqa: E402

    real_mkdtemp = tempfile.mkdtemp
    for t in a.tasks:
        task = Path(t)
        dest = Path(a.out) / task.name
        if all((dest / p / 'run.json').is_file() for p in PROBES):
            continue
        for probe in PROBES:
            pd = dest / probe
            if (pd / 'run.json').is_file():
                continue
            made = []

            def mkdtemp(*args, prefix=None, **kw):                # the probe's data dir -> a temp dir we keep
                d = real_mkdtemp(*args, prefix=prefix, **kw)
                if prefix == 'tb-val-':
                    made.append(d)
                return d
            V.tempfile.mkdtemp = mkdtemp
            t0 = time.time()
            try:
                res = V.validate(task, [probe])
                r = res['probes'][0]
            except Exception as e:                                # noqa: BLE001
                r = {'probe': probe, 'ok': False, 'error': repr(e)[:400]}
            finally:
                V.tempfile.mkdtemp = real_mkdtemp
            if pd.exists():
                shutil.rmtree(pd)
            if made:
                shutil.copytree(made[-1], pd, ignore=shutil.ignore_patterns('*.f64', 'trajectory.npz', 'server.pid', 'calls'))
                for d in made:
                    shutil.rmtree(d, ignore_errors=True)
            else:
                pd.mkdir(parents=True, exist_ok=True)
            r.update(task=task.name, wall_s=round(time.time() - t0, 1))
            (pd / 'run.json').write_text(json.dumps(r, indent=1))
            print(f"{task.name} {probe}: success={r.get('success')} ok={r.get('ok')} {r.get('error') or ''}", flush=True)


if __name__ == '__main__':
    main()
