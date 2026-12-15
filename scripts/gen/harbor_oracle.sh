#!/usr/bin/env bash
# Oracle runs of EFE-format tasks for the site, on d16: Harbor + the EFE d16 podman environment (efe-rl, formerly sirua
# taskbuilder.calibrate, agent `oracle` = solution/solve.sh), one task per line of LIST (absolute task dirs), in batches of
# BATCH at CONC at a time, under nice. Trials land in OUT/<task>/oracle-r1/<trial>/ (scripts/index_runs.py --roots OUT).
# A task with a finished trial is skipped (calibrate.run_one), so the script can be re-run after an interruption.
# The d16 env passes no GPU: a task that needs one fails (void) and is left out.
#   scripts/gen/harbor_oracle.sh LIST [OUT] [CONC] [BATCH]
set -u
LIST=$1; OUT=${2:-$HOME/.cache/efe-rl-site/gen/harbor}; CONC=${3:-3}; BATCH=${4:-12}
ROOT=${ROOT:-$(cd "$(dirname "$0")/../../.." && pwd)}
mkdir -p "$OUT"
cd "$ROOT/sirua" || exit 1
mapfile -t TASKS < <(grep -v '^\s*$' "$LIST")
for ((i = 0; i < ${#TASKS[@]}; i += BATCH)); do
  echo "[$(date +%T)] batch $((i / BATCH + 1)): tasks $((i + 1))-$((i + BATCH < ${#TASKS[@]} ? i + BATCH : ${#TASKS[@]})) of ${#TASKS[@]}"
  LP_NUM_THREADS=2 OMP_NUM_THREADS=2 nice -n 19 "$ROOT/envs/efe/bin/python" -m taskbuilder.calibrate "${TASKS[@]:i:BATCH}" \
    --agent oracle --concurrency "$CONC" --out "$OUT" --job-timeout 3600
done
echo "[$(date +%T)] done"
