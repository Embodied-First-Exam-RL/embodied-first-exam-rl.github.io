# Gemini 4 Neon review: embodied-first-exam-rl.github.io main...public-v1
_2026-12-08T08:31:28Z_

## chunk000.diff
Local worker unavailable; restarting the managed node service (waiting up to 30 seconds).
### High

1. **Denylist-based sanitization can leak model rollouts and RTX tasks** — `scripts/public_filter.py:20-33, 54-69`
   - `MODEL_AGENTS = {'claude-code'}` and `origin.startswith('model-run')` form a narrow denylist; any other model agent name, case variant, or origin format will silently survive onto the public site. Likewise, `needs_rtx` matches `simulator` strictly against `RTX_SIMS` (exact, case-sensitive), so versioned/renamed RTX simulators (e.g. `robodojo-v2`, `isaac-sim`) slip through.
   - Task-level (`t['media']`, `t['rollout']` checking `kind == 'model' or model`) and detail-level (`d['run']`, `d['rollout_run']` checking `is_model`) predicates are decoupled: if a rollout's detail log is flagged as a model run but `t['rollout']` lacks `kind`/`model` (or vice versa), the video or log leaks.
   - **Fix:** Fail closed using explicit **allowlists** matching the stated policy (keep only known non-model run kinds/agents like `{'oracle', 'probe', 'noop'}` and known non-RTX simulators/patterns; assert or fail on unknown values). Couple task and detail stripping so dropping `d['rollout_run']` also clears `t['rollout']` (and vice versa) and inspect `d` for any embedded rollout/media fields.

2. **`site.json` retains stale counts/metadata for dropped tasks** — `scripts/public_filter.py:90-97`
   - Only bench keys in `site['benches']` (and only if it is a `dict`) with zero remaining tasks are removed. Any per-split totals, per-bench task counts, subset lists (e.g. `test_rtx`), or rollout aggregates inside `site.json` remain stale and can still reference dropped RTX tasks or model rollouts.
   - **Fix:** Recompute split/bench/subset counts and aggregate stats in `site.json` directly from the filtered `tasks-{train,dev,test}.json` records (and reuse `present` collected in the first loop instead of re-reading all three JSON files).

### Medium

3. **CWD-dependent default path and empty-env edge case** — `scripts/gen/tb_runs.py:29`
   - `os.path.join(os.environ.get('ROOT', '..'), 'assets/menagerie_tbimg')` breaks when `tb_runs.py` is invoked from any working directory other than the repo root (unlike `Makefile` and `harbor_oracle.sh`, which anchor to the repo/script location), and if `ROOT=""` is exported it resolves to `assets/menagerie_tbimg`.
   - **Fix:** Anchor the fallback to the script location:
     `root = os.environ.get('ROOT') or os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..'))`

4. **Fragile `media.json` / `kept_media` path matching can wipe all media** — `scripts/public_filter.py:70-85`
   - `kept_media` stores raw strings from `video`/`poster`, which are compared directly against `str(f.relative_to(root))` and `media.json` keys. Any leading `./` or `/`, query string, or different key scheme in `media.json` will cause every file in `media/` to be unlinked and `media.json` emptied.
   - **Fix:** Normalize paths (e.g. `PurePosixPath(v.lstrip('/'))`), verify `kept_media` entries exist before deleting unreferenced files, and assert that `media.json` keys match the expected path format (fail loudly if `media` was non-empty and `kept_media` is non-empty yet intersection is empty).

5. **Unreferenced detail `.json.gz` files and unvalidated `detail` paths** — `scripts/public_filter.py:48-53`
   - Only detail files referenced by dropped RTX tasks are unlinked; stale/orphan files in the detail directory are left behind on disk. Also, `root / t['detail']` will resolve outside `root` if `t['detail']` is absolute or contains `..` before calling `unlink()`.
   - **Fix:** Resolve `det = (root / t['detail']).resolve()` and assert `det.is_relative_to(root.resolve())` before reading/unlinking; track `kept_details` and prune unreferenced detail files in the detail directory just like `media/`.

6. **Missing tests for public-release filter** — `scripts/public_filter.py`
   - Because this script is a public-release safety gate that mutates build outputs in place, it needs unit tests covering: RTX dropping (`test_rtx`, `RTX_SIMS`, `NON_RTX_SUBSETS` overrides), model rollout stripping across both task JSON and gzipped detail JSON, `has_log` updates, media + `media.json` + `site.json` pruning, and idempotency across repeated runs.

### Low

7. **Leaked file handle on gzip read** — `scripts/public_filter.py:60`
   - `gzip.open(det, 'rt').read()` does not close the handle deterministically.
   - **Fix:** Use `with gzip.open(det, 'rt') as f: d = json.load(f)`.

8. **Empty directory cleanup only checks top-level `media/*`** — `scripts/public_filter.py:86-88`
   - `(root / 'media').glob('*')` misses nested empty subdirectories (e.g. `media/bench/task/`), leaving both child and parent directories behind.
   - **Fix:** Iterate `sorted((root / 'media').rglob('*'), key=lambda p: len(p.parts), reverse=True)`.

9. **Accounting and defensive minor issues** — `scripts/public_filter.py:26, 62-69`, `Makefile:44`
   - `t['subset'].split(':')[0]` raises `KeyError`/`AttributeError` if `subset` is missing/null (`(t.get('subset') or '').split(':')[0]`).
   - `dropped_model` does not count model logs stripped from `d['run']`/`d['rollout_run']` when task-level `media`/`rollout` wasn't flagged.
   - Ensure `public` is declared in `.PHONY` in `Makefile` so a `public/` directory never shadows the target.

