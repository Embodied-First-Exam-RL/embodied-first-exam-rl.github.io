#!/usr/bin/env python3
"""End-to-end tests of scripts/gate.py's decision-56 path (GPU-pinned trial digests), on a synthetic registry.

Each case builds a registry + pools + task dir + run index in a scratch dir, runs gate.py as the Makefile does, and
reads gate.json. The GPU-pinned digests come from the shared efe-rl helper (efe_rl/trial_digests.py), the same code the
gate calls; EFE_RL_CODE names that checkout (default: the workspace's site worktree).

    EFE_RL_CODE=<efe-rl checkout> python3 -I scripts/test_gate.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import re

HERE = Path(__file__).resolve().parent
# the workspace root: the first ancestor holding efe-rl/ (the site repo itself, or a worktree under data/worktrees/)
WS = next((p for p in HERE.parents if (p / 'efe-rl').is_dir()), HERE.parents[1])
CODE = Path(os.environ.get('EFE_RL_CODE') or WS / 'data/worktrees/efe-rl-site-p2')
# the gate's decision-56 helper self-test runs on a real anchored task dir (gate.SELFTEST_DIR, an @ports path) against a
# recorded trial digest, so the gate needs the efe-rl checkout whose data/ports holds it (--efe-rl); EFE_RL overrides
EFE_RL = Path(os.environ.get('EFE_RL') or WS / 'efe-rl')
_ST = re.search(r"^SELFTEST_DIR = '@ports/([^']+)'", (HERE / 'gate.py').read_text(), re.M)
SELFTEST_FIXTURE = EFE_RL / 'data/ports' / _ST.group(1) if _ST else None
SIM = 'localhost/efe-rl/mj4-base:0.4'          # an S1 image in gate.IMAGE_SERVICE
GPU_BLOCK = """    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
"""


def compose(gpu: bool, extra: str = '') -> str:
    return f"services:\n  sim:\n    image: {SIM}\n{GPU_BLOCK if gpu else ''}{extra}"


@unittest.skipUnless((CODE / 'efe_rl/trial_digests.py').is_file(), f'no decision-56 helper under {CODE}')
@unittest.skipUnless(SELFTEST_FIXTURE is not None and SELFTEST_FIXTURE.is_dir(),
                     f'no gate self-test fixture (gate.SELFTEST_DIR) under {EFE_RL}/data/ports: set EFE_RL')
class GateDecision56(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir=os.environ.get('TMPDIR')))
        sys.path.append(str(CODE))
        from efe_rl import trial_digests
        del sys.path[-1]
        self.T = trial_digests

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def task(self, name: str, compose_text: str) -> Path:
        d = self.tmp / 'data/tasks/train/demo' / name
        (d / 'environment').mkdir(parents=True)
        (d / 'task.toml').write_text(f'[task]\nname = "demo/{name}"\n\n[metadata]\nsimulator = "mujoco"\n')
        (d / 'instruction.md').write_text('Do the task.\n')
        (d / 'environment/docker-compose.yaml').write_text(compose_text)
        # as every efe-rl-data task dir: a DIGEST file (outside the digest); the gate takes a --data dir only when its DIGEST
        # is the registry digest, else it resolves the registry path (here: nothing), so without it no case reaches a digest rule
        (d / 'DIGEST').write_text(self.T.digest(d) + '\n')
        return d

    def run_gate(self, tasks: dict, rows: list, helper: bool = True, prov: dict | None = None, extra: list | None = None) -> dict:
        """tasks: name -> registry digest; rows: run-index rows; prov: name -> extra provenance; extra: more gate flags.
        Returns gate.json's tasks."""
        sd = self.tmp / 'splits'
        (sd / 'pools').mkdir(parents=True, exist_ok=True)
        reg = {'content_sha256': 'test-registry', 'tasks': {
            n: {'split': 'train', 'subset': 'train:a', 'benchmark': 'demo', 'path': f'tasks/demo/{n}', 'digest': dg,
                'provenance': {'source': 'a', 'validation': 'synthetic', **((prov or {}).get(n) or {})}} for n, dg in tasks.items()}}
        (sd / 'registry.json').write_text(json.dumps(reg))
        (sd / 'pools/train.json').write_text(json.dumps({'registry_sha256': 'test-registry', 'tasks': dict(tasks)}))
        (sd / 'pools/val.json').write_text(json.dumps({'registry_sha256': 'test-registry', 'tasks': {}}))
        (self.tmp / 'runs.json').write_text(json.dumps(rows))
        (self.tmp / 'efe').mkdir(exist_ok=True)
        cmd = [sys.executable, '-I', str(HERE / 'gate.py'), '--splits', str(sd), '--runs', str(self.tmp / 'runs.json'),
               '--efe', str(self.tmp / 'efe'), '--data', str(self.tmp / 'data'), '--work', str(self.tmp / 'work'),
               '--out', str(self.tmp / 'gate.json')] + (['--efe-rl-code', str(CODE), '--efe-rl', str(EFE_RL)] if helper else []) + list(extra or [])
        r = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.stdout = r.stdout
        if helper:                                       # the helper really ran (its self-test on the real fixture passed)
            self.assertIn('decision 56 helper self-test: ok', r.stdout)
        return json.loads((self.tmp / 'gate.json').read_text())['tasks']

    @staticmethod
    def row(name, agent, digest, success, d):
        return {'dir': str(d), 'task': name, 'split': 'train', 'origin': 'eval-run:synthetic', 'agent': agent,
                'model': None, 'video': 'v.mp4' if agent == 'oracle' else None, 'success': success, 'exception': False,
                'finished': '2026-12-14T00:00:00', 'normal': True, 'digest': digest, 'lease': None, 'run': 'synthetic',
                'seed': None}

    def gpu_case(self, name='demo-gpu-i00-standard', extra=''):
        d = self.task(name, compose(True, extra))
        return name, d

    def test_gpu_pinned_trials_are_accepted_with_evidence(self):
        name, d = self.gpu_case()
        reg_digest = self.T.digest(d)
        cand = self.T.candidate_digests(d)
        self.assertEqual(len(set(cand.values())), 8)
        self.assertNotIn(reg_digest, cand.values())
        rows = [self.row(name, 'oracle', cand[3], 1, self.tmp / 'o'), self.row(name, 'nop', cand[5], 0, self.tmp / 'n')]
        t = self.run_gate({name: reg_digest}, rows)[name]
        self.assertTrue(t['publish'], t['reason'])
        self.assertEqual(t['service'], 'S1 mj4')
        self.assertEqual(t['digest_rule']['oracle'], {'rule': 'decision 56', 'registered_digest': reg_digest,
                                                      'trial_digest': cand[3], 'gpu': 3, 'state': 'final', 'seed': None})
        self.assertEqual(t['digest_rule']['nop']['gpu'], 5)

    def test_without_the_helper_nothing_gpu_pinned_is_accepted(self):
        name, d = self.gpu_case()
        cand = self.T.candidate_digests(d)
        rows = [self.row(name, 'oracle', cand[3], 1, self.tmp / 'o'), self.row(name, 'nop', cand[5], 0, self.tmp / 'n')]
        t = self.run_gate({name: self.T.digest(d)}, rows, helper=False)[name]
        self.assertFalse(t['publish'])
        self.assertIn('oracle trial', t['reason'])

    def test_cpu_task_never_matches_a_rewrite(self):
        name = 'demo-cpu-i00-standard'
        d = self.task(name, compose(False))
        # the digest of this very task (same name, same files) with the GPU request a rewrite would pin: a CPU task's
        # trial showing it is refused, because only GPU-declaring tasks get decision-56 digests
        g = self.tmp / 'gpu_copy' / name
        shutil.copytree(d, g)
        (g / 'environment/docker-compose.yaml').write_text(compose(True))
        pinned = self.T.candidate_digests(g)[0]
        rows = [self.row(name, 'oracle', pinned, 1, self.tmp / 'o'), self.row(name, 'nop', self.T.digest(d), 0, self.tmp / 'n')]
        t = self.run_gate({name: self.T.digest(d)}, rows)[name]
        self.assertFalse(t['publish'])
        self.assertIn('oracle trial', t['reason'])

    def test_drifted_dir_gets_no_rewrite(self):
        name, d = self.gpu_case()
        cand = self.T.candidate_digests(d)              # rewrites of the dir on disk, which is not the registered one
        rows = [self.row(name, 'oracle', cand[3], 1, self.tmp / 'o'), self.row(name, 'nop', cand[5], 0, self.tmp / 'n')]
        (d / 'DIGEST').write_text('sha256:' + '0' * 64 + '\n')   # the mirror names the registered digest; its bytes drifted
        t = self.run_gate({name: 'sha256:' + '0' * 64}, rows)[name]
        self.assertFalse(t['publish'])
        self.assertIn('oracle trial', t['reason'])
        self.assertIn('does not hash to the registry digest', self.stdout)   # refused by the drift guard, not a missing dir

    def test_unknown_compose_gpu_format_fails_closed(self):
        name, d = self.gpu_case(extra='  other:\n    image: busybox\n    runtime: nvidia\n')
        with self.assertRaises(RuntimeError):
            self.T.candidate_digests(d)
        # the digests hostd's non-strict rewrite would really produce for this task: still refused (strict check)
        hostd = {}
        for g_ in (2, 6):
            c = self.tmp / f'hostd{g_}' / name
            shutil.copytree(d, c)
            self.assertTrue(self.T.cdi_rewrite(c, g_))
            hostd[g_] = self.T.digest(c)
        rows = [self.row(name, 'oracle', hostd[2], 1, self.tmp / 'o'), self.row(name, 'nop', hostd[6], 0, self.tmp / 'n')]
        t = self.run_gate({name: self.T.digest(d)}, rows)[name]
        self.assertFalse(t['publish'])
        self.assertIn('oracle trial', t['reason'])

    def test_recorded_pinned_digest_is_ignored(self):
        name, d = self.gpu_case()
        reg_digest = self.T.digest(d)
        rows = [dict(self.row(name, 'oracle', 'sha256:' + '4' * 64, 1, self.tmp / 'o'), pinned_digest=reg_digest),
                dict(self.row(name, 'nop', 'sha256:' + '5' * 64, 0, self.tmp / 'n'), pinned_digest=reg_digest)]
        t = self.run_gate({name: reg_digest}, rows)[name]
        self.assertFalse(t['publish'])

    # decision 64d applied to videos (lead 12-16): an apt-twin re-version carries its old trials over
    def apt_case(self, old_extra='', old_missing=False):
        """A CPU task whose sim Dockerfile moved to the apt twin of its base; its oracle ran on the old bytes. Returns
        (name, new dir, old digest, provenance). old_extra: a line only the old Dockerfile had (not a tag swap)."""
        name = 'demo-apt-i00-standard'
        twin, pred = 'localhost/sirua-tb/mujoco4:0.1.1', 'localhost/sirua-tb/mujoco4:0.1.0'
        d = self.task(name, compose(False))
        (d / 'environment/Dockerfile').write_text(f'FROM {twin}\nRUN true\n')
        (d / 'DIGEST').write_text(self.T.digest(d) + '\n')
        old = self.tmp / 'old' / name
        shutil.copytree(d, old)
        (old / 'environment/Dockerfile').write_text(f'FROM {pred}\nRUN true\n{old_extra}')
        old_digest = self.T.digest(old)
        (old / 'DIGEST').write_text(old_digest + '\n')
        if old_missing:
            shutil.rmtree(old)
        prov = {'reversioned': {'kind': 'd79_apt_public', 'old': {'path': str(old), 'digest': old_digest}},
                'carry_over': {'validated_digest': old_digest, 'proof': f'whitelist ok; base_proof: {pred} -> {twin}',
                               'base_proof_ref': 'rows.jsonl'}}
        return name, d, old_digest, prov

    def apt_gate(self, name, d, old_digest, prov):
        (self.tmp / 'efe').mkdir(exist_ok=True)             # --carry-over needs an EFE git checkout (unused by apt hops)
        subprocess.run(['git', 'init', '-q', str(self.tmp / 'efe')], check=True)
        # the carry-over check reads the registered dir (registry path tasks/demo/<name> under --efe), as the gate does
        shutil.copytree(d, self.tmp / 'efe/tasks/demo' / name)
        rows = [self.row(name, 'oracle', old_digest, 1, self.tmp / 'o'), self.row(name, 'nop', self.T.digest(d), 0, self.tmp / 'n')]
        return self.run_gate({name: self.T.digest(d)}, rows, prov={name: prov},
                             extra=['--carry-over', '--efe-old-repo', str(self.tmp / 'efe')])[name]

    def test_apt_twin_carries_the_old_oracle_video(self):
        name, d, od, prov = self.apt_case()
        t = self.apt_gate(name, d, od, prov)
        self.assertTrue(t['publish'], t['reason'])
        self.assertEqual(t['digest_rule']['oracle']['rule'], 'carry-over (decision 64d, apt twin)')
        self.assertEqual(t['digest_rule']['oracle']['from_digest'], od)

    def test_apt_twin_with_an_extra_diff_line_is_refused(self):
        name, d, od, prov = self.apt_case(old_extra='RUN echo not-a-tag-swap\n')
        t = self.apt_gate(name, d, od, prov)
        self.assertFalse(t['publish'])
        self.assertIn('oracle trial', t['reason'])
        self.assertIn('lines added or deleted', self.stdout)

    def test_apt_twin_missing_old_dir_is_refused(self):
        # the old dir is gone and reversing the tag swap cannot give the old bytes (they had one more line)
        name, d, od, prov = self.apt_case(old_extra='RUN echo gone\n', old_missing=True)
        t = self.apt_gate(name, d, od, prov)
        self.assertFalse(t['publish'])
        self.assertIn('reversing the apt-twin tags does not give the old digest', self.stdout)

    def test_apt_twin_missing_old_dir_rebuilt_by_reversing_the_swap(self):
        name, d, od, prov = self.apt_case(old_missing=True)
        t = self.apt_gate(name, d, od, prov)
        self.assertTrue(t['publish'], t['reason'])
        self.assertIn('apt-twin tags reversed', t['digest_rule']['oracle']['source'])

    def test_apt_twin_without_base_proof_is_not_a_carry_over(self):
        name, d, od, prov = self.apt_case()
        prov['carry_over'].pop('base_proof_ref')
        t = self.apt_gate(name, d, od, prov)
        self.assertFalse(t['publish'])

    def test_unrelated_digest_is_rejected(self):
        name, d = self.gpu_case()
        rows = [self.row(name, 'oracle', 'sha256:' + '3' * 64, 1, self.tmp / 'o'),
                self.row(name, 'nop', self.T.digest(d), 0, self.tmp / 'n')]
        t = self.run_gate({name: self.T.digest(d)}, rows)[name]
        self.assertFalse(t['publish'])


