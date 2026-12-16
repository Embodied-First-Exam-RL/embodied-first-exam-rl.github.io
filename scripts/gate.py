#!/usr/bin/env python3
"""The publishing gate (owner decision 53): which tasks the public site may show, and why every other task is held.

A task is published when it is (1) confirmed OK, (2) has a scripted-oracle video, (3) is in a final split:
  train / dev   in the current pool (eval/efe/splits/pools/{train,val}.json), mode standard; oracle 1 and nop 0 from
                normally finished trials with a real verifier verdict (index_runs.py `normal`). The registry's own
                validation record (MAST run + lease) is used where it has one. Admitted only on an Opus success
                (decision 47, no oracle) = held.
  test          EFE core tasks (subsets test, test_core_other, test_rtx) that pass the same evidence check; LIBERO
                test_ext (clean seeds only: the registry's `defective` seeds are never listed). Held: our test variants,
                test_optional (pending an owner decision), tasks with a fix / sandbox twin, OWNER_HOLD_TEST benchmarks,
                RT-core-only tasks that are not H100-verified.
  everywhere    mode standard only (privileged / realtime held for now); HOLD_BENCHES held.
  EFE verbatim tasks (paths tasks/... or @efe/...): EFE's own validation (task.toml oracle = "full", validated marker
  not false) counts as the nop-0 evidence (lead, 2026-12-14); oracle 1 is still a verifier-passed oracle trial, the
  one whose video is shown (ours, or the EFE evaluation pool's).
The video is always that oracle trial's: no EFE demo, initial state, twin or model rollout.

Writes --out (JSON, outside the repo): {"rules": ..., "tasks": {task: {split, bench, publish, reason, video, oracle, nop,
seeds}}} and prints counts per split and benchmark. build_data.py --gate reads it.

Usage: scripts/gate.py --splits DIR --runs INDEX --efe EFE [--efe-pool FILE] [--h100 FILE] --out FILE
"""
from __future__ import annotations

import argparse
import collections
import json
import sys
import os
import re
import subprocess
import tomllib
from pathlib import Path

HOLD_BENCHES = {'sirua-tb'}                      # owner: the task-builder tasks are out entirely
OWNER_HOLD_TEST = {'dextoolbench': 'owner list: oracle fails (solvability)',
                   'robowits': 'owner list: start-state drift'}
HOLD_TASKS = {f'libero-{t}-standard': 'to be re-versioned (decision 52: seeds inheriting seed 0\'s solution rows)'
              for t in ('10-t03', '10-t05', '10-t07', '10-t08', 'goal-t05', 'goal-t09', 'spatial-t04')}   # lead 2026-12-14
# owner decision 54: a task is shown only if its oracle video comes from one of the 5 adopted simulator services
# (efe-rl-coord docs/design/SIM_SERVICES.md section 0). Image (as the task dir declares it: compose image / Dockerfile FROM /
# an inlined '# >>> images/<name>/Dockerfile' recipe) -> (service or None, the engine pin and where it was read).
# An image not in this table is unknown = held.
# the shared digest helper signals a task's content problem with RuntimeError / ValueError (gpu_pin, trial_digests,
# harness_rewrite); anything else (ImportError, a wrong interpreter, ...) is a broken environment and aborts the gate
NON_RT_SERVICES = ('S1 mj4', 'S2 newton', 'S4 sapien3', 'S5 topogym')   # need no RT cores (only S3 Isaac Sim does)
HELPER_ROW_ERRORS = (RuntimeError, ValueError)
try:                                                     # a task's malformed compose / recipe YAML is its content too (review r48)
    import yaml as _yaml
    HELPER_ROW_ERRORS += (_yaml.YAMLError,)
except ImportError:                                      # no yaml here: the helper's self-test below stops the build anyway
    pass
SELFTEST_DIR = '@ports/efe_core/behavior-1k/behavior-assembling-gift-baskets-i00-privileged'
SELFTEST_REGISTERED = 'sha256:978645aabf8524d04884a2c5e9a463c4971b4e64baeb450cd99e614fce580e9a'
SELFTEST_TRIAL = 'sha256:508c47cf80cd557780eb372dbaca71a24cb3e49ebd8eee8c70c6be1c66ea3609'   # efesync_core_v3_nop_gpu, recipe + gpu 3

READY_BADGE = 'ready: no oracle video (decision 74)'               # shown with its scene preview
READY_PENDING = 'ready: scene preview pending (decision 74)'      # valid item, no nop video on record yet
READY_BLACK = 'ready: privileged replay renders no image (decision 74)'   # privileged topogym form: valid, no picture
# lead 12-16 (site video gap): an oracle trial of the row's form, verifier-passed and with a video, is on record, but no
# accepted rule ties it to the current content yet: the run exists, the publishing check is what is pending
PUBLISH_CHECK = 'video pending: publish check'
PENDING_BADGES = ('video pending: oracle run', PUBLISH_CHECK, 'video pending: simulator migration',
                  'video pending: simulator migration (Newton version bump)')
# the registry's string form of a decision-64 carry-over (provenance.carry_over), as numbers_all.py reads it
CARRY_STR = re.compile(r'carry-over from (sha256:)?([0-9a-f]{64}) -> (sha256:)?([0-9a-f]{64})')

IMAGE_SERVICE = {
    'localhost/efe-rl/mj4-base:0.3': ('S1 mj4', 'MuJoCo 4.0.1 (registry provenance of the mj4 variants: "shared MuJoCo 4.0.1 base")'),
    'localhost/efe-rl/mj4-base:0.4': ('S1 mj4', 'MuJoCo 4.0.1 (registry provenance: "shared MuJoCo 4.0.1 base (mj4-base:0.4)"; '
                                      'sim_unify/bases/mj4-base-0.4.Dockerfile FROM mj4-base:0.3)'),
    'localhost/efe-rl/mj4-bigym2:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (sim_unify/bases/mj4-bigym2.Dockerfile @ ee7f75b4: FROM mj4-base:0.4, '
                                        'adds only bigym packages from efe:bigym2-0.1.1; no mujoco package copied or installed)'),
    'localhost/efe-rl/mj4-vlabench:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (sim_unify/bases/mj4-vlabench.Dockerfile @ efe-rl main: FROM mj4-base:0.4 '
                                          '+ VLABench asset COPY layers only)'),
    'localhost/efe-rl/mj4-casa-robocasa:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (casa lane: FROM mj4-base:0.4 + LABEL efe.base; efe-rl splits/mj4_base_check.py LANE_BASE)'),
    'localhost/efe-rl/mj4-casa-robocasa-gr1:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (casa lane: FROM mj4-base:0.4; mj4_base_check.py LANE_BASE)'),
    'localhost/efe-rl/mj4-casa-robocasa365:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (casa lane: FROM mj4-base:0.4; mj4_base_check.py LANE_BASE)'),
    'localhost/efe-rl/mj4-molmo:0.3': ('S1 mj4', 'MuJoCo 4.0.1 (sim_unify/bases/mj4-molmo.Dockerfile on mj4-base:0.4; its --no-deps wheels leave '
                                       'the base mujoco 4.0.1 in place; mj4_base_check.py LANE_BASE)'),
    'localhost/efe-rl/mj4-robopaint:0.6': ('S1 mj4', 'MuJoCo 4.0.1 (sim_unify/bases/mj4-robopaint.Dockerfile: FROM mj4-base:0.3 + libmypaint '
                                           'and the MuJoCo brush backend, no SAPIEN; mj4_base_check.py LANE_BASE: its first 58 layers '
                                           'are mj4-base:0.3\'s; the test robopaint runtime forms, lead 12-16)'),
    'localhost/efe-rl/mj4-robopaint:0.7': ('S1 mj4', 'MuJoCo 4.0.1 (decision 79 apt-public twin of mj4-robopaint:0.6: the same lane plus one '
                                           'layer that changes only /etc/apt/sources.list.d/debian.sources; mj4_base_check.py LANE_BASE: '
                                           'mj4-base:0.3 below it unchanged)'),
    'pip:mujoco==4.0.1': ('S1 mj4', 'MuJoCo 4.0.1 pinned in the sim recipe (pip install mujoco==4.0.1; the MuJoCo-4 ports of robolab / yamlab / embodiedswe)'),
    'inline:ambench@isaacsim==5.1.0': ('S3 isaac51', 'Isaac Sim 5.1.0 (EFE d069b7e1cf images/ambench/requirements.lock: isaacsim==5.1.0.0; Isaac Lab f4aa17f)'),
    'inline:yamlab@isaacsim==5.1.0': ('S3 isaac51', 'Isaac Sim 5.1.0 (EFE d069b7e1cf images/yamlab/requirements.lock: isaacsim==5.1.0.0; Isaac Lab f4aa17f)'),
    'inline:robolab@uv-extra=isaac51': ('S3 isaac51', 'Isaac Sim 5.1.0 (EFE images/robolab: uv sync --frozen --extra isaac51 on its uv.lock, isaacsim 5.1.0.0; RoboLab v0.3.1 / Isaac Lab 2.3.2)'),
    'ghcr.io/mll-lab-nu/efe-private:embodiedswe-0.3.0': ('S3 isaac51', 'Isaac Sim 5.1 (EFE 80cac7a5a22 images/embodiedswe/Dockerfile: robolab-base, uv sync --extra isaac51; Isaac Lab 2.3.2)'),
    'docker.io/stanfordvl/behavior:3.9.2': ('S3 isaac51', 'OmniGibson 3.9.2 / Isaac Sim 5.1.0 (EFE d069b7e1cf images/behavior/README.md: base stanfordvl/behavior:3.9.2)'),
    'stanfordvl/behavior:3.9.2': ('S3 isaac51', 'OmniGibson 3.9.2 / Isaac Sim 5.1.0 (EFE images/behavior/README.md)'),
    'inline:behavior': ('S3 isaac51', 'OmniGibson 3.9.2 / Isaac Sim 5.1.0 (the behavior recipe on stanfordvl/behavior:3.9.2; EFE images/behavior/README.md)'),
    'inline:ispatialgym': ('S3 isaac51', 'Isaac Sim 5.1.0 (EFE d069b7e1cf images/ispatialgym/pip.lock: isaacsim-*==5.1.0.0; on behavior:3.9.2)'),
    'ghcr.io/mll-lab-nu/efe:robopaint-0.2.0': ('S4 sapien3', 'SAPIEN 3.0.3 + ManiSkill 3.0.1 (EFE d069b7e1cf images/robopaint/requirements.lock)'),
    'localhost/sirua/efe-cpuvar:robopaint-0.2.0-lvp3': ('S4 sapien3', 'SAPIEN 3.0.3 (efe-rl cpu_variants/images/Dockerfile.lvp: FROM efe:robopaint-0.2.0 + Mesa lavapipe/Xvfb only)'),
    'localhost/sirua/efe-cpuvar:pandadyn-0.2.0-lvp3': ('S4 sapien3', 'SAPIEN 3.0.3 (efe-rl cpu_variants/images/Dockerfile.lvp: FROM efe:pandadyn-0.2.0 + Mesa lavapipe/Xvfb only)'),
    'localhost/sirua/robodojo-mj4:0.1.4': ('S1 mj4', 'MuJoCo 4.0.1 (ports/robodojo/images: FROM sirua-tb/mujoco4:0.1.0, mujoco==4.0.1; 0.1.4 = asset overlay, FIDELITY.md)'),
    'ghcr.io/mll-lab-nu/efe:ikea-mujoco-sim-0.4.0': ('S5 topogym', 'MuJoCo 3.14.0 EPA-patched + raster (lead 12-14: SIM_SERVICES lists ikea-mujoco-sim-0.4.0 under S5)'),
    'localhost/efe-rl/simsvc-pilot-eom:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (recipe mj4M_scratch/pilot/build/eom/Dockerfile: pip mujoco==4.0.1 and asserts '
                                              'mujoco.__version__ == "4.0.1"; registry auditor Check 15: top layer swaps libmujoco 3.3.7 for 4.0.1)'),
    'localhost/efe-rl/mj4-ct-private:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15; efe-rl sim_unify/bases/mj4-ct-private.Dockerfile @ 4a23812a: '
                                            'FROM mj4-base:0.3 + COPY of the roboengineer private plant trees only, sim/tests side; registry '
                                            'manifest sha256:9e6e9a90 layers hold only mujoco-4.0.1.dist-info)'),
    'localhost/efe-rl/mj4-esw:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-14; efe-rl d16-tmig-g6 tmig_g6/mj4-esw.Dockerfile: FROM mj4-base:0.4 + '
                                     'pip pin==4.1.0 usd-core==25.11; registry manifest sha256:a3754bf7 layers hold only mujoco-4.0.1.dist-info)'),
    'localhost/efe-rl/mj4-kinder:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-14; efe-rl sim_unify/bases/mj4-kinder.Dockerfile @ f13dde62: on mj4-base:0.3, '
                                        'removes kinder\'s own mujoco copy, asserts mujoco.__version__ == "4.0.1" at build; registry manifest '
                                        'sha256:d7e78e04: site-packages mujoco-4.0.1, the /opt/kinder-sp mujoco 3.3.7 copy whited out)'),
    'localhost/efe-rl/simsvc-pilot-robotwin:0.1': ('S4 sapien3', 'SAPIEN 3.0.3 (lead 12-14; efe-rl d16-tmig-g5 g5/make_forms.py: efe:robotwin-0.1.2 + the '
                                                   'sapien 3.0.3 wheel; registry manifest sha256:2581ce34 layers hold sapien-3.0.3.dist-info, no 3.0.0b1)'),
    'localhost/sirua-tb/mujoco4:0.1.0': ('S1 mj4', 'MuJoCo 4.0.1 (efe-rl-data images/sirua-tb/mujoco4/Dockerfile: mujoco==4.0.1)'),
    'localhost/sirua/robodojo-mj4-train:0.1.0': ('S1 mj4', 'MuJoCo 4.0.1 (efe-rl robodojo_mj4/assets.py: FROM robodojo-mj4:0.1.0; '
                                                 'ports/robodojo/images/Dockerfile: FROM sirua-tb/mujoco4:0.1.0, mujoco==4.0.1)'),
    'ghcr.io/mll-lab-nu/efe:pandadyn-0.2.0': ('S4 sapien3', 'SAPIEN 3.0.3 (EFE images/pandadyn: sapien==3.0.3, since the image was made)'),
    'ghcr.io/mll-lab-nu/efe:roboarc-0.2.0': ('S5 topogym', 'MuJoCo 3.14.0 + Newton 1.6.1 + Genesis 1.2.1 (EFE images/roboarc); '
                                             'only with the MuJoCo raster renderer (environment/sim/zz_rcb_raster.pth), never Nyx'),
    'localhost/efe-rl/behavior-newton-sim:0.7': ('S2 newton', 'Newton 1.9.0 + MuJoCo-Warp 4.1.0 (decision 54a; lead 12-14: G7\'s Newton 1.9 image is S2 once its pins check; '
                                                   'registry manifest sha256:20018c33: top layer has newton-1.9.0 / mujoco_warp-4.1.0 / warp_lang-1.20.0 dist-info '
                                                   'and whites out the base layer\'s newton-1.7.0 / mujoco_warp-3.15.0 / warp_lang-1.17.0)'),
    'localhost/efe-rl/behavior-newton-sim:0.8': ('S2 newton', 'Newton 1.9.0 + MuJoCo-Warp 4.1.0 (decision 54a; lead 12-15: 0.7 + the convex-contact fix; '
                                                   'registry manifest sha256:4a1bf460: layers 0-4 = 0.7\'s, top layer adds newton-1.9.0 / mujoco_warp-4.1.0 / '
                                                   'warp_lang-1.20.0 and whites out newton-1.7.0 / mujoco_warp-3.15.0 / warp_lang-1.17.0 + opaque package dirs)'),
    'localhost/efe-rl/mj4-eom-soccer:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id d0b580bc3cc1: the sim interpreter /usr/local/bin/python3 imports mujoco 4.0.1, the only mujoco dist-info)'),
    'localhost/efe-rl/mj4-eom-soccer-joint-cpu:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id 7360469d9f67: the sim interpreter /usr/local/bin/python3 imports mujoco 4.0.1, the only mujoco dist-info)'),
    'localhost/efe-rl/mj4-eom-soccer-joint-gpu:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id 041c34460c2a: the sim interpreter /usr/local/bin/python3 imports mujoco 4.0.1 (pip-installed and asserted at build); /opt/train is the agent-side training kit (mjlab: mujoco 3.11.0 + MuJoCo-Warp 3.11.0), not the simulator)'),
    'localhost/efe-rl/mj4-eom-tabletennisg1:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id 3450ec68eddb: the sim interpreter /usr/local/bin/python3 imports mujoco 4.0.1, the only mujoco dist-info)'),
    'localhost/efe-rl/mj4-eom-tabletennisg1-seat:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id 1f05a24fd16f: the sim interpreter /usr/local/bin/python3 imports mujoco 4.0.1 (pip-installed and asserted at build); /opt/train is the agent-side training kit (mujoco 3.11.0 + MuJoCo-Warp 3.11.0), not the simulator)'),
    'localhost/efe-rl/mj4-quadrotor-landing:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id 9ee3538f118c: the sim interpreter /usr/local/bin/python3 imports mujoco 4.0.1, the only mujoco dist-info)'),
    'localhost/efe-rl/mj4-maniguard:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id badadbaa983c: the sim interpreter /usr/local/bin/python3 imports mujoco 4.0.1, the only mujoco dist-info)'),
    'localhost/efe-rl/mj4-robolab:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id ec47fad9c106: the sim interpreter /usr/local/bin/python3 imports mujoco 4.0.1, the only mujoco dist-info)'),
    'localhost/efe-rl/mj4-robowits:0.4': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id abd26c9a4b1a: the sim interpreter /usr/local/bin/python3 imports mujoco 4.0.1, the only mujoco dist-info)'),
    'localhost/efe-rl/mj4-esw:0.2': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id ac851bf10872: the sim interpreter /usr/local/bin/python3 imports mujoco 4.0.1, the only mujoco dist-info)'),
    'localhost/efe-rl/mj4-esw:0.3': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id 5b74455aaeba: the sim interpreter /usr/local/bin/python3 imports mujoco 4.0.1, the only mujoco dist-info)'),
    'localhost/efe-rl/mj4-esw-g1:0.1': ('S1 mj4', 'MuJoCo 4.0.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id 025655ab1421: the sim interpreter /usr/local/bin/python3 imports mujoco 4.0.1, the only mujoco dist-info)'),
    'localhost/efe-rl/robodojo-newton-sim:0.2': ('S2 newton', 'Newton 1.9.0 + MuJoCo-Warp 4.1.0 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id 335c1905a2d0: /usr/local/bin/python3 imports newton 1.9.0, mujoco_warp 4.1.0, mujoco 4.1.0, warp 1.20.0; no other engine dist-info)'),
    'localhost/efe-rl/simsvc-pilot-robowits-g121:0.1': ('S5 topogym', 'MuJoCo 3.14.0 + Newton 1.6.1 + Genesis 1.2.1 (lead 12-15, release 64: probed in the image: each python3 imports mujoco / newton / mujoco_warp / warp / genesis and prints __version__, plus an engine dist-info scan; image id f53aca5e99de: /usr/local/bin/python3 imports mujoco 3.14.0, newton 1.6.1, genesis 1.2.1 = the S5 pins of efe:roboarc-0.2.0)'),
    'localhost/efe-rl/behavior-newton-sim:0.4': (None, 'Newton 1.7 + MuJoCo-Warp 3.15 (b1k_newton FIDELITY D13); S2 pins Newton 1.9 + MuJoCo-Warp 4.1 (decision 54a)'),
    'ghcr.io/mll-lab-nu/efe:robotwin-0.1.2': (None, 'SAPIEN 3.0.0b1 (EFE images/robotwin); S4 pins SAPIEN 3.0.3'),
    'inline:maniguard@isaacsim==4.5.0.0': (None, 'Isaac Sim 4.5.0 (EFE images/maniguard: isaacsim==4.5.0.0); S3 pins 5.1.0'),
    'inline:robodojo@isaacsim==5.1.0': ('S3 isaac51', 'Isaac Sim 5.1.0 + RoboDojo\'s Isaac Lab 2.3 fork (afca7b0) + cuRobo fork '
                                         '(EFE images/robodojo recipe, inlined in the task: isaacsim[all,extscache]==5.1.0)'),
    'inline:vlabench': (None, 'MuJoCo 3.2.2 (EFE images/vlabench)'),
    'ghcr.io/mll-lab-nu/efe:vlabench-0.2.0': (None, 'MuJoCo 3.2.2 (EFE images/vlabench)'),
    'ghcr.io/mll-lab-nu/efe:abc-sim-0.6.0': (None, 'MuJoCo 3.6.0 (EFE images/abc-sim)'),
    'ghcr.io/mll-lab-nu/efe:bigym2-0.1.1': (None, 'MuJoCo 3.8.1 (EFE images/bigym2)'),
    'ghcr.io/mll-lab-nu/efe:dexhand-0.2.0': (None, 'MuJoCo 3.4.0 (EFE images/dexhand)'),
    'ghcr.io/mll-lab-nu/efe:dexjoco-0.1.2': (None, 'MuJoCo 3.4.0 (EFE images/dexjoco)'),
    'ghcr.io/mll-lab-nu/efe:embodied-olympics-fun-0.2.1': (None, 'MuJoCo 3.3.7 (EFE images/embodied-olympics-fun)'),
    'ghcr.io/mll-lab-nu/efe:ese-0.5.7': (None, 'MuJoCo 3.8.1 (EFE images/ese)'),
    'ghcr.io/mll-lab-nu/efe:libero-max-0.1.1': (None, 'MuJoCo 3.2.6, robosuite 1.4 (EFE images/libero-max)'),
    'ghcr.io/mll-lab-nu/efe:metaworld-0.1.0': (None, 'MuJoCo 3.3.x (EFE images/metaworld)'),
    'ghcr.io/mll-lab-nu/efe:mujoco-0.1.2': (None, 'MuJoCo 3.3.7 (EFE images/mujoco)'),
    'ghcr.io/mll-lab-nu/efe:robocasa-0.1.0': (None, 'MuJoCo 3.2.6 (EFE images/robocasa)'),
    'ghcr.io/mll-lab-nu/efe:robocasa-gr1-0.1.0': (None, 'MuJoCo 3.2.6 (EFE images/robocasa-gr1)'),
    'ghcr.io/mll-lab-nu/efe:robocasa365-0.1.0': (None, 'MuJoCo 3.3.1 (EFE images/robocasa365)'),
    'ghcr.io/mll-lab-nu/efe-private:sirua-molmospaces-trv-0.2.5.1': (None, 'MuJoCo 3.5.0 (EFE images/molmospaces base)'),
}
# decision 64d (apt-mirror re-versions, lead 12-16): FROM-swap twins = the predecessor image plus one layer that changes only
# /etc/apt/sources.list.d/debian.sources (base_proof per form in the registry); same service and engine as the predecessor.
# A twin listed here that is already in the table, or whose predecessor is not, stops the import (fail closed).
APT_TWINS = {
    'localhost/sirua-tb/mujoco4:0.1.1': 'localhost/sirua-tb/mujoco4:0.1.0',
    'localhost/sirua/robodojo-mj4-train:0.1.1': 'localhost/sirua/robodojo-mj4-train:0.1.0',
    'localhost/sirua/robodojo-mj4:0.1.5': 'localhost/sirua/robodojo-mj4:0.1.4',
    'localhost/efe-rl/mj4-ct-private:0.2': 'localhost/efe-rl/mj4-ct-private:0.1',
    'localhost/efe-rl/mj4-kinder:0.2': 'localhost/efe-rl/mj4-kinder:0.1',
}
# local images seen in the registry that are deliberately NOT mapped (= held, as any unknown image): listed so that the
# registry-image test (scripts/test_gate.py RegistryImages) fails only on a NEW unmapped local tag. Each needs a decision.
HELD_LOCAL_IMAGES = {
    'localhost/efe-rl/behavior-newton-sim-base:0.2': 'Newton 1.7, not the adopted S2 Newton 1.9 + MuJoCo-Warp 4.1 (behavior-newton train:a)',
    'localhost/efe-rl/mj4-esw-train:0.1': 'embodiedswe train lane on mj4-base:0.4 (efe-rl mj4_base_check LANE_BASE); not reviewed for the table yet',
    'localhost/efe-rl/mj4-ikea:0.1': 'roboarc ikea MuJoCo 4 lane; not reviewed for the table yet',
    'localhost/efe-rl/mj4-pandadyn:0.5': 'pandadyn MuJoCo 4 lane, superseded by :0.6 in the forms reviewed; not reviewed for the table yet',
    'localhost/efe-rl/mj4-robotwin:0.7': 'robotwin MuJoCo 4 lane; not reviewed for the table yet',
    'localhost/efe-rl/mj4-topogym:0.6': 'roboarc topogym MuJoCo 4 lane; not reviewed for the table yet',
}
for _twin, _pred in APT_TWINS.items():
    if _twin in IMAGE_SERVICE or _pred not in IMAGE_SERVICE:
        raise SystemExit(f'gate: APT_TWINS {_twin} -> {_pred}: twin already mapped or predecessor unknown')
    IMAGE_SERVICE[_twin] = (IMAGE_SERVICE[_pred][0], f'{IMAGE_SERVICE[_pred][1]}; {_twin} = its apt-sources twin (decision 64d)')
INFRA_IMAGE = re.compile(r'efe:monitor-|^(docker\.io/)?(library/)?(?:python|debian|ubuntu|alpine)(?:[:@]|$)|efe:[a-z0-9-]*-files-|sirua-tb/client:'
                         r'|^(docker\.io/)?nvidia/cuda:')   # OS / CUDA base layers: no engine (an inlined recipe carries it)
ENGINE_PIN = re.compile(r'\bisaacsim(?:\[[^\]]*\])?==([0-9][0-9.]*)')   # the engine pin read from an inlined recipe


def resolve_task_path(p: str, efe: Path, efe_rl: Path | None) -> Path:
    """A registry task path: '@efe/<rel>' and 'tasks/<rel>' under the EFE checkout, '@<name>/<rel>' under the workspace dir
    efe-rl's efe_rl/paths.py LAYOUT names (efe-rl/data/<...>, the task builder's data/tasks), an absolute path as is.
    An unknown anchor raises (fail closed)."""
    if p.startswith('/'):
        return Path(p)
    if p.startswith('@'):
        anchor, rel = p[1:].split('/', 1)
        if anchor == 'efe':
            return Path(efe) / rel
        roots = {'ports': 'data/ports', 'train': 'data/train', 'train_work': 'data/train_work', 'variants': 'data/variants',
                 'v2': 'data/v2', 'runs': 'exps/runs', 'baseline': 'exps/baseline'}
        if efe_rl is not None and anchor in roots:
            return Path(efe_rl) / roots[anchor] / rel
        if efe_rl is not None and anchor == 'tb_data':
            return Path(efe_rl).parent / 'efe-rl-taskbuilder/data/tasks' / rel
        if efe_rl is not None and anchor == 'efe-rl':
            return Path(efe_rl) / rel
        raise SystemExit(f'task path {p}: anchor @{anchor} cannot be resolved (give --efe-rl)')
    return Path(efe) / p


def task_images(env: Path) -> list[str]:
    """The simulator images a task dir declares (compose image:, Dockerfile FROM, inlined EFE image recipes)."""
    refs = set()
    for f in sorted(env.rglob('*compose*.y*ml')) + sorted(env.rglob('*Dockerfile*')):
        text = f.read_text(errors='replace')
        stages = {x.lower() for x in re.findall(r'(?im)^\s*FROM\s+(?:--platform=\S+\s+)?\S+\s+AS\s+(\S+)', text)}
        for l in text.splitlines():
            m = re.match(r'\s*image:\s*(\S+)', l) or re.match(r'\s*FROM\s+(?:--platform=\S+\s+)?(\S+)', l, re.I)
            if m and m.group(1).lower() in stages and not l.lstrip().lower().startswith('image:'):
                continue                                  # FROM <a build stage of this file>: not an image (G0)
            if m and m.group(1).startswith('$'):
                refs.add(m.group(1))                      # an image we cannot resolve: unknown, so held
                continue
            if m and not INFRA_IMAGE.search(m.group(1)):
                refs.add(m.group(1).split('@')[0])
            m = re.match(r'#\s*>>>\s*images/([A-Za-z0-9_.-]+)/Dockerfile', l)
            if m:                                         # an inlined EFE image recipe: identified with its engine pin
                pins = sorted(set(ENGINE_PIN.findall(text)))
                extras = sorted(set(re.findall(r'uv sync\b[^\n]*--extra (isaac\d\d)\b', text)))
                refs.add(f'inline:{m.group(1)}' + ''.join(f'@isaacsim=={v}' for v in pins) + ''.join(f'@uv-extra={x}' for x in extras))
        if 'Dockerfile' in f.name:                        # a sim built on a plain python base with a pinned pip MuJoCo
            for v in sorted(set(re.findall(r'(?m)^\s*RUN\b[^\n]*\bpip3? install\b[^\n]*\bmujoco==([0-9][0-9.]*)', text))):
                refs.add(f'pip:mujoco=={v}')
    return sorted(refs)