# lead 12-16: every image tag the current registry references must be in gate.IMAGE_SERVICE, so a new image tag (e.g. a
# decision-64d apt twin) can never silently turn ready tasks into "engine unknown". Scope: our own built images
# (localhost/...): an EFE upstream image that is not in the table is deliberately held (decision 54) and is only listed.
EFE_RL_DATA = Path(os.environ.get('EFE_RL_DATA') or WS / 'efe-rl-data')
EFE_CHECKOUT = Path(os.environ.get('EFE') or WS / 'embodied-first-exam')
REGISTRY_REV = os.environ.get('REGISTRY_REV', 'origin/main')   # the efe-rl-data commit whose splits/registry.json is read


@unittest.skipUnless((EFE_RL_DATA / '.git').exists() and EFE_RL.is_dir(), f'no efe-rl-data / efe-rl checkout under {WS}')
class RegistryImages(unittest.TestCase):
    def test_every_local_image_tag_is_mapped(self):
        sys.path.insert(0, str(HERE))
        import gate
        raw = subprocess.run(['git', '-C', str(EFE_RL_DATA), 'show', f'{REGISTRY_REV}:splits/registry.json'],
                             capture_output=True, check=True).stdout
        reg = json.loads(raw)['tasks']
        where = {}                                       # tag -> a task that references it
        local = 0
        for name, e in sorted(reg.items()):
            p = e.get('provenance') or {}
            refs = [p.get('sim_image'), p.get('base_image')] + list(p.get('image_refs') or []) + list(
                (p.get('images') or {}) if isinstance(p.get('images'), (dict, list)) else [])
            try:
                d = gate.resolve_task_path(e['path'], EFE_CHECKOUT, EFE_RL)
            except SystemExit:
                d = None
            if d is not None and (d / 'environment').is_dir():
                local += 1
                refs += gate.task_images(d / 'environment')
            for r in refs:
                if r and str(r).split():                 # a free-text ref: its first token ('<tag> (note)')
                    where.setdefault(str(r).split()[0].split('@')[0], name)
        unknown = {t: n for t, n in sorted(where.items()) if t.startswith('localhost/') and t not in gate.IMAGE_SERVICE
                   and t not in gate.HELD_LOCAL_IMAGES}
        upstream = sorted(t for t in where if not t.startswith('localhost/') and t not in gate.IMAGE_SERVICE)
        print(f'\nregistry {REGISTRY_REV}: {len(reg)} entries, {local} task dirs read, {len(where)} image tags; '
              f'EFE upstream tags held (not in the table): {len(upstream)}')
        self.assertGreater(local, len(reg) // 2, 'fewer than half the registered task dirs are on this host')
        self.maxDiff = None
        self.assertEqual(unknown, {}, f'{len(unknown)} local image tags in neither gate.IMAGE_SERVICE nor gate.HELD_LOCAL_IMAGES '
                                      f'(tag -> a task using it): {unknown}')
        self.assertFalse(set(gate.HELD_LOCAL_IMAGES) & set(gate.IMAGE_SERVICE), 'a tag both mapped and held')


class Readiness87b(unittest.TestCase):
    """Decision 87b labels: registry_readiness (numbers.py rules) and gate_readiness (train / dev rows)."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(HERE))
        import gate
        cls.g = gate

    def test_registry_readiness(self):
        S1 = {'service': 'S1 MuJoCo 4.0.1'}
        reg = {
            'a-i00-standard': {'split': 'test'}, 'a-i00-privileged': {'split': 'test'},
            'a-i00-mj4-standard': {'split': 'test', 'core_form': True, 'variant_of': 'a-i00-standard',
                                   'provenance': {'migration': dict(S1, oracle={'reward': 1})}},
            'a-i00-mj4-privileged': {'split': 'test', 'core_form': True, 'core_of': 'a-i00',
                                     'provenance': {'migration': dict(S1)}},
            'b-i00-standard': {'split': 'test'},
            'b-i00-mj4-standard': {'split': 'test', 'core_form': True, 'variant_of': 'b-i00-standard',
                                   'provenance': {'migration': dict(S1, oracle={'reward': 1}), 'qa_hold': 'x'}},
            'c-i00-standard': {'split': 'test'},
            'c-i00-s4-standard': {'split': 'test', 'core_form': True, 'variant_of': 'c-i00-standard',
                                  'provenance': {'migration': {'service': 'S4 SAPIEN 3.0.3', 'oracle': {'reward': 1}}}},
            'd-i00-standard': {'split': 'train'},
        }
        r = self.g.registry_readiness(reg)
        self.assertEqual(sorted(r), ['a-i00', 'b-i00', 'c-i00'])
        self.assertTrue(r['a-i00']['task_ready'])
        self.assertFalse(r['a-i00']['oracle_ready'])                 # the privileged form has no own oracle
        self.assertEqual(r['a-i00']['modes']['standard'], {'ready': True, 'oracle': True, 'dir': 'a-i00-standard'})
        self.assertFalse(r['b-i00']['task_ready'])                   # qa_hold
        self.assertFalse(r['c-i00']['modes']['standard']['ready'])   # S4 is not S1 / S2

    def test_gate_readiness(self):
        reg = {n: {'provenance': {}, 'subset': 'train'} for n in ('x-standard', 'x-privileged', 'y-standard', 'z-standard')}
        out = {'x-standard': {'split': 'train', 'bench': 'b', 'show': True, 'publish': True, 'service': 'S1 mj4', 'oracle': ['r', 'd']},
               'x-privileged': {'split': 'train', 'bench': 'b', 'show': True, 'publish': False, 'ready': True, 'service': 'S2 newton'},
               'y-standard': {'split': 'train', 'bench': 'b', 'show': True, 'publish': True, 'service': 'S4 sapien3', 'oracle': ['r', 'd']},
               'z-standard': {'split': 'val', 'bench': 'b', 'publish': True, 'service': 'S1 mj4', 'oracle': ['r', 'd']}}
        r = self.g.gate_readiness(out, reg, 'train')
        self.assertEqual(r['b|x'], {'modes': {'privileged': {'ready': True, 'oracle': False}, 'standard': {'ready': True, 'oracle': True}},
                                    'task_ready': True, 'oracle_ready': False})
        self.assertFalse(r['b|y']['task_ready'])
        self.assertTrue(self.g.gate_readiness(out, reg, 'val')['b|z']['oracle_ready'])   # no 'show' key: published rows
        out['x-realtime'] = {'split': 'train', 'bench': 'b', 'show': False, 'publish': False, 'service': 'S1 mj4'}
        reg['x-realtime'] = {'provenance': {}, 'subset': 'train'}
        self.assertFalse(self.g.gate_readiness(out, reg, 'train')['b|x']['task_ready'])   # an unlisted sibling mode counts

    def test_trainval_readiness_from_numbers_all(self):
        reg = {'m-i00-standard': {'split': 'val', 'benchmark': 'mw'}, 'm-i00-privileged': {'split': 'val', 'benchmark': 'mw'},
               'm-i00-tv2-mj4-standard': {'split': 'val', 'benchmark': 'mw', 'variant_of': 'm-i00-tv2-standard'},
               'm-i00-tv2-standard': {'split': 'val', 'benchmark': 'mw', 'variant_of': 'm-i00-standard'},
               'm-i00-tv2-mj4-privileged': {'split': 'val', 'benchmark': 'mw', 'variant_of': 'm-i00-privileged'}}
        out = {'m-i00-tv2-mj4-standard': {'split': 'val', 'show': True}, 'm-i00-tv2-mj4-privileged': {'split': 'val', 'show': True},
               'm-i00-standard': {'split': 'val', 'hidden': True}}
        modes = {'standard': {'ready': True, 'oracle': True, 'oracle_tier': 'carry', 'dir': 'm-i00-standard'},
                 'privileged': {'ready': True, 'oracle': False, 'oracle_tier': None, 'dir': 'm-i00-privileged'}}
        doc = {'summary': {'registry': 'abc', 'content_sha256': 'X'},
               'tasks': {'val|mw|m-i00': {'modes': modes, 'task_ready': True, 'oracle_ready': False}}}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d, 'all.json')
            p.write_text(json.dumps(doc))
            r = self.g.trainval_readiness(str(p), {'content_sha256': 'X'}, reg, out, 'val')
            self.assertEqual(r['mode_dirs'], {'m-i00-tv2-mj4-standard': 'val|mw|m-i00', 'm-i00-tv2-mj4-privileged': 'val|mw|m-i00'})
            self.assertTrue(r['tasks']['val|mw|m-i00']['task_ready'])
            self.assertEqual(r['tasks']['val|mw|m-i00']['modes']['standard']['tier'], 'carried')   # lead 12-16: public tier word
            self.assertIsNone(r['tasks']['val|mw|m-i00']['modes']['privileged']['tier'])
            modes['standard']['oracle_tier'] = 'guess'
            p.write_text(json.dumps(doc))
            with self.assertRaises(SystemExit):                      # an unknown tier on an oracle-ready mode stops it
                self.g.trainval_readiness(str(p), {'content_sha256': 'X'}, reg, out, 'val')
            modes['standard']['oracle_tier'] = 'carry'
            p.write_text(json.dumps(doc))
            with self.assertRaises(SystemExit):                      # another registry
                self.g.trainval_readiness(str(p), {'content_sha256': 'Y'}, reg, out, 'val')
            doc['tasks'] = {}
            p.write_text(json.dumps(doc))
            with self.assertRaises(SystemExit):                      # a listed row without a label
                self.g.trainval_readiness(str(p), {'content_sha256': 'X'}, reg, out, 'val')

    def test_pause_exception_is_scoped(self):
        self.assertFalse(self.g.paused({'benchmark': 'dexhand', 'split': 'test'}))    # lead 12-16: test dexhand (Luna MJ4 forms)
        self.assertTrue(self.g.paused({'benchmark': 'dexhand', 'split': 'train'}))
        self.assertTrue(self.g.paused({'benchmark': 'dexhand', 'split': 'val'}))
        self.assertFalse(self.g.paused({'benchmark': 'robocasa', 'split': 'train'}))

    def test_registry_run_forms(self):
        reg = {
            'a-i00-standard': {'split': 'test'}, 'a-i00-privileged': {'split': 'test'}, 'b-i00-standard': {'split': 'test'},
            'a-i00-newton-standard': {'split': 'test', 'core_form': True, 'core_of': 'a-i00',
                                      'provenance': {'migration': {'service': 'S2 Newton 1.9 + MuJoCo-Warp 4.1'}}},
            'a-i00-mj4-standard': {'split': 'test', 'core_form': True, 'core_of': 'a-i00',
                                   'provenance': {'migration': {'service': 'S1 MuJoCo 4.0.1', 'oracle': {'reward': 1}}}},
            'a-i00-newton-privileged': {'split': 'test', 'core_form': True, 'core_of': 'a-i00',
                                        'provenance': {'migration': {'service': 'S2 Newton 1.9'}, 'run_form_hold': 'decision 86'}},
            'b-i00-mj4-standard': {'split': 'test', 'core_form': True, 'variant_of': 'b-i00-standard',
                                   'provenance': {'migration': {'service': 'S1 MuJoCo 4.0.1'}, 'stale': 'x'}},
        }
        rf = self.g.registry_run_forms(reg)
        self.assertEqual(rf, {'a-i00-standard': 'a-i00-mj4-standard',          # the form with its own oracle first
                              'a-i00-privileged': 'a-i00-newton-privileged'})  # run_form_hold still counts; stale does not
        self.assertEqual(self.g.migrated_service(reg['a-i00-newton-privileged']), 'S2 newton')
        self.assertEqual(self.g.migrated_service(reg['a-i00-mj4-standard']), 'S1 mj4')
        self.assertIsNone(self.g.migrated_service({'provenance': {'migration': {'service': 'S4 SAPIEN 3.0.3'}}}))

    def test_scrub_host_paths(self):
        import build_data
        u = '/data/projects/someone'                         # any host data dir two levels under /data
        s = build_data.scrub(f'File "{u}/x/y.py" cwd={u} PYTHONPATH={u}.v2:/opt end {u}.')
        self.assertNotIn('someone', s)
        self.assertIn('<path>/x/y.py', s)
        self.assertTrue(s.endswith('end <path>.'))
        j = build_data.scrub(json.dumps({'log': f'warning\n{u}/env/lib/x.py\n'}))   # scrub runs on the JSON text
        self.assertNotIn('someone', j)
        self.assertIn('\\n<path>/env/lib/x.py', j)
        self.assertEqual(build_data.scrub('/data/a.b/c.d/e'), '<path>/e')
        for keep in ('/opt/pkg/data/assets/mesh.obj', '~/data/a/b', 'repo/data/scenes/room.usd', 'https://host/data/v1/file.json'):
            self.assertEqual(build_data.scrub(keep), keep)   # only absolute /data/... paths

    def test_needs_rtx_follows_the_media_service(self):
        import public_filter as pf
        t = {'subset': 'test_core_other', 'simulator': 'Newton 1.9 + MuJoCo-Warp 4.1', 'media': {'kind': 'nop-preview'}}
        self.assertTrue(pf.needs_rtx(dict(t, runs_as='S3 isaac51')))     # S3 media kept on a card labelled Newton
        self.assertFalse(pf.needs_rtx(dict(t, runs_as='S2 newton')))
        self.assertFalse(pf.needs_rtx(dict(t, runs_as='S3 isaac51', media=None)))


if __name__ == '__main__':
    unittest.main()