PAUSED_BENCHES = {'dexhand'}                    # notice 2026-12-14: paused until rebuilt on the Luna robot
# lead 12-16: scoped exceptions to a pause, (benchmark, split). Test dexhand: its runtime forms are the Luna -> MuJoCo 4 builds
# (robot gento-luna-v3.0-sharpa-wave), so "until rebuilt on Luna" no longer holds there; train / val dexhand stays paused
# (stale, built on the old robot)
PAUSE_EXCEPT = {('dexhand', 'test')}


def paused(e: dict) -> bool:
    """A registry entry of a paused benchmark, unless its (benchmark, split) is a scoped exception."""
    return e.get('benchmark') in PAUSED_BENCHES and (e.get('benchmark'), e.get('split')) not in PAUSE_EXCEPT
CORE_SUBSETS = ('test', 'test_core_other', 'test_rtx')
TEST_EXT_BENCHES = ('libero', 'robodojo')        # registered test_ext ports (decision 37): clean seeds only
TWIN_HOLD = ('fix_variant', 'sandbox_variant')
RULES = ('train/dev: pool + standard + oracle 1 / nop 0 from normally finished trials (registry record first); '
         'test: EFE core (test, test_core_other, test_rtx if H100-verified) or LIBERO test_ext clean seeds; '
         'held: privileged/realtime, sirua-tb, 7 LIBERO test_ext tasks to be re-versioned (decision 52), test variants, test_optional, fix/sandbox twins, owner list (dextoolbench, robowits); '
         'decision 54: the task dir\'s simulator image must map to one of the 5 services (image_service table), unknown = held; '
         'EFE verbatim tasks: EFE validation (oracle="full", validated marker) = nop-0 evidence, oracle 1 = the shown verifier-passed oracle trial; '
         'video = that oracle trial only')


# decision 87 / 87a / 87b: the per-task "task ready" / "oracle ready" labels. Test: from the registry alone, computed as the
# sprint's numbers.py does; train / dev: from this gate's own rows (published or decision-74
# ready on S1 / S2, and its oracle trial). Only booleans and mode names reach the site (no form names, reasons or services).
RD_MODES = ('privileged', 'realtime', 'standard')
RD_SUFFIX = re.compile(r'-(standard|privileged|realtime)$')    # the pages' baseOf(): one card = one base name per suite


def _rd_mode(name: str) -> str:
    return next((m for m in RD_MODES if name.endswith('-' + m)), 'standard')


def _rd_service_ok(e: dict) -> bool:
    svc = str(((e.get('provenance') or {}).get('migration') or {}).get('service') or '')
    return svc.startswith('S1 MuJoCo 4') or svc.startswith('S2 Newton')


def _rd_has_oracle(e: dict) -> bool:
    m = (e.get('provenance') or {}).get('migration') or {}
    return any(isinstance(m.get(k), dict) and m[k].get('reward') in (1, 1.0, '1') for k in ('oracle', 'oracle_resolve', 'oracle_own'))


def registry_readiness(reg: dict) -> dict:
    """Decision 87b per test core task (numbers.py): task ready = every mode dir has a registered core form on S1 MuJoCo 4 /
    S2 Newton, not stale, no qa_hold; oracle ready = every mode dir has such a form with its own oracle (reward 1).
    -> {task: {'modes': {mode: {'ready', 'oracle', 'dir'}}, 'task_ready', 'oracle_ready'}}"""
    cores = {k: v for k, v in sorted(reg.items()) if v.get('split') == 'test' and not v.get('core_form') and not v.get('variant_of')}
    if (nv := sum(1 for v in reg.values() if v.get('split') == 'test' and not v.get('core_form') and v.get('variant_of'))):
        print(f'decision 87b: WARNING {nv} test variants (variant_of, not core_form) left out; numbers.py would count them')
    forms = collections.defaultdict(list)
    for k, e in reg.items():
        if e.get('split') == 'test' and e.get('core_form'):
            v, core = e.get('variant_of'), e.get('core_of')
            md = v if v in cores else (f'{core}-{_rd_mode(k)}' if core and f'{core}-{_rd_mode(k)}' in cores else
                                       core if core in cores else None)
            if md:
                forms[md].append(e)
    info = {}
    for md in cores:
        ok = [e for e in forms.get(md, []) if _rd_service_ok(e) and not ((e.get('provenance') or {}).get('stale')
                                                                         or (e.get('provenance') or {}).get('qa_hold'))]
        info[md] = {'ready': bool(ok), 'oracle': any(_rd_has_oracle(e) for e in ok), 'dir': md}
    tasks = collections.defaultdict(dict)
    for md, e in cores.items():
        t, m = e.get('core_of') or RD_SUFFIX.sub('', md), _rd_mode(md)
        if m in tasks[t]:
            print(f'decision 87b: WARNING {t} has two {m} mode dirs ({tasks[t][m]}, {md}); numbers.py keeps the later')
        tasks[t][m] = md
    return {t: {'modes': {m: info[md] for m, md in sorted(mm.items())}, 'task_ready': all(info[md]['ready'] for md in mm.values()),
                'oracle_ready': all(info[md]['oracle'] for md in mm.values())} for t, mm in sorted(tasks.items())}


def registry_run_forms(reg: dict) -> dict:
    """numbers.py's run_form per test core mode dir: of its ready forms (S1 MuJoCo 4 / S2 Newton, not stale, no qa_hold), the
    first with its own oracle, else the first (registry order). -> {mode dir: form name}; ready mode dirs only."""
    cores = {k for k, v in reg.items() if v.get('split') == 'test' and not v.get('core_form') and not v.get('variant_of')}
    ready = collections.defaultdict(list)
    for k, e in reg.items():
        if e.get('split') == 'test' and e.get('core_form'):
            v, core = e.get('variant_of'), e.get('core_of')
            md = v if v in cores else (f'{core}-{_rd_mode(k)}' if core and f'{core}-{_rd_mode(k)}' in cores else
                                       core if core in cores else None)
            p = e.get('provenance') or {}
            if md and _rd_service_ok(e) and not (p.get('stale') or p.get('qa_hold')):
                ready[md].append((k, e))
    return {md: next((k for k, e in fs if _rd_has_oracle(e)), fs[0][0]) for md, fs in ready.items()}


MIG_SERVICES = (('S1 MuJoCo 4', 'S1 mj4'), ('S2 Newton', 'S2 newton'))   # registry migration.service -> site service


def migrated_service(e: dict) -> str | None:
    svc = str(((e.get('provenance') or {}).get('migration') or {}).get('service') or '')
    return next((s for p, s in MIG_SERVICES if svc.startswith(p)), None)


def per_task_file(path: str, data_repo: str, regdoc: dict) -> dict | None:
    """The registrar's published numbers.py --per-task --json output, only if it was computed from this
    very registry (its efe-rl-data commit's splits/registry.json has the same content_sha256); else None."""
    want = regdoc.get('content_sha256')
    try:
        doc = json.loads(Path(path).read_text())
        rev = str((doc.get('summary') or {}).get('registry') or '')
        if not want or not re.fullmatch(r'[0-9a-f]{7,40}', rev) or not data_repo or not isinstance(doc.get('tasks'), dict):
            return None
        raw = subprocess.run(['git', '-C', data_repo, 'show', f'{rev}:splits/registry.json'], capture_output=True, check=True,
                             timeout=120).stdout
        if json.loads(raw).get('content_sha256') != want:
            return None
        doc['summary']['registry'] = rev
        return doc
    except (OSError, ValueError, TypeError, AttributeError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None


def gate_readiness(out: dict, reg: dict, sp: str) -> dict:
    """Train / dev: per (benchmark, base name) over the listed rows. A mode dir is ready when this gate publishes it or finds
    it ready (decision 74) on S1 / S2; its oracle is ready when it is also published on its own oracle trial. Listed rows =
    the decision-67 'show' rows, or the published ones in a build without --show-all (the rows the site lists)."""
    tasks = collections.defaultdict(lambda: collections.defaultdict(list))
    listed = set()
    for name, r in out.items():                          # every mode dir of the split counts (an unlisted one as itself)
        if r.get('split') != sp:
            continue
        if r.get('show') if 'show' in r else r.get('publish'):
            listed.add(f"{r['bench']}|{RD_SUFFIX.sub('', name)}")
        ready = bool((r.get('publish') or r.get('ready')) and str(r.get('service') or '').startswith(('S1 ', 'S2 ')))
        m = mode_of(name, reg[name].get('provenance') or {}, reg[name].get('subset') or '')
        tasks[f"{r['bench']}|{RD_SUFFIX.sub('', name)}"][m].append((ready, ready and bool(r.get('publish') and r.get('oracle'))))
    res = {}
    for k, mm in sorted(tasks.items()):
        if k not in listed:
            continue
        modes = {m: {'ready': all(x[0] for x in v), 'oracle': all(x[1] for x in v)} for m, v in sorted(mm.items())}
        res[k] = {'modes': modes, 'task_ready': all(x['ready'] for x in modes.values()), 'oracle_ready': all(x['oracle'] for x in modes.values())}
    return res


# numbers_all.py oracle_tier -> the public word (lead 12-16): own trial on these bytes / a per-task record in the registry /
# carried over from an earlier version whose only differences are whitelisted (identical physics). An unknown tier stops it.
ORACLE_TIER = {'exact': 'own', 'registry': 'recorded', 'carry': 'carried', 'carry_reg': 'carried'}


def trainval_readiness(path: str, regdoc: dict, reg: dict, out: dict, sp: str) -> dict:
    """Owner 12-16: train / val labels exactly as numbers_all.py (the /robo_rsi/ page and WS per_task_all.json): a task = the
    split's root entries (no variant_of) of one benchmark sharing a base name; each listed row maps to its root through the
    variant_of chain. The file must be made from this registry; a listed row without a label stops the build."""
    doc = json.loads(Path(path).read_text())
    summ = doc.get('summary') if isinstance(doc.get('summary'), dict) else {}
    if not regdoc.get('content_sha256') or summ.get('content_sha256') != regdoc['content_sha256']:
        raise SystemExit(f'gate: {path} was not made from this registry ({str(summ.get("registry"))[:10]}): '
                         f're-run numbers_all.py --rev <this registry> --publish <path>')
    tasks, mode_dirs, missing = {}, {}, []
    for name, r in out.items():
        if r.get('split') != sp or not (r.get('show') if 'show' in r else r.get('publish')):
            continue
        k, seen = name, {name}
        while reg[k].get('variant_of') in reg:
            k = reg[k]['variant_of']
            if k in seen:
                raise SystemExit(f'gate: variant_of cycle through {k} (row {name})')
            seen.add(k)
        if reg[k].get('split') != sp:
            raise SystemExit(f'gate: {name} ({sp}) has its root {k} in split {reg[k].get("split")}')
        key = f"{reg[k]['split']}|{reg[k]['benchmark']}|{RD_SUFFIX.sub('', k)}"
        v = (doc.get('tasks') or {}).get(key)
        if not isinstance(v, dict) or not v.get('modes'):
            missing.append(name)
            continue
        if (bad := [x.get('oracle_tier') for x in v['modes'].values() if x.get('oracle') is True and x.get('oracle_tier') not in ORACLE_TIER]):
            raise SystemExit(f'gate: {key}: unknown oracle_tier {bad[0]!r} in {path}')
        tasks[key] = {'modes': {m: {'ready': x.get('ready') is True, 'oracle': x.get('oracle') is True, 'dir': x.get('dir'),
                                    'tier': ORACLE_TIER.get(x.get('oracle_tier')) if x.get('oracle') is True else None}
                                for m, x in sorted(v['modes'].items())},
                      'task_ready': v.get('task_ready') is True, 'oracle_ready': v.get('oracle_ready') is True}
        mode_dirs[name] = key
    if missing:
        raise SystemExit(f'gate: {len(missing)} listed {sp} rows have no numbers_all.py label, e.g. {missing[:3]}')
    return {'basis': f"numbers_all.py (registry {str(summ.get('registry'))[:10]})", 'tasks': tasks, 'mode_dirs': mode_dirs}


REF_LINE = re.compile(r'^\s*reference\s*=\s*"mj4-opus-recorded \([^"\n]*\)"\s*$')   # decision 55a: added after part of the trials


def content_hash(d: Path, harbor_python: str) -> str | None:
    import subprocess
    r = subprocess.run([harbor_python, '-I', '-c', 'import sys; from pathlib import Path; '
                        'from harbor.publisher.packager import Packager; '
                        'print("sha256:" + Packager.compute_content_hash(Path(sys.argv[1]))[0])', str(d)],
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def validated_ok(task_dir: Path, validated: str, final: str, harbor_python: str, work: Path) -> bool:
    """Decision 55a proof, re-verified here: the task dir as it is hashes to `final`, and the same dir with task.toml
    minus its single `[metadata] reference = "mj4-opus-recorded (...)"` line hashes to `validated` (Harbor's content
    hash). Anything else (no such line, more than one, outside [metadata], a hash mismatch) = False."""
    import shutil
    import tempfile
    toml = task_dir / 'task.toml'
    try:
        lines = toml.read_text().splitlines(keepends=True)
    except OSError:
        return False
    table, hits = None, []
    for i, l in enumerate(lines):
        if '"""' in l or "'''" in l:
            return False                                  # multi-line strings: not parsed line by line, so refuse
        m = re.match(r'^\s*(\[\[?)([^\]]+)\]', l)
        if m:
            table = m.group(2).strip() if m.group(1) == '[' else '[[' + m.group(2).strip()   # arrays of tables never count
        elif REF_LINE.match(l):
            hits.append((i, table))
    if len(hits) != 1 or hits[0][1] != 'metadata' or content_hash(task_dir, harbor_python) != final:
        return False
    hits = [hits[0][0]]
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        cp = Path(tmp) / task_dir.name
        shutil.copytree(task_dir, cp, symlinks=True)
        (cp / 'task.toml').write_text(''.join(lines[:hits[0]] + lines[hits[0] + 1:]))
        return content_hash(cp, harbor_python) == validated


def strip_reference(copy: Path) -> None:
    """The decision-55a validated state of a private copy: task.toml minus its single [metadata] reference line (the
    caller has re-verified the strip proof for this task; anything unexpected raises)."""
    toml = Path(copy) / 'task.toml'
    lines = toml.read_text().splitlines(keepends=True)
    hits = [i for i, l in enumerate(lines) if REF_LINE.match(l)]
    if len(hits) != 1:
        raise RuntimeError(f'{Path(copy).name}: expected one reference line, found {len(hits)}')
    toml.write_text(''.join(lines[:hits[0]] + lines[hits[0] + 1:]))


def mode_of(name: str, prov: dict, subset: str = '') -> str:
    for m in ('privileged', 'realtime'):
        if subset.endswith(f':{m}') or prov.get('mode') == m:
            return m
    for m in ('privileged', 'realtime', 'standard'):
        if re.search(rf'-{m}(-mj)?$', name) or f'-{m}-' in name:
            return m
    return prov.get('mode') or 'standard'


def records(v) -> list[tuple[str, str]]:
    """(run, lease) pairs of one evidence entry of a registry validation dict ({run, results} or a list of them)."""
    out = []
    for x in (v if isinstance(v, list) else [v]):
        if isinstance(x, dict) and x.get('run'):
            for res in x.get('results') or []:
                if isinstance(res, list) and len(res) >= 3:
                    out.append((x['run'], res[2]))
    return out


def apt_hop(prov: dict) -> str | None:
    """Decision 64d (lead 12-16): the old digest (bare hex) of an apt-twin re-version the registry records with its proof:
    provenance.reversioned.kind d79*, a carry_over record whose validated_digest is reversioned.old.digest and whose proof
    names a base_proof (+ base_proof_ref). None otherwise."""
    rv, co = prov.get('reversioned'), prov.get('carry_over')
    if not (isinstance(rv, dict) and isinstance(co, dict) and str(rv.get('kind') or '').startswith('d79')):
        return None
    hx = lambda d: str(d or '').replace('sha256:', '')
    old = hx(co.get('validated_digest'))
    if not (re.fullmatch(r'[0-9a-f]{64}', old) and hx((rv.get('old') or {}).get('digest')) == old
            and 'base_proof:' in str(co.get('proof') or '') and co.get('base_proof_ref')):
        return None
    return old


def _twin_line(old: str, new: str) -> bool:
    """`new` is `old` with exactly one predecessor -> apt-twin image tag swapped (APT_TWINS), nothing else."""
    return any(tw in new and new.replace(tw, pr, 1) == old for tw, pr in APT_TWINS.items())


def apt_twin_diff(old: Path, new: Path) -> list:
    """Decision 64d whitelist (lead 12-16): files may differ only in the top-level DIGEST, or line by line where the new
    line is the old one with an APT_TWINS predecessor tag swapped for its twin (FROM lines, task.toml / README image tag
    lines). Same files, modes and line counts; a symlink, an added / deleted line or any other change raises."""
    import os
    import stat
    files = {str(f.relative_to(old)) for f in old.rglob('*') if f.is_symlink() or f.is_file()} | \
            {str(f.relative_to(new)) for f in new.rglob('*') if f.is_symlink() or f.is_file()}
    changed = []
    for rel in sorted(files):
        a_, b_ = old / rel, new / rel
        if a_.is_symlink() or b_.is_symlink():
            if not (a_.is_symlink() and b_.is_symlink() and os.readlink(a_) == os.readlink(b_)):
                raise RuntimeError(f'{rel}: a symlink differs')
            continue
        if not (a_.is_file() and b_.is_file()):
            raise RuntimeError(f'{rel}: only in one of the two dirs')
        if a_.read_bytes() == b_.read_bytes() and stat.S_IMODE(a_.stat().st_mode) == stat.S_IMODE(b_.stat().st_mode):
            continue
        changed.append(rel)
        if rel == 'DIGEST':
            continue
        if stat.S_IMODE(a_.stat().st_mode) != stat.S_IMODE(b_.stat().st_mode):
            raise RuntimeError(f'{rel}: file mode differs')
        la, lb = a_.read_text().split('\n'), b_.read_text().split('\n')
        if len(la) != len(lb):
            raise RuntimeError(f'{rel}: lines added or deleted')
        for x, y in zip(la, lb):
            if x != y and not _twin_line(x, y):
                raise RuntimeError(f'{rel}: a changed line is not an apt-twin tag swap: {y[:120]!r}')
    if not any(c != 'DIGEST' for c in changed):
        raise RuntimeError('no apt-twin tag swap between the two dirs')
    return changed


def untwin(new: Path, out: Path) -> Path:
    """The registered dir with every APT_TWINS twin tag reversed to its predecessor (the caller checks the old digest)."""
    import shutil
    shutil.copytree(new, out, symlinks=True)
    for f in out.rglob('*'):
        if f.is_symlink() or not f.is_file() or f.name == 'DIGEST':
            continue
        try:
            t = f.read_text()
        except UnicodeDecodeError:
            continue
        u = t
        for tw, pr in APT_TWINS.items():
            u = u.replace(tw, pr)
        if u != t:
            f.write_text(u)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--splits', required=True, help='eval/efe/splits of efe-rl main (registry.json, pools/, h100_verified.txt)')
    ap.add_argument('--runs', required=True, help='scripts/index_runs.py output')
    ap.add_argument('--efe', required=True, help='the EFE checkout (task.toml of EFE verbatim tasks)')
    ap.add_argument('--efe-pool', default='', help='scripts/efe_pool.py output: EFE oracle runs the verifier passed')
    ap.add_argument('--h100', default='', help='RT-core-only tasks verified on H100 (default: <splits>/h100_verified.txt)')
    ap.add_argument('--data', default='', help='efe-rl-data checkout: task dirs at tasks/<split>/<benchmark>/<task>/ (first choice)')
    ap.add_argument('--harbor-python', default='', help='a python with harbor installed (the decision-55a re-hash)')
    ap.add_argument('--work', default='', help='scratch dir for the decision-55a re-hash (default: next to --out)')
    ap.add_argument('--core-set', default='', help='EFE docs/core_set.toml (decision 60: test = EFE core only); '
                    'when given, a test task whose base is not listed is held')
    ap.add_argument('--live', default='', help='data/ dir of the site as last published (tasks-<split>.json): the '
                    'live tasks a stale / paused task may stay among (decision 63); none given = nothing kept')
    ap.add_argument('--show-all', action='store_true', help='decision 67: list every pool task and every core test task '
                    '(hidden: video-QA stale, core forms, test variants, non-core test, sirua-tb); videos only from service trials, '
                    'badges otherwise')
    ap.add_argument('--answer-hiding', default='', help='answer_leak_tasks.json (badge_tasks: "answer hiding pending")')
    ap.add_argument('--per-task', default='', help='decision 87b: the registrar\'s numbers.py --per-task JSON (used only if made from '
                    'this registry, checked through --data\'s git); without it the gate computes the same from the registry')
    ap.add_argument('--per-task-all', default='', help='owner 12-16: numbers_all.py --publish JSON (train / val task labels; '
                    'the /robo_rsi/ source); must be made from this registry (summary.content_sha256), else the build stops')
    ap.add_argument('--carry-archive', default='', help='MJ4 migration archive of pre-re-base variants (<dir>/<stamp>/<name>)')
    ap.add_argument('--efe-old-repo', default='', help='EFE repo read with git archive only')
    ap.add_argument('--rebase-check', default='', help='efe_rebase.py (sim_unify/mj4) for the MJ4 diff whitelist')
    ap.add_argument('--rebase-log', default='', help='efe_rebase.jsonl (the MJ4 migration records): an MJ4 carry-over whose old '
                    'dir is not archived is rebuilt from the registered dir by removing the lines its record lists as added, '
                    'accepted only if the rebuilt dir hashes to the old digest (lead 12-16)')
    ap.add_argument('--carry-over', action='store_true', help='accept trials of the previous content where the registry '
                    'records a carry-over re-base or an lp_threads_only EFE re-sync (previous dir rebuilt from git and re-hashed)')
    ap.add_argument('--allow-nop-pending', action='store_true', help='decision 66: a task with a passing oracle trial but no '
                    'nop-0 evidence yet is published, flagged nop_pending (every other rule still applies)')
    ap.add_argument('--efe-rl', default='', help='the efe-rl main checkout: resolves @ports/@train/... registry task paths')
    ap.add_argument('--efe-rl-code', default='', help='an efe-rl checkout with efe_rl/trial_digests.py (decision 56 helper); '
                    'without it no GPU-pinned trial digest is accepted')
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    rebase_log = collections.defaultdict(list)          # variant -> efe_rebase.jsonl records (lead 12-16)
    if a.rebase_log:
        if not Path(a.rebase_log).is_file():
            raise SystemExit(f'--rebase-log {a.rebase_log}: missing')
        for line in Path(a.rebase_log).read_text().splitlines():
            if line.strip():
                x = json.loads(line)
                if x.get('variant'):
                    rebase_log[x['variant']].append(x)
    sd = Path(a.splits)
    regdoc = json.loads((sd / 'registry.json').read_text())
    reg = regdoc['tasks']
    pools = {sp: json.loads((sd / f'pools/{sp}.json').read_text()) for sp in ('train', 'val')}
    hf = Path(a.h100) if a.h100 else sd / 'h100_verified.txt'
    h100 = {l.strip().rstrip('/').rsplit('/', 1)[-1] for l in hf.read_text().splitlines()
            if l.strip() and not l.lstrip().startswith('#')} if hf.is_file() else set()
    for sp in pools:                                     # the pools must be derived from this very registry
        if pools[sp].get('registry_sha256') != regdoc.get('content_sha256'):
            raise SystemExit(f'pools/{sp}.json was built from registry {pools[sp].get("registry_sha256")}, not {regdoc.get("content_sha256")}')
    pool = json.loads(Path(a.efe_pool).read_text()).get('tasks', {}) if a.efe_pool and Path(a.efe_pool).is_file() else {}
    runs = json.loads(Path(a.runs).read_text())
    by_task, by_lease = collections.defaultdict(list), {}
    for r in runs:
        if r['agent'] in ('oracle', 'nop'):
            by_task[r['task']].append(r)
            if r.get('lease') and str(r.get('origin', '')).startswith('eval-run:'):
                k = (r['origin'].split(':', 1)[1], r['lease'], r['agent'])
                rank = lambda x: (bool(x.get('normal')), x.get('success') in ((1, 1.0, True) if x['agent'] == 'oracle' else (0, 0.0, False)), bool(x.get('video')))
                if by_lease.get(k) is None or rank(r) > rank(by_lease[k]):
                    by_lease[k] = r
    twinned = {e['variant_of'] for e in reg.values() if (e.get('subset') or '').split(':')[0] in TWIN_HOLD and e.get('variant_of')}

    def ok(r, want, seeds=None) -> bool:
        return bool(r and r.get('normal') and r.get('success') in want and (seeds is None or r.get('seed') in seeds))

    def best(rows, want, seeds=None, accept=None):
        """The first acceptable trial: with a video, the lowest seed, the first to finish; `accept(row)` (the digest
        check, which may recompute digests) is asked lazily, in that order."""
        c = [r for r in rows if ok(r, want) and (seeds is None or r.get('seed') in seeds)]
        c.sort(key=lambda r: (not r.get('video'), r.get('seed') or 0, str(r.get('finished') or '')))
        if accept is None:
            return c[0] if c else None
        # lead 12-16: among trials with (or without) a video, one of the current bytes (exact / 55a / 56 / seed) first,
        # then a carry-over of checked old bytes, then a registry-cited GPU trial (the weakest evidence; it never
        # displaces a trial an earlier release showed)
        fallback = None
        for r in c:
            rule = accept(r)
            if not rule:
                continue
            txt = str(rule.get('rule') if isinstance(rule, dict) else rule)
            key = (not r.get('video'), 2 if 'cited GPU trial' in txt else 1 if 'carry-over' in txt else 0)
            if key == (False, 0):
                return r
            if fallback is None or key < fallback[0]:
                fallback = (key, r)
        return fallback[1] if fallback else None

    def efe_validated(e) -> bool:
        p = e['path']
        synced = p.startswith('@ports/efe_core/') and isinstance((e.get('provenance') or {}).get('efe_sync'), dict)
        if not (p.startswith('tasks/') or p.startswith('@efe/') or synced):   # EFE verbatim, or its efesync re-version
            return False
        t = (resolve_task_path(p, Path(a.efe), Path(a.efe_rl) if a.efe_rl else None) if synced else
             Path(a.efe) / p.split('/', 1)[1] if p.startswith('@efe/') else Path(a.efe) / p)
        try:
            meta = tomllib.loads((t / 'task.toml').read_text()).get('metadata') or {}
        except Exception:
            return False
        return meta.get('oracle') == 'full' and meta.get('validated', True) is not False

    if a.carry_over and not a.efe_old_repo:
        raise SystemExit('gate: --carry-over needs --efe-old-repo: aborting')
    if a.carry_over and a.efe_old_repo and subprocess.run(['git', '-C', a.efe_old_repo, 'rev-parse', '--git-dir'],
                                                       capture_output=True).returncode != 0:
        raise SystemExit(f'gate: --efe-old-repo {a.efe_old_repo} is not a git checkout: aborting (review r48)')
    td_helper = None
    if a.efe_rl_code:
        os.environ['TMPDIR'] = str(Path(a.work or Path(a.out).parent / 'gate_work'))   # the helper's scratch copies
        Path(os.environ['TMPDIR']).mkdir(parents=True, exist_ok=True)
        helper_root = str(Path(a.efe_rl_code).resolve())
        sys.path.insert(0, helper_root)                  # the given checkout first: no installed efe_rl shadows it (review r47)
        try:
            from efe_rl import trial_digests as td_helper   # the one shared rewrite + digest (decision 56)
        finally:
            sys.path.remove(helper_root)
        print(f'decision 56 helper: {td_helper.__file__}')
        # self-test (lead 12-15): a known recipe-inlining dir must reproduce its MAST trial's digest, else stop the build
        st_rel, st_reg, st_trial = (SELFTEST_DIR, SELFTEST_REGISTERED, SELFTEST_TRIAL)
        try:
            st_dir = resolve_task_path(st_rel, Path(a.efe), Path(a.efe_rl) if a.efe_rl else None)
            st_dig = td_helper.digest(st_dir)
            st_cand = td_helper.candidate_digests(st_dir, harness=True) if st_dig == st_reg else {}
        except Exception as x:
            raise SystemExit(f'gate: digest helper self-test raised {type(x).__name__}: {x} (interpreter {sys.executable}): aborting')
        if st_dig != st_reg:                             # the fixture itself moved (a re-version): update SELFTEST_* (review r48)
            raise SystemExit(f'gate: self-test fixture {st_rel} now hashes to {st_dig}, not {st_reg}: update SELFTEST_* '
                             f'to a current recipe-inlining dir and its MAST trial digest: aborting')
        if st_trial not in st_cand.values():
            raise SystemExit(f'gate: digest helper self-test failed: the recipe rewrite + GPU pins of {st_rel} give '
                             f'{sorted(v[:19] for v in st_cand.values())}, not {st_trial[:19]}... (interpreter {sys.executable}): aborting')
        print(f'decision 56 helper self-test: ok ({Path(st_rel).name} -> {st_trial[:19]}...)')
    else:
        print('decision 56 helper: none (--efe-rl-code not given): no GPU-pinned trial digest is accepted')
    accepted: dict[str, set] = {}

    def accepted_digests(name: str, td: Path) -> set:
        """The registry digest; plus the decision-55a validated digest, only if the registry provenance lists both
        (final = the registry digest) and stripping the one reference line from task.toml reproduces it here."""
        if name not in accepted:
            e = reg[name]
            ok = {e['digest']}
            prov = e.get('provenance') or {}
            for src in (prov, prov.get('validation') if isinstance(prov.get('validation'), dict) else {}):
                v, f = src.get('validated_digest'), src.get('final_digest')
                if (isinstance(v, str) and isinstance(f, str) and f == e['digest'] and v != f and a.harbor_python
                        and validated_ok(td, v, f, a.harbor_python, Path(a.work or Path(a.out).parent / 'gate_work'))):
                    ok.add(v)
            accepted[name] = ok
        return accepted[name]

    recomputed: dict[tuple, dict] = {}                  # (task, seed) -> {digest: label} from the shared helper

    def match(name: str, td: Path, r: dict, seeded: bool):
        """How a trial's own digest (its lock.json: the copy Harbor ran) is the registered content, or None:
        'exact' / 'decision 55a' (accepted_digests), else recomputed with the shared efe-rl helper from the registered
        dir (never recorded metadata): decision 56 (one of the 8 GPU-pinned rewrites, GPU-declaring tasks only) and, for
        per-seed items, the seed materialized as efe_eval stages it; of the final state and, where 55a holds, of the
        validated state. Any helper error = nothing accepted (fail closed)."""
        e, d = reg[name], r.get('digest')
        if not d:
            return None
        base = accepted_digests(name, td)
        if d == e['digest']:
            return {'rule': 'exact'}
        if d in base:
            return {'rule': 'decision 55a', 'state': 'validated'}
        if td_helper is None:
            return None
        if a.carry_over and not seeded:                  # per-seed items never carry over (review round 24)
            co = carry_over(name)
            if d in co:
                return co[d]
        seed = r.get('seed') if seeded else None
        if seeded and seed is None:
            return None
        key = (name, seed)
        if key not in recomputed:
            recomputed[key] = {}
            states = [('final', None)] + ([('validated', strip_reference)] if len(base) == 2 else [])
            try:
                if td_helper.digest(td) != e['digest']:       # only the registered dir's own copies (review round 14)
                    raise RuntimeError(f'{td} does not hash to the registry digest')
                gpu = td_helper.declares_gpu(td)
                for state, prep in states:
                    if gpu:
                        for g, x in td_helper.candidate_digests(td, seed=seed, prepare=prep).items():
                            recomputed[key][x] = {'rule': 'decision 56', 'gpu': g, 'state': state, 'seed': seed}
                        if getattr(td_helper, 'inlines_recipe', None) and td_helper.inlines_recipe(td):
                            # the MAST host rewrites an inline benchmark recipe to FROM <its compose cache_from image>
                            # before the GPU pin (hostd.recipe_from_prebuilt; the shared helper reproduces it; lead 12-15)
                            for g, x in td_helper.candidate_digests(td, seed=seed, prepare=prep, harness=True).items():
                                recomputed[key].setdefault(x, {'rule': 'decision 56 + host recipe rewrite', 'gpu': g,
                                                               'state': state, 'seed': seed})
                    elif seed is not None:
                        for x in td_helper.accepted_digests(td, seed=seed, prepare=prep):
                            recomputed[key][x] = {'rule': 'seed materialized', 'state': state, 'seed': seed}
            except HELPER_ROW_ERRORS as x:                 # a content mismatch: fail closed, nothing recomputed is accepted
                recomputed[key] = {}
                print(f'digest recompute: {name} seed {seed}: {type(x).__name__}: {str(x)[:160]}: nothing accepted')
            except Exception as x:                         # an environment / import fault: stop the build (lead 12-15)
                raise SystemExit(f'gate: digest helper error {type(x).__name__}: {x} while recomputing {name} '
                                 f'(interpreter {sys.executable}): aborting the build') from x
        return recomputed[key].get(d)

    core = None
    if a.core_set:                                       # decision 60: one entry per core task, its dir name minus the mode
        core = {x['task'] for x in tomllib.loads(Path(a.core_set).read_text()).get('task', [])}
        if not core:
            raise SystemExit(f'{a.core_set}: no [[task]] entries')

    def base_of(n: str) -> str:
        return re.sub(r'-(standard|privileged|realtime)$', '', n.rsplit('/', 1)[-1])

    def chain_of(n: str) -> list:
        seen = [n]
        while (reg.get(seen[-1]) or {}).get('variant_of'):
            nxt = str(reg[seen[-1]]['variant_of']).rsplit('/', 1)[-1]
            if nxt in seen or nxt not in reg:
                raise SystemExit(f'variant_of chain of {n} is broken at {seen[-1]} -> {nxt}')
            seen.append(nxt)
        return seen

    def root_of(n: str) -> str:
        """The end of a task's variant_of chain (the task itself when it has none); a cycle or a link to an
        unregistered name raises (fail closed: the build stops)."""
        seen = [n]
        while (reg.get(seen[-1]) or {}).get('variant_of'):
            nxt = str(reg[seen[-1]]['variant_of']).rsplit('/', 1)[-1]
            if nxt in seen or nxt not in reg:
                raise SystemExit(f'variant_of chain of {n} is broken at {seen[-1]} -> {nxt}')
            seen.append(nxt)
        return seen[-1]

    live = set()
    if a.live:
        for sp_ in ('train', 'dev', 'test'):
            f = Path(a.live) / f'tasks-{sp_}.json'
            if not f.is_file():
                raise SystemExit(f'--live {a.live}: {f.name} missing')
            live |= {t['id'] for t in json.loads(f.read_text())}

    task_dirs: dict[str, Path] = {}
    carried: dict[str, dict] = {}
    LP_LINE = re.compile(r'^\s*LP_NUM_THREADS: "\d+"\s+# rcb-monitor\s*$')
    LP_HDR = re.compile(r'^\s*environment:\s+# rcb-monitor\s*$')

    def lp_only_diff(old: Path, new: Path) -> list:
        """Decision 64a whitelist for an lp_threads_only core re-version: the files that differ may only be DIGEST,
        README*, or compose files whose changed lines are all rcb-monitor LP_NUM_THREADS entries, their
        `environment:   # rcb-monitor` header, or comment lines. Returns the differing files; raises on anything else."""
        import difflib
        import os
        import stat

        def entry(x: Path):                              # what the path is: link target, or file mode + bytes
            if x.is_symlink():
                return ('link', os.readlink(x))
            if x.is_file():
                return ('file', stat.S_IMODE(x.stat().st_mode), x.read_bytes())
            return ('dir',) if x.is_dir() else None
        files = {str(f.relative_to(old)) for f in old.rglob('*') if f.is_symlink() or f.is_file()} | \
                {str(f.relative_to(new)) for f in new.rglob('*') if f.is_symlink() or f.is_file()}
        changed = []
        for rel in sorted(files):
            a_, b_ = old / rel, new / rel
            ea, eb = entry(a_), entry(b_)
            if ea == eb:
                continue
            changed.append(rel)
            name = Path(rel).name
            if (ea and ea[0] == 'link') or (eb and eb[0] == 'link'):
                raise RuntimeError(f'{rel}: a symlink differs')
            if '/' not in rel and (rel == 'DIGEST' or rel.startswith('README')):   # top level only (review round 24)
                continue
            if ea and eb and ea[1] != eb[1]:
                raise RuntimeError(f'{rel}: file mode differs')
            if not (re.fullmatch(r'(docker-)?compose[^/]*\.ya?ml', name) and a_.is_file() and b_.is_file()):
                raise RuntimeError(f'{rel} differs and is not on the lp_threads_only whitelist')
            for l in difflib.ndiff(a_.read_text().splitlines(), b_.read_text().splitlines()):
                if l[:2] in ('+ ', '- ') and not (LP_LINE.match(l[2:]) or LP_HDR.match(l[2:]) or l[2:].lstrip().startswith('#')):
                    raise RuntimeError(f'{rel}: a changed line is not an rcb-monitor thread entry or a comment: {l[:120]!r}')
        return changed

    def recorded_digests(e: dict) -> set:
        """The digests whose oracle videos count toward PUBLISH_CHECK (lead 12-16): the registry digest and the old digests the
        registry records as carried over to it (rebase dict, the carry_over string, cited old GPU trials, an lp_threads_only
        re-sync). A video of any other content does not make the run 'exist' for this task."""
        prov = e.get('provenance') or {}
        out = {e['digest']}
        rb = prov.get('rebase') if isinstance(prov.get('rebase'), dict) else {}
        if rb.get('status') == 'carry-over' and rb.get('to') == e['digest'] and isinstance(rb.get('from'), str):
            out.add(rb['from'])
        co = prov.get('carry_over')
        if isinstance(co, str) and (cs := CARRY_STR.search(co)) and f'sha256:{cs.group(4)}' == e['digest']:
            out.add(f'sha256:{cs.group(2)}')
        if isinstance(co, dict):
            out |= {g['trial_digest'] for g in co.get('old_gpu_trials') or [] if isinstance(g, dict) and isinstance(g.get('trial_digest'), str)}
        es = prov.get('efe_sync') if isinstance(prov.get('efe_sync'), dict) else {}
        if es.get('change') == ['lp_threads_only'] and isinstance((es.get('supersedes') or {}).get('digest'), str):
            out.add(es['supersedes']['digest'])
        return out

    def rebuild_old(name: str, e: dict, new_dir: Path, old: str, tmp: Path) -> Path:
        """Lead 12-16: the old bytes of an MJ4 carry-over re-base that the archive does not hold, rebuilt from the registered
        dir: its efe_rebase.jsonl record (new digest = the registry's, old digest = old, check ok) lists the lines the re-base
        added; exactly those are removed again. Accepted only if the rebuilt dir hashes to the old digest; any other case
        raises (fail closed). The efe_rebase.py whitelist check then runs on it as on an archived dir."""
        import shutil
        recs = [x for x in rebase_log.get(name, []) if (x.get('rebase') or {}).get('digest') == e['digest']
                and (x.get('rebase') or {}).get('old_digest') == old and (x.get('check') or {}).get('ok') is True]
        if not recs:
            raise RuntimeError('no efe_rebase.jsonl record of this old -> new re-base with its check ok')
        od = tmp / 'rebuilt' / name
        shutil.copytree(new_dir, od, symlinks=True)
        for rel, lines in sorted(((recs[-1].get('check') or {}).get('diff_lines') or {}).items()):
            f = od / rel
            if f.is_symlink() or not f.is_file() or not f.resolve().is_relative_to(od.resolve()):
                raise RuntimeError(f'{rel}: not a regular file in the task dir')
            src = f.read_text().splitlines(keepends=True)
            for l in lines:
                if not l.startswith('+'):
                    raise RuntimeError(f'{rel}: the record lists a removed line; only added lines can be taken out again')
                i = next((i for i, x in enumerate(src) if x.rstrip('\n') == l[1:]), None)
                if i is None:
                    raise RuntimeError(f'{rel}: a recorded added line is not in the registered dir')
                del src[i]
            f.write_text(''.join(src))
        if td_helper.digest(od) != old:
            raise RuntimeError('the rebuilt dir does not hash to the old digest')
        return od

    def carry_over(name: str) -> dict:
        """Decision 64a: trials of the task's previous content count only if (1) the registry lists old -> new
        (provenance.rebase {status carry-over, from, to = registry digest} or provenance.efe_sync {supersedes.digest,
        change == [lp_threads_only]}), (2) the old bytes are found and hash to the old digest (MJ4: the migration's
        archive_old_variants/*/<name>; core: EFE at the superseded commit, exported read-only), and (3) a machine diff
        whitelist passes (MJ4: efe_rebase.py check OLD NEW; core: lp_only_diff). Accepted: the old digest and, for GPU
        tasks, its 8 decision-56 rewrites. Anything failing = nothing accepted."""
        if name in carried:
            return carried[name]
        carried[name] = {}
        e = reg[name]
        prov = e.get('provenance') or {}
        rb = prov.get('rebase') if isinstance(prov.get('rebase'), dict) else {}
        es = prov.get('efe_sync') if isinstance(prov.get('efe_sync'), dict) else {}
        cs = CARRY_STR.search(prov['carry_over']) if isinstance(prov.get('carry_over'), str) else None
        old, kind = None, None
        if rb.get('status') == 'carry-over' and rb.get('to') == e['digest'] and isinstance(rb.get('from'), str):
            old, kind = rb['from'], 'mj4'
        elif es.get('change') == ['lp_threads_only'] and isinstance((es.get('supersedes') or {}).get('digest'), str):
            old, kind = es['supersedes']['digest'], 'core'
        elif cs and f'sha256:{cs.group(4)}' == e['digest']:   # lead 12-16: the string form (numbers_all.py reads it too)
            old, kind = f'sha256:{cs.group(2)}', 'mj4'
        elif apt_hop(prov):                              # decision 64d applied to videos (lead 12-16): an apt-twin re-version
            old, kind = 'sha256:' + apt_hop(prov), 'apt'
        if not old:
            return carried[name]
        import subprocess, tempfile
        work = Path(a.work or Path(a.out).parent / 'gate_work'); work.mkdir(parents=True, exist_ok=True)
        try:   # the registered dir itself (the efe-rl-data mirror adds an efe_rsi.json sidecar the whitelist would see)
            new_dir = resolve_task_path(e['path'], Path(a.efe), Path(a.efe_rl) if a.efe_rl else None)
            if td_helper.digest(new_dir) != e['digest']:
                raise RuntimeError('the registered dir does not hash to the registry digest')
            with tempfile.TemporaryDirectory(dir=work) as tmp:
                if kind == 'mj4':
                    if not a.carry_archive:
                        raise RuntimeError('no --carry-archive')
                    od = next((d for d in sorted(Path(a.carry_archive).glob(f'*/{name}')) if d.is_dir() and td_helper.digest(d) == old), None)
                    src_note = None
                    if od is None and a.rebase_log:
                        od, src_note = rebuild_old(name, e, new_dir, old, Path(tmp)), 'rebuilt from the registered dir (efe_rebase.jsonl lines removed)'
                    if od is None:
                        raise RuntimeError('no archived dir hashes to the old digest')
                    if not a.rebase_check:
                        raise RuntimeError('no --rebase-check')
                    for extra in ([], ['--kind', 'b']):
                        r = subprocess.run([sys.executable, '-I', a.rebase_check, 'check', str(od), str(new_dir), *extra],
                                           capture_output=True, text=True)
                        if r.returncode == 0:
                            break
                    else:
                        raise RuntimeError(f'efe_rebase.py check failed: {(r.stdout or r.stderr)[-200:]}')
                    proof, src = f"efe_rebase.py check {'(kind b)' if extra else '(kind a)'} ok", src_note or str(od)
                elif kind == 'apt':
                    rv = prov['reversioned']
                    try:
                        od = resolve_task_path(str((rv.get('old') or {}).get('path') or ''), Path(a.efe), Path(a.efe_rl) if a.efe_rl else None)
                    except SystemExit:
                        od = None
                    src = str(od)
                    if od is None or not od.is_dir() or td_helper.digest(od) != old:
                        od, src = untwin(new_dir, Path(tmp) / 'untwinned' / name), 'rebuilt from the registered dir (apt-twin tags reversed)'
                        if td_helper.digest(od) != old:
                            raise RuntimeError('the old dir is missing (or other bytes) and reversing the apt-twin tags does not give the old digest')
                    proof = 'apt-twin diff: ' + ', '.join(apt_twin_diff(od, new_dir))
                else:
                    commit = str((es.get('supersedes') or {}).get('efe_commit') or '')
                    rel = f"tasks/{e['benchmark']}/{name}"
                    arch = subprocess.run(['git', '-C', a.efe_old_repo, 'archive', commit, rel], capture_output=True, check=True).stdout
                    subprocess.run(['tar', '-x', '-C', tmp], input=arch, check=True)
                    od = Path(tmp) / rel
                    if td_helper.digest(od) != old:
                        raise RuntimeError('the EFE export does not hash to the superseded digest')
                    proof, src = 'lp_threads_only diff: ' + ', '.join(lp_only_diff(od, new_dir)), f'EFE@{commit}'
                label = {'rule': 'carry-over (decision 64d, apt twin)' if kind == 'apt' else 'carry-over (decision 64a)',
                         'from_digest': old, 'source': src, 'proof': proof}
                carried[name][old] = label
                if td_helper.declares_gpu(od):
                    for g, x in td_helper.candidate_digests(od).items():
                        carried[name][x] = dict(label, rule='carry-over (decision 64a) + decision 56', gpu=g)
                # lead decision 12-16 (a3): the GPU trials the registry's carry_over record cites for the old digest
                # (auditor-verified entries), accepted only here, i.e. once the old -> new proof above has passed
                co = prov.get('carry_over') if isinstance(prov.get('carry_over'), dict) else {}
                for g in co.get('old_gpu_trials') or []:
                    if (isinstance(g, dict) and g.get('registered_digest') == old and isinstance(g.get('trial_digest'), str)
                            and re.fullmatch(r'sha256:[0-9a-f]{64}', g['trial_digest'])):
                        carried[name].setdefault(g['trial_digest'], dict(label, rule='carry-over (decision 64a) + cited GPU trial',
                                                                         gpu=g.get('gpu'), seed=g.get('seed'), state=g.get('of')))
        except HELPER_ROW_ERRORS + (subprocess.CalledProcessError,) as x:   # this task's content / archive: fail closed
            carried[name] = {}
            print(f'carry-over: {name}: {type(x).__name__}: {str(x)[:200]}: nothing accepted')
        except Exception as x:                             # an environment / import fault: stop the build (lead 12-15)
            raise SystemExit(f'gate: carry-over helper error {type(x).__name__}: {x} for {name} '
                             f'(interpreter {sys.executable}): aborting the build') from x
        return carried[name]

    # decision 63 (notice 2026-12-14): a task marked stale (provenance.stale: the reason), or of a paused benchmark, is
    # not newly published; one already live stays (if it still passes every other rule) until its registered replacement
    # (provenance.replaced_by) is shown. provenance.efe_sync_pending (pinned to EFE 3407d5f731, re-sync pending) is held
    # the same way (decision 64): a re-sync in place clears the flag, a re-synced copy names itself in replaced_by.
    def marker(e):
        prov_ = e.get('provenance') or {}
        if prov_.get('stale'):
            return f"stale ({str(prov_['stale'])[:80]})"
        if prov_.get('efe_sync_pending'):
            return 'efe_sync_pending (pinned to EFE 3407d5f731, re-sync pending; decision 64)'
        return None

    out, scope = {}, []
    for sp in ('train', 'val'):
        scope += [(n, sp) for n in pools[sp]['tasks'] if reg.get(n, {}).get('split') == sp]
    # decision 63: a live train/val task that a pool rule removed because it is stale (or of a paused benchmark) stays
    # until its replacement is published, so it is gated too; an unmarked task outside the pools is not
    in_pool = {n for n, _ in scope}
    scope += [(n, reg[n]['split']) for n in sorted(live) if n in reg and n not in in_pool and reg[n]['split'] in ('train', 'val')
              and (marker(reg[n]) or paused(reg[n]))]
    scope += [(n, 'test') for n, e in reg.items() if e['split'] == 'test']
    for name, sp in scope:
        e = reg[name]
        prov = e.get('provenance') or {}
        bench, sub = e['benchmark'], e['subset'].split(':')[0]
        row = {'split': sp, 'bench': bench, 'subset': e['subset'], 'publish': False, 'reason': None,
               'video': None, 'oracle': None, 'nop': None}
        out[name] = row
        clean = None
        if sp == 'test' and sub == 'test_ext':
            bad = {int(s) for s in (e.get('defective') or {})}
            clean = [int(s) for s in e.get('seeds') or [] if int(s) not in bad]
            row['seeds'] = {'listed': clean, 'defective_hidden': len(bad)}
        # split / scope rules first
        if a.show_all:                                   # decision 67: list every pool task and every core test task
            is_core_form = any(reg.get(x, {}).get('core_form') is True or reg.get(x, {}).get('core_of')
                               or ':core_form' in reg.get(x, {}).get('subset', '') for x in chain_of(name))
            hide = ('test_ext: no clean seed (every seed defective)' if clean is not None and not clean else
                    'runtime form of a core task, shown as its original' if is_core_form else
                    f'{bench}: excluded entirely (owner)' if bench in HOLD_BENCHES else
                    'decision 60: test is EFE core only' if sp == 'test' and core is not None
                    and (e.get('core_of') or base_of(root_of(name))) not in core else
                    f'our test variant ({sub})' if sp == 'test' and sub not in CORE_SUBSETS + ('test_optional',) else
                    'video QA: broken (stale)' if 'video qa' in str(prov.get('stale') or '').lower() else
                    f"video QA hold: {str(prov['qa_hold'])[:80]}" if prov.get('qa_hold') else None)
            if hide:
                row['reason'], row['hidden'] = hide, True
                if not is_core_form or prov.get('qa_hold') or 'video qa' in str(prov.get('stale') or '').lower() \
                        or (clean is not None and not clean):     # a held or unclean form never lends its video (review r31)
                    continue
                row['form_of'] = e.get('core_of') or base_of(root_of(name))   # gated on, its video may show on the core row
                row['reason'] = None
        elif prov.get('qa_hold'):                       # a video-QA hold no re-base or re-sync clears
            row['reason'] = f"video QA hold: {str(prov['qa_hold'])[:80]}"
        elif clean is not None and not clean:
            row['reason'] = 'test_ext: no clean seed (every seed defective)'
        elif any(reg.get(x, {}).get('core_form') is True or reg.get(x, {}).get('core_of') or ':core_form' in reg.get(x, {}).get('subset', '')
                 for x in chain_of(name)):            # lead: each core task is shown once, as its original
            row['reason'] = f"runtime form of core task {next((reg[x]['core_of'] for x in chain_of(name) if reg[x].get('core_of')), base_of(root_of(name)))}, shown as its original"
        elif name in HOLD_TASKS:
            row['reason'] = HOLD_TASKS[name]
        elif bench in HOLD_BENCHES:
            row['reason'] = f'{bench}: excluded entirely (owner)'
        elif mode_of(name, prov, e['subset']) != 'standard':
            row['reason'] = f"{mode_of(name, prov, e['subset'])} mode: held for now"
        elif sp == 'test' and core is not None and (e.get('core_of') or base_of(root_of(name))) not in core:   # via core_of / variant_of
            row['reason'] = 'decision 60: test is EFE core only, and this task is not in core_set.toml'
        elif sp == 'test' and sub == 'test_optional':
            row['reason'] = 'test_optional: pending an owner decision'
        elif sp == 'test' and not (sub in CORE_SUBSETS or (sub == 'test_ext' and bench in TEST_EXT_BENCHES)):
            row['reason'] = f'our test variant ({sub}): held'
        elif sp == 'test' and bench in OWNER_HOLD_TEST:
            row['reason'] = OWNER_HOLD_TEST[bench]
        elif sp == 'test' and name in twinned:
            row['reason'] = 'has a fix / sandbox twin: a pending test-fix decision may supersede it'
        elif sp == 'test' and sub == 'test_rtx' and name not in h100:
            row['reason'] = 'RT-core only, not H100-verified'
        if row['reason']:
            continue
        p = e['path']
        td = Path(a.data, 'tasks', sp, bench, name) if a.data else None
        if td is None or not td.is_dir() or not (td / 'DIGEST').is_file() or (td / 'DIGEST').read_text().strip() != e['digest']:
            td = resolve_task_path(p, Path(a.efe), Path(a.efe_rl) if a.efe_rl else None)
        task_dirs[name] = td
        accept = lambda r, _n=name, _td=td, _s=clean is not None: match(_n, _td, r, _s)
        # evidence: the registry's validation record (run + lease), else the task's own trials
        v = prov.get('validation')
        mine = by_task.get(name, [])
        o = n = None
        if isinstance(v, dict) and v.get('opus_privileged') and not v.get('oracle') and not v.get('oracle_trial'):
            row['reason'] = 'admitted on an Opus success only (decision 47): no oracle'
            continue
        if isinstance(v, dict) and (v.get('oracle') or v.get('oracle_trial')):
            # (a record without an oracle entry: the task's own trials below, digest-checked as for any task; lead 12-16)
            if isinstance(v.get('oracle_trial'), str):        # roboarc2 style: anchored trial dirs
                rel = '/' + v['oracle_trial'].split('/', 1)[-1]
                o = next((r for r in mine if r['agent'] == 'oracle' and r['dir'].endswith(rel) and ok(r, (1, 1.0, True), clean)), None)
                rel = '/' + str(v.get('nop_trial') or '').split('/', 1)[-1]
                n = next((r for r in mine if r['agent'] == 'nop' and len(rel) > 1 and r['dir'].endswith(rel) and ok(r, (0, 0.0, False), clean)), None)
            else:
                o = next((by_lease.get(k + ('oracle',)) for k in records(v.get('oracle')) if ok(by_lease.get(k + ('oracle',)), (1, 1.0, True), clean)), None)
                n = next((by_lease.get(k + ('nop',)) for k in records(v.get('nop')) if ok(by_lease.get(k + ('nop',)), (0, 0.0, False), clean)), None)
        if o and not accept(o):
            o = None                                     # decision 54: only a trial of the current content (its image)
        o = o or best([r for r in mine if r['agent'] == 'oracle'], (1, 1.0, True), clean, accept)
        if n and not accept(n):
            n = None                                     # the nop trial too must have run the current content
        n = n or best([r for r in mine if r['agent'] == 'nop' or (r['agent'] == 'obs' and r.get('obs_ok') is True)],
                      (0, 0.0, False), clean, accept)   # lead 12-15: a clean obs trial counts as the nop-0 evidence
        # the video is the oracle-evidence trial's own (decision 54: no EFE-pool video, it ran on EFE's original image)
        vid = o if o and o.get('video') else None
        efe_v = efe_validated(e)
        if vid:
            row['video'] = {'kind': 'oracle', 'src': f"{vid['dir']}/{vid['video']}", 'dir': vid['dir'], 'seed': vid.get('seed')}
        row['oracle'] = o and (o.get('origin'), o.get('dir'))
        row['digest_rule'] = {who: dict(accept(t), registered_digest=e['digest'], trial_digest=t['digest'])
                              for who, t in (('oracle', o), ('nop', n)) if t}
        if n:
            row['nop'] = (n.get('origin'), n.get('dir'))
        elif efe_v:
            row['nop'] = ('efe-validation', 'task.toml oracle = "full" (EFE validated)')
        if not o:
            row['reason'] = 'no verifier-passed, normally finished oracle trial of the current task content on record'
        elif not row['nop'] and any(r['agent'] == 'nop' and r.get('normal') and r.get('success') in (1, 1.0, True)
                                    and accept(r) for r in mine):
            row['reason'] = 'a no-op trial of the current content solved the task (nop 1)'
        elif not row['nop'] and a.allow_nop_pending:     # decision 66 (owner, 12-14 delivery): shown, flagged nop pending
            row['nop_pending'] = True
        elif not row['nop']:
            row['reason'] = 'no nop-0 evidence (normally finished nop trial or EFE validation)'
        if row['reason']:
            continue
        # decision 54: the oracle video must come from one of the 5 services (the task dir's declared simulator image)
        imgs = task_images(td / 'environment')
        svc = {i: IMAGE_SERVICE.get(i, ('unknown', 'not in the image table')) for i in imgs}
        row['images'] = {i: svc[i][0] for i in imgs}
        unknown = [i for i in imgs if svc[i][0] == 'unknown']
        services = {svc[i][0] for i in imgs}
        if not imgs or unknown:
            row['reason'] = 'engine unknown (decision 54): ' + (', '.join(unknown) or 'no simulator image found')
        elif None in services:
            row['reason'] = 'not on an adopted simulator service (decision 54): ' + ', '.join(i for i in imgs if svc[i][0] is None)
        elif len(services) != 1:
            row['reason'] = f'more than one service: {sorted(services)}'
        elif services == {'S5 topogym'} and 'ghcr.io/mll-lab-nu/efe:roboarc-0.2.0' in imgs and not (td / 'environment/sim/zz_rcb_raster.pth').is_file():
            row['reason'] = 'roboarc without the raster renderer (Nyx is not S5)'
        else:
            row['service'] = services.pop()
            if not row['video']:
                row['reason'] = 'gate passes, no oracle video yet (render)'
            else:
                row['publish'] = True
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    def replacement(e):
        for src in (e, e.get('provenance') or {}):
            for k in ('replaced_by', 'superseded_by'):
                v = src.get(k)
                if isinstance(v, str) and v.rsplit('/', 1)[-1] in reg:
                    return v.rsplit('/', 1)[-1]
        return None
    marked = {n: w for n, r in out.items() if r['publish']
              and (w := marker(reg[n]) or (f"paused benchmark ({reg[n]['benchmark']})" if paused(reg[n]) else None))}
    if a.show_all:                                       # decision 67: shown regardless (video QA ones are hidden above)
        marked = {}
    for name, why in marked.items():                     # pass 1: marked tasks not live are never newly published
        if name not in live:
            out[name]['publish'] = False
            out[name]['reason'] = f'{why}: not newly published (decision 63)'
    for name, why in marked.items():                     # pass 2: live ones stay until their replacement is published
        if name not in live:
            continue
        rep_ = replacement(reg[name])
        if 'video qa' in str((reg[name].get('provenance') or {}).get('stale') or '').lower():
            out[name]['publish'] = False                 # decision 53 addendum: grader exploits found in video QA come down now
            out[name]['reason'] = f'{why}: video QA (taken down even while live)'
        elif rep_ and (out.get(rep_) or {}).get('publish'):
            out[name]['publish'] = False
            out[name]['reason'] = f'{why}: replaced by {rep_}'
        else:
            out[name]['kept_live'] = f'{why}: kept while live, until its replacement is published (decision 63)'

    for n, r in out.items():                             # G0: a privileged topogym verifier replays with rendering off (black video)
        if r['publish'] and r.get('service') == 'S5 topogym' and mode_of(n, reg[n].get('provenance') or {}, reg[n]['subset']) == 'privileged':
            r['publish'], r['video'], r['black_video'] = False, None, True
            r['reason'] = r.get('reason') or 'privileged topogym replay renders no image'
    def scene_ok(sc) -> bool:
        """decision 74: a registry scene_check that records a pass (free text without a failure, or nop 0 with no flag)."""
        if isinstance(sc, dict):
            fl = sc.get('verifier_flags') or {}
            return (not isinstance(sc.get('nop_reward'), bool) and sc.get('nop_reward') in (0, 0.0) and isinstance(fl, dict)
                    and not any(fl.values()) and sc.get('final_reason') in (None, 'timeout'))   # a nop ends on its timeout
        return isinstance(sc, str) and bool(sc.strip()) and not re.search(r'\bfail', sc, re.I)

    def black(svc, mode) -> bool:
        return svc == 'S5 topogym' and mode == 'privileged'      # its replay renders no image (black-replay rule)

    def valid_forms(base, mode):
        """decision 74: the registered forms of (base, mode) nothing holds, with nop 0 and (their oracle or a passing
        scene_check), whose images map to exactly one service: [(form, service, dir)]."""
        res = []
        for f in sorted(n for n, r in out.items() if r.get('form_of') == base
                        and mode_of(n, reg[n].get('provenance') or {}, reg[n]['subset']) == mode
                        and not marker(reg[n]) and not (reg[n].get('provenance') or {}).get('qa_hold')
                        and not paused(reg[n]) and n not in HOLD_TASKS):
            ef, rf = reg[f], out[f]
            mig = (ef.get('provenance') or {}).get('migration') or {}
            if not rf.get('nop') or not (rf.get('oracle') or scene_ok(mig.get('scene_check'))):
                continue
            tdf = task_dirs.get(f) or resolve_task_path(ef['path'], Path(a.efe), Path(a.efe_rl) if a.efe_rl else None)
            try:
                imf = task_images(tdf / 'environment')
            except Exception:
                continue
            sv = {IMAGE_SERVICE.get(i, ('unknown',))[0] for i in imf}
            if imf and len(sv) == 1 and None not in sv and 'unknown' not in sv:
                res.append((f, next(iter(sv)), tdf))
        return sorted(res, key=lambda x: (x[1] == 'S3 isaac51', x[0]))   # a non-RT service first (review r43b)

    def form_preview(f, tdf):
        """A form's normally finished nop-0 trial of its current content with a video (never a black replay)."""
        if out[f].get('black_video'):
            return None
        cand = sorted((r for r in by_task.get(f, []) if r['agent'] == 'nop' and r.get('normal') and r.get('video')
                       and r.get('success') in (0, 0.0, False) and match(f, tdf, r, False)),
                      key=lambda r: str(r.get('finished') or ''))
        return ({'kind': 'nop-preview', 'src': f"{cand[0]['dir']}/{cand[0]['video']}", 'dir': cand[0]['dir'],
                 'digest_rule': match(f, tdf, cand[0], False)} if cand else None)

    def own_preview(name, e, row):
        seeded = bool(row.get('seeds'))
        tdp = task_dirs.get(name) or resolve_task_path(e['path'], Path(a.efe), Path(a.efe_rl) if a.efe_rl else None)
        cand = sorted((r for r in by_task.get(name, []) if r['agent'] == 'nop' and r.get('normal') and r.get('video')
                       and r.get('success') in (0, 0.0, False) and match(name, tdp, r, seeded)),
                      key=lambda r: (r.get('seed') or 0, str(r.get('finished') or '')))
        return ({'kind': 'nop-preview', 'src': f"{cand[0]['dir']}/{cand[0]['video']}", 'dir': cand[0]['dir'],
                 'digest_rule': match(name, tdp, cand[0], seeded)} if cand else None)

    # owner rule + decision 72 (lead 12-15): the site shows the service the item actually runs on: full4 runs each test
    # item as its `run` dir (the cheapest live form); where that is a form of the core, its media and label come first
    run_form = {}
    if a.efe_rl_code:
        items_tsv = Path(a.efe_rl_code) / 'eval/efe/suites/full4/items.tsv'
        if not items_tsv.is_file():
            raise SystemExit(f'gate: {items_tsv} missing: cannot tell which form each test item runs as: aborting')
        import csv
        with items_tsv.open() as fh:
            rdr = csv.DictReader(fh, delimiter='\t')
            if not {'item', 'split', 'run'} <= set(rdr.fieldnames or ()):
                raise SystemExit(f'gate: {items_tsv} lacks the item / split / run columns: aborting (review r52)')
            for it in rdr:
                rn = (it.get('run') or '').rstrip('/').rsplit('/', 1)[-1]
                rf = out.get(rn) or {}
                if it['split'] == 'test' and rn and rn != it['item'] and rf.get('form_of') \
                        and not (rf.get('service') == 'S3 isaac51' and rn not in h100):   # never an RT-hidden form (review r52)
                    run_form[it['item']] = rn
        print(f'full4 run forms: {len(run_form)} test items run as a form of their core')

    if a.show_all:                                       # decision 68: a core task's service form video, on the core row
        forms = collections.defaultdict(list)
        for n, r in out.items():
            if (r.get('form_of') and r['publish'] and r.get('video') and not marker(reg[n])
                    and not paused(reg[n]) and n not in HOLD_TASKS):
                # a stale / efe_sync_pending form (its core was re-versioned) lends no video, as for previews (review r35)
                forms[(r['form_of'], mode_of(n, reg[n].get('provenance') or {}, reg[n]['subset']))].append(n)
        lendable = {n for v in forms.values() for n in v}   # forms whose oracle video may show on their core row
        for name, row in out.items():
            # a core row's own video on S3 (RT cores) that is not H100-verified would be hidden by the RT rule: a form the
            # item runs as on a non-RT service (decision 72: the cheapest live form) shows instead (release 39 review)
            own_rt = bool(row['publish'] and row.get('service') == 'S3 isaac51' and name not in h100)
            if row.get('hidden') or row.get('form_of') or row['split'] != 'test':
                continue
            key = (base_of(root_of(name)), mode_of(name, reg[name].get('provenance') or {}, reg[name]['subset']))
            rf = run_form.get(name)
            runs = rf if rf in (forms.get(key) or []) else None   # full4's form, with a lendable oracle video
            if not runs and rf and any(x[0] == rf and not black(x[1], key[1]) for x in valid_forms(key[0], key[1])):
                # full4 runs it as a valid form without an oracle video: that form shows (decision 74 below picks its scene
                # preview, its own or its standard twin's); the core's own video stays reachable as 'originally' (lead 12-15)
                if row['publish'] and row.get('video') and not (row.get('service') == 'S3 isaac51' and name not in h100):
                    row['original_video'] = dict(row['video'], service=row.get('service'))   # never an RT-hidden one
                row['publish'], row['video'] = False, None
                row['nop_pending'] = out[rf].get('nop_pending')   # the run form's nop evidence is the item's (review r53b)
                row['reason'] = f'runs as {rf} (decision 72): its scene preview shows'
                continue
            if row['publish'] and not own_rt and not runs:
                continue                                     # a published non-RT core never borrows another form (review r53)
            cand = [runs] if runs else sorted(f for f in forms.get(key) or [] if not own_rt or out[f]['service'] in NON_RT_SERVICES)
            if cand:
                f = cand[0]
                row['video'] = dict(out[f]['video'], via_form=f)
                row['publish'], row['service'], row['reason'] = True, out[f]['service'], None
                row['nop_pending'] = out[f].get('nop_pending')   # the form's nop-0 evidence is the item's (release 49 review)
                row['via_form'] = {'form': f, 'service': out[f]['service']}
                row['digest_rule'] = {'video': f'from core form {f}', **{f'form_{k}': v for k, v in (out[f].get('digest_rule') or {}).items()}}
        for n, r in out.items():                         # forms stay rows nobody publishes (review r31)
            if r.get('form_of'):
                r['form_video'], r['video'], r['publish'] = r.get('video'), None, False
                r['reason'] = f"runtime form of core task {r['form_of']}, shown as its original"
    if a.show_all:                                       # decision 67: what each listed task shows instead of a video
        leaks = set(json.loads(Path(a.answer_hiding).read_text()).get('badge_tasks') or []) if a.answer_hiding else set()
        for name, row in out.items():
            if row.get('hidden'):
                continue
            row['show'], e = True, reg[name]
            badges = []
            if not row['publish']:
                row['video'] = None
                td = task_dirs.get(name) or resolve_task_path(e['path'], Path(a.efe), Path(a.efe_rl) if a.efe_rl else None)
                try:
                    imgs = task_images(td / 'environment')
                except Exception:
                    imgs = []
                svc = {IMAGE_SERVICE.get(i, ('unknown',))[0] for i in imgs}
                row.setdefault('images', {i: IMAGE_SERVICE.get(i, ('unknown',))[0] for i in imgs})
                if len(svc) == 1 and None not in svc and 'unknown' not in svc:
                    row['service'] = next(iter(svc))
                try:
                    meta = tomllib.loads((td / 'task.toml').read_text()).get('metadata') or {}
                except Exception:
                    meta = {}
                if row.get('black_video'):
                    badges.append('video pending: privileged replay renders no image')
                elif 'localhost/efe-rl/behavior-newton-sim:0.4' in imgs:   # (preview below needs a service)
                    badges.append('video pending: simulator migration (Newton version bump)')
                elif not imgs or None in svc or 'unknown' in svc:
                    badges.append('video pending: simulator migration')
                elif meta.get('oracle') == 'none' or (e.get('provenance') or {}).get('oracle') == 'none':
                    badges.append('no scripted oracle (EFE evidence)')
                elif any(r['agent'] == 'oracle' and r.get('normal') and r.get('video') and r.get('success') in (1, 1.0, True)
                         and r.get('digest') in recorded_digests(e) for r in by_task.get(name, [])):
                    badges.append(PUBLISH_CHECK)        # the run and its video exist; no rule accepts it for this content yet
                else:
                    badges.append('video pending: oracle run')
            if 'no scripted oracle (EFE evidence)' in badges and row.get('service'):   # lead: the service nop run as a scene preview
                seeded = bool(row.get('seeds'))
                tdp = task_dirs.get(name) or resolve_task_path(e['path'], Path(a.efe), Path(a.efe_rl) if a.efe_rl else None)
                cand = sorted((r for r in by_task.get(name, []) if r['agent'] == 'nop' and r.get('normal') and r.get('video')
                               and r.get('success') in (0, 0.0, False) and match(name, tdp, r, seeded)),
                              key=lambda r: (r.get('seed') or 0, str(r.get('finished') or '')))
                if cand:
                    row['preview'] = {'kind': 'nop-preview', 'src': f"{cand[0]['dir']}/{cand[0]['video']}", 'dir': cand[0]['dir'],
                                      'digest_rule': match(name, tdp, cand[0], seeded)}
            if 'no scripted oracle (EFE evidence)' in badges and not row.get('preview') and row['split'] == 'test':
                # decision 68 / 68a: the scene preview of a registered core form (same task: Task and Goal identical) on a service
                key = (base_of(root_of(name)), mode_of(name, e.get('provenance') or {}, e['subset']))
                for f in sorted(n for n, r in out.items() if r.get('form_of') == key[0]
                                and mode_of(n, reg[n].get('provenance') or {}, reg[n]['subset']) == key[1]
                                and not marker(reg[n]) and not (reg[n].get('provenance') or {}).get('qa_hold')
                                and not paused(reg[n])):   # only a form nothing holds (review r35)
                    ef = reg[f]
                    tdf = task_dirs.get(f) or resolve_task_path(ef['path'], Path(a.efe), Path(a.efe_rl) if a.efe_rl else None)
                    try:
                        imf = task_images(tdf / 'environment')
                    except Exception:
                        continue
                    sv = {IMAGE_SERVICE.get(i, ('unknown',))[0] for i in imf}
                    if not imf or len(sv) != 1 or None in sv or 'unknown' in sv:
                        continue
                    cand = sorted((r for r in by_task.get(f, []) if r['agent'] == 'nop' and r.get('normal') and r.get('video')
                                   and r.get('success') in (0, 0.0, False) and match(f, tdf, r, False)),
                                  key=lambda r: str(r.get('finished') or ''))
                    if cand:
                        svc_f = next(iter(sv))
                        row['preview'] = {'kind': 'nop-preview', 'src': f"{cand[0]['dir']}/{cand[0]['video']}", 'dir': cand[0]['dir'],
                                          'via_form': {'form': f, 'service': svc_f}, 'digest_rule': match(f, tdf, cand[0], False)}
                        row.setdefault('service', svc_f)
                        break
            if row['split'] == 'test' and not row['publish'] and not row.get('black_video') and not row.get('form_of'):
                key = (base_of(root_of(name)), mode_of(name, e.get('provenance') or {}, e['subset']))
                if len(badges) == 1 and badges[0] in PENDING_BADGES:
                    # decision 74: a core test item whose own dir (native) or a registered form nothing holds is on one of
                    # the 5 services with nop-0 evidence is a ready item; it shows a scene preview instead of "pending"
                    native = bool(row.get('service') and badges[0] in ('video pending: oracle run', PUBLISH_CHECK) and row.get('nop')
                                  and (not e['subset'].startswith('test_rtx') or row['service'] == 'S3 isaac51'))
                    # an RT original on a non-S3 mapping (roboarc Nyx: its image is S5 for the raster renderer only) is ready
                    # only via a form; an S3 Isaac RT row is on its service (the RT rule hides its video, not its readiness)
                    pref = run_form.get(name)                    # full4 runs the item as this form (decision 72)
                    forms = sorted(valid_forms(key[0], key[1]), key=lambda x: x[0] != pref)   # stable: full4's form first
                    rform, prev = None, None                     # rform: the form the item runs as
                    pref_f = next((x for x in forms if x[0] == pref), None)   # full4's form, valid (decision 72)
                    if pref_f:
                        rform = pref_f                           # the item runs as it, native or not
                    elif not native and forms:
                        rform = next((x for x in forms if not black(x[1], key[1])), forms[0])
                    s3_hidden = row.get('service') == 'S3 isaac51' and name not in h100
                    if native and s3_hidden and not pref_f:
                        # no run form: an unverified S3 row the RT rule would hide shows a non-RT form's preview (review r54)
                        for f, svc_f, tdf in forms:
                            if svc_f in NON_RT_SERVICES and not black(svc_f, key[1]) and (pv := form_preview(f, tdf)):
                                prev, rform = dict(pv, via_form={'form': f, 'service': svc_f}), (f, svc_f, tdf)
                                break
                    if prev is None and native and not pref_f and not black(row.get('service'), key[1]):
                        prev = own_preview(name, e, row)         # only when it does not run as a form
                    if prev is None and not pref_f:
                        for f, svc_f, tdf in forms:              # first valid form with a nop video: its preview
                            if black(svc_f, key[1]):
                                continue
                            pv = form_preview(f, tdf)
                            if pv:
                                prev, rform = dict(pv, via_form={'form': f, 'service': svc_f}), (f, svc_f, tdf)
                                break
                    if prev is None and pref_f and not black(pref_f[1], key[1]) and (pv := form_preview(pref_f[0], pref_f[2])):
                        prev = dict(pv, via_form={'form': pref_f[0], 'service': pref_f[1]})   # the run form's own preview
                    if (native or forms) and prev is None and key[1] == 'privileged':
                        # decision 74 (preview lending, lead 12-14): a privileged row with no nop video shows its
                        # standard twin form's scene preview (same scene), labelled with that form
                        target = rform[1] if rform else row.get('service')
                        for f, svc_f, tdf in valid_forms(key[0], 'standard'):
                            if svc_f != target:
                                continue                         # same service only: no RT video lent past the RT rule (review r43b)
                            pv = form_preview(f, tdf)
                            if pv:
                                prev = dict(pv, via_form={'form': f, 'service': svc_f}, twin=True)
                                break
                    if native or forms:
                        row['ready'] = True
                        row.pop('nop_pending', None)             # the item's nop-0 evidence is the form's (review r43)
                        if rform:
                            row['ready_form'] = {'form': rform[0], 'service': rform[1]}
                            row['service'] = rform[1]
                        if prev:
                            row['preview'] = prev
                        badges = [READY_BADGE if prev else READY_BLACK if black(row.get('service'), key[1]) else READY_PENDING]
                elif (badges == ['no scripted oracle (EFE evidence)'] and row.get('service') and row.get('nop')
                      and (not e['subset'].startswith('test_rtx') or row['service'] == 'S3 isaac51')):
                    row['ready'] = True                          # lead 12-14: a native EFE item with nop 0 is ready (an RT
                    pref = run_form.get(name)                    # row's video may stay hidden; its readiness does not)
                    s3_hidden = row['service'] == 'S3 isaac51' and name not in h100
                    if pref or s3_hidden:                        # full4's form (decision 72), else a non-RT form: its preview
                        for f, svc_f, tdf in sorted(valid_forms(key[0], key[1]), key=lambda x: x[0] != pref):
                            if ((f == pref and (svc_f in NON_RT_SERVICES or f in h100)) or (s3_hidden and svc_f in NON_RT_SERVICES)) and not black(svc_f, key[1]) \
                                    and (pv := form_preview(f, tdf)):
                                row['preview'] = dict(pv, via_form={'form': f, 'service': svc_f})
                                row['ready_form'], row['service'] = {'form': f, 'service': svc_f}, svc_f
                                break
                    if not row.get('preview'):
                        badges.append(READY_PENDING)
            if str((e.get('provenance') or {}).get('evidence') or '').startswith('decision-47'):
                badges.append('solvability from an Opus solve (decision 47), no scripted oracle')
            if row.get('nop_pending') and (row.get('service') or row.get('publish')):   # only where the item could show
                badges.append('nop pending')
            elif row.get('nop_pending') and not row.get('publish'):
                row['nop_pending'] = None                    # a row on no service: 'video pending: simulator migration' says it
            if name in leaks:
                badges.append('answer hiding pending')
            row['badges'] = badges

    # decision 87b labels: test from the registry (the registrar's per_task.json when made from this registry), train / dev
    # from the rows above
    rd_test, rd_basis = registry_readiness(reg), 'registry (numbers.py rules, computed by the gate)'
    pt = per_task_file(a.per_task, a.data, regdoc) if a.per_task else None
    if pt is not None:
        try:
            ext = {t: {'modes': {m: {'ready': x.get('ready') is True, 'oracle': x.get('oracle') is True, 'dir': x.get('dir')}
                                 for m, x in sorted(v['modes'].items())},
                       'task_ready': v.get('task_ready') is True, 'oracle_ready': v.get('oracle_ready') is True}
                   for t, v in pt['tasks'].items()}
            if any(not v['modes'] or v['task_ready'] != all(x['ready'] for x in v['modes'].values())
                   or v['oracle_ready'] != all(x['oracle'] for x in v['modes'].values()) for v in ext.values()):
                raise ValueError('task-level labels inconsistent with the modes')
        except (AttributeError, KeyError, TypeError, ValueError) as x:
            print(f'decision 87b: per_task.json unreadable ({type(x).__name__}: {x}): not used')
            ext = None
        if ext is not None:
            same_dirs = bool(ext) and set(ext) == set(rd_test) and all(
                set(ext[t]['modes']) == set(rd_test[t]['modes']) and all(ext[t]['modes'][m]['dir'] == rd_test[t]['modes'][m]['dir'] for m in ext[t]['modes'])
                for t in ext)
            diff = sorted(t for t in set(ext) | set(rd_test) if ext.get(t) != rd_test.get(t))
            print(f"decision 87b: per_task.json (efe-rl-data {pt['summary']['registry'][:10]}) is from this registry; "
                  f"{len(diff)} tasks differ from the gate's own computation{': ' + ', '.join(diff[:5]) if diff else ''}")
            if same_dirs:
                rd_test, rd_basis = ext, f"registry (registrar per_task.json, efe-rl-data {pt['summary']['registry'][:10]})"
            else:
                print('decision 87b: per_task.json covers other tasks / mode dirs than this registry: not used')
    elif a.per_task:
        print('decision 87b: per_task.json is missing or from another registry: computed from this registry instead')
    readiness = {'test': {'basis': rd_basis, 'tasks': rd_test,
                          'mode_dirs': {x['dir']: t for t, v in rd_test.items() for x in v['modes'].values()}},
                 **({sp: trainval_readiness(a.per_task_all, regdoc, reg, out, sp) for sp in ('train', 'val')} if a.per_task_all else
                    {sp: {'basis': 'gate rows (published or decision-74 ready on S1 / S2; own oracle trial)',
                          'tasks': gate_readiness(out, reg, sp)} for sp in ('train', 'val')})}
    if core is not None and (extra := sorted(set(rd_test) - core)):
        print(f'decision 87b: WARNING {len(extra)} labelled test tasks are not in core_set.toml, e.g. {extra[:3]}')
    for sp, v in readiness.items():
        n = len(v['tasks'])
        print(f"decision 87b {sp}: task ready {sum(x['task_ready'] for x in v['tasks'].values())}/{n}, "
              f"oracle ready {sum(x['oracle_ready'] for x in v['tasks'].values())}/{n} [{v['basis']}]")

    # owner 12-15 (simulator label): a ready test mode dir (decision 87b: a registered S1 MuJoCo 4 / S2 Newton form) is shown
    # on the engine of its run form (numbers.py run_form; the registrar's per_task.json when it is used above), not on the
    # original's (decision 86 run_form_hold may keep the original as full4's run dir; readiness does not depend on that).
    # Media: the run form's oracle video, else its scene preview (or its standard twin's, same service); else the media
    # already chosen stays, marked with the service it was made on (build_data labels it as such, never as the run form's
    # engine), except an S3 one the RT rule would hide (not H100-verified), which goes.
    if a.show_all:
        run_forms = registry_run_forms(reg)
        if pt is not None and rd_basis.startswith('registry (registrar per_task.json'):
            ptf = {x.get('dir'): x.get('run_form') for v in pt['tasks'].values() for x in v['modes'].values() if x.get('ready') is True}
            if (nd := sorted(d for d in ptf if ptf[d] != run_forms.get(d))):
                print(f'sim label: per_task.json run_form differs from the registry rule on {len(nd)} mode dirs '
                      f'(per_task.json used), e.g. {nd[:3]}')
            run_forms = {d: f for d, f in ptf.items() if f}
        rd_dirs = {x['dir']: x for v in rd_test.values() for x in v['modes'].values()}
        relab = collections.Counter()
        for name, row in out.items():
            x = rd_dirs.get(name)
            if row['split'] != 'test' or not row.get('show') or row.get('hidden') or row.get('form_of') or not (x and x['ready']):
                continue
            rf = run_forms.get(name)
            svc = migrated_service(reg.get(rf) or {})
            if not svc:
                raise SystemExit(f'gate: {name} is ready (decision 87b) but its run form {rf!r} is not on S1 / S2: aborting')
            orig = row.get('service')
            if row['publish']:
                media_svc = (row.get('via_form') or {}).get('service') or orig
            elif (row.get('preview') or {}).get('src'):
                media_svc = (row['preview'].get('via_form') or {}).get('service') or orig
            else:
                media_svc = None
            if orig == svc and media_svc in (None, svc):
                continue
            key = (base_of(root_of(name)), mode_of(name, reg[name].get('provenance') or {}, reg[name]['subset']))
            form_oracle = _rd_has_oracle(reg[rf])
            keep = [b for b in (row.get('badges') or []) if not b.startswith(('video pending', 'ready:')) and b != 'nop pending'
                    and not (b == 'no scripted oracle (EFE evidence)' and form_oracle)]
            own_video = row['video'] if row['publish'] and not row.get('via_form') else None
            fv = out.get(rf, {}).get('form_video') if rf in lendable else None
            pv = None
            if not fv:
                pv = next((dict(p, via_form={'form': f, 'service': s}) for f, s, td in valid_forms(key[0], key[1])
                           if f == rf and not black(s, key[1]) and (p := form_preview(f, td))), None)
            if not fv and not pv and key[1] == 'privileged':
                std_rf = run_forms.get(RD_SUFFIX.sub('', name) + '-standard')
                pv = next((dict(p, via_form={'form': f, 'service': s}, twin=True)
                           for f, s, td in sorted(valid_forms(key[0], 'standard'), key=lambda y: y[0] != std_rf)
                           if s == svc and not black(s, 'standard') and (p := form_preview(f, td))), None)
            if (fv or pv) and own_video and not (orig == 'S3 isaac51' and name not in h100):
                row['original_video'] = dict(own_video, service=orig)   # the 'Originally' link (never an RT-hidden one)
            if fv:
                row['video'] = dict(fv, via_form=rf)
                row['publish'], row['reason'] = True, None
                row['via_form'] = {'form': rf, 'service': svc}
                row['digest_rule'] = {'video': f'from core form {rf}', **{f'form_{k}': v for k, v in (out[rf].get('digest_rule') or {}).items()}}
                row['nop_pending'] = out[rf].get('nop_pending')
                row.pop('preview', None)
                row['badges'] = keep + (['nop pending'] if row['nop_pending'] else [])
                relab[(row['bench'], 'oracle video of the run form')] += 1
            elif pv:
                row['publish'], row['video'] = False, None
                row.pop('via_form', None)
                row['preview'] = pv
                row['nop_pending'] = None
                row.pop('digest_rule', None)
                if pv.get('digest_rule'):
                    row['digest_rule'] = {f'form_preview_{k}': v for k, v in pv['digest_rule'].items()}
                row['badges'] = [READY_BADGE] + keep
                relab[(row['bench'], 'scene preview of the run form' + (' (standard twin)' if pv.get('twin') else ''))] += 1
            elif media_svc == 'S3 isaac51' and name not in h100:
                row['publish'], row['video'], row['nop_pending'] = False, None, None
                row.pop('via_form', None)
                row.pop('preview', None)
                row.pop('digest_rule', None)
                row['badges'] = [READY_PENDING] + keep
                relab[(row['bench'], 'no picture (the original S3 media is not H100-verified)')] += 1
            elif media_svc:
                row['media_service'] = media_svc               # build_data: labelled with this engine, not the run form's
                row['badges'] = ([] if row['publish'] else [READY_BADGE]) + keep + (['nop pending'] if row.get('nop_pending') else [])
                relab[(row['bench'], f'original media kept ({media_svc})')] += 1
            else:
                row['badges'] = [READY_PENDING] + keep
                relab[(row['bench'], 'no picture yet')] += 1
            row['service'], row['ready'] = svc, True
            row['ready_form'] = {'form': rf, 'service': svc}
            row['original_service'] = orig
            row['sim_label_rule'] = f'decision 87b ready via {rf} on {svc} (owner 12-15; was {orig or "no service"})'
        for (b, how), n in sorted(relab.items()):
            print(f'sim label (owner 12-15): {n:4d} {b}: shown on the run form engine; media: {how}')

    seen = sorted({i for r in out.values() for i in (r.get('images') or {})})
    image_table = {i: {'service': IMAGE_SERVICE.get(i, ('unknown',))[0],
                       'engine': IMAGE_SERVICE.get(i, (None, 'not in the image table: held'))[1]} for i in seen}
    Path(a.out).write_text(json.dumps({'rules': RULES, 'image_service': image_table, 'registry_sha256': regdoc.get('content_sha256'),
                                       'pools': {sp: pools[sp].get('registry_sha256') for sp in pools}, 'readiness': readiness, 'tasks': out}, indent=0))
    c = collections.Counter((r['split'], r['bench'], f"publish ({r['service']})" if r['publish'] else r['reason']) for r in out.values())
    for i, v in image_table.items():
        print(f"  image {i}: {v['service']}  [{v['engine']}]")
    if a.show_all:
        sh = collections.Counter((r['split'], bool(r.get('show')), bool(r['publish'])) for r in out.values())
        print('show-all: ' + ', '.join(f"{sp} shown {sh[(sp, True, True)] + sh[(sp, True, False)]} (video {sh[(sp, True, True)]})"
                                       for sp in ('train', 'val', 'test')))
    for n_, r in sorted(out.items()):                    # lead 12-16 (a3): rows shown on a registry-cited GPU trial
        dr = (r.get('digest_rule') or {}).get('oracle') or {}
        if r['publish'] and 'cited GPU trial' in str(dr.get('rule')):
            print(f"carry-over: cited GPU trial: {n_} (trial {str(dr.get('trial_digest'))[:19]}..., old {str(dr.get('from_digest'))[:19]}...)")
    tot = collections.Counter((r['split'], r['publish']) for r in out.values())
    print(f'{a.out}: ' + ', '.join(f'{sp} {tot[(sp, True)]}/{tot[(sp, True)] + tot[(sp, False)]}' for sp in ('train', 'val', 'test')))
    for k, n in sorted(c.items()):
        print(f'  {n:5d}  {k[0]:5s} {k[1]:24s} {k[2]}')


if __name__ == '__main__':
    main()
