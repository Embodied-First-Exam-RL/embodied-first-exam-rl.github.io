# EFE-RL splits: a static site (GitHub Pages from main, no build step on the server). `make help` lists the targets.
ROOT     ?= $(abspath $(CURDIR)/..)
EFE_RL   ?= $(ROOT)/efe-rl
# SPLITS_DIR: registry.json, pools/, h100_verified.txt (a read-only snapshot of efe-rl main also works)
SPLITS_DIR ?= $(EFE_RL)/eval/efe/splits
REGISTRY ?= $(SPLITS_DIR)/registry.json
# DATA_REPO: the task dirs, tasks/<split>/<benchmark>/<task>/ (EFE verbatim tasks: $(EFE)/tasks)
DATA_REPO ?= $(ROOT)/efe-rl-data
# port dirs under efe-rl/data/ports whose trials are indexed; ports still in validation (LIBERO-Pro / -Plus in libero_std)
# are not listed and their runs are skipped (SKIP_RUNS) until they register
PORT_DIRS ?= _harbor cpu_variants embodiedswe maniguard robolab yamlab render_variants b1k_newton b1k_newton_noncore \
             behavior_newton new_suite val_newsuites tv_fix sim_unify_mj4 robodojo/validation
SKIP_RUNS ?= 'pnfw2*' 'pnfw3*' 'pnfw4*' 'w2*' 'w4*'   # w3* (RoboDojo-ext) registered 12-14
# MODEL_ROOTS: efe_runs / baseline model-eval trees, for train model rollouts only (the gated public build shows none)
MODEL_ROOTS ?=
# HARBOR_PY: a python with harbor (the decision-55a re-hash in scripts/gate.py)
HARBOR_PY ?= $(EFE_RL)/data/envs/efe/bin/python
# EFE_RL_CODE: an efe-rl checkout at main with efe_rl/trial_digests.py (decision 56 shared helper), read-only
EFE_RL_CODE ?= $(ROOT)/data/worktrees/efe-rl-site-p2
# CORE_SET: EFE docs/core_set.toml (decision 60: test = EFE core only), the copy at EFE main d069b7e1cf (481 bases);
# a missing file stops the gate (never silently off)
CORE_SET ?= $(ROOT)/data/site_build/snap/core_set_d069b7e1cf.toml
# LIVE_DATA: data/ of the site as last pushed (the publish worktree): stale / paused tasks already live stay (decision 63)
LIVE_DATA ?= $(ROOT)/data/worktrees/efe_rl_site_publish/data
# NOP_PENDING_OK=1: publish tasks whose nop check is still pending, flagged (decision 66, the 12-14 delivery)
NOP_PENDING_OK ?= 1
# CARRY_OVER=1 (decision 64a): trials of the previous content count for carry-over re-bases / lp_threads_only re-syncs,
# old bytes re-hashed (MJ4 archive / EFE export) and a machine diff whitelist passed
CARRY_OVER ?= 1
# SHOW_ALL=1 (decision 67): list every pool task and every core test task; videos only from service trials, badges otherwise
SHOW_ALL ?= 1
ANSWER_HIDING ?= $(ROOT)/data/task_quality_2026-12-12/answer_hiding/answer_leak_tasks.json
CARRY_ARCHIVE ?= $(ROOT)/data/mj4_migration/archive_old_variants
REBASE_CHECK ?= $(ROOT)/data/worktrees/efe-rl-rebase-check/eval/efe/ports/sim_unify/mj4/efe_rebase.py
# REBASE_LOG (lead 12-16): the MJ4 migration's efe_rebase.jsonl; a carry-over with no archived old dir is rebuilt from it
# (the registered dir minus the recorded added lines, accepted only if it hashes to the old digest)
REBASE_LOG ?= $(ROOT)/data/sprint/evidence/mj4_records/efe_rebase.jsonl
EFE_OLD_REPO ?= $(abspath $(ROOT)/../efe_all/embodied-first-exam)
EFE      ?= $(ROOT)/embodied-first-exam
# CACHE: outside the repo and off the shared /tmp
CACHE    ?= $(ROOT)/data/site_build/cache
RSI      ?= $(CACHE)/efe_rsi_ref
EFE_SITE ?= $(CACHE)/efe_site_ref
LIMIT    ?= 0
GATED    ?= 1
GATE     ?= $(CACHE)/gate.json
# PER_TASK (decision 87b): the registrar's numbers.py --per-task JSON; the gate uses it only if it was made from this registry
PER_TASK ?=
# PER_TASK_ALL (owner 12-16): numbers_all.py --publish JSON for this registry; the train / dev task labels come from it
PER_TASK_ALL ?=
DEMOS    ?= 1          # 1: use the EFE official demos (HF MLL-Lab/embodied-exam-data) as a fallback video source (labelled "EFE demo")
EFE_POOL ?= $(CACHE)/efe_pool.json   # optional, outside the repo: EFE-pool videos per task (oracle runs; Opus 5.5 rollouts)
OPUS_RUNS ?= $(CACHE)/opus_runs.json # optional, outside the repo: {"approved": true, "runs": [...]}; absent / not approved = no Opus rollout public
JOBS     ?= 2
PORT     ?= 8871
PY       ?= nice -n 10 python3 -I
# the gate imports the shared efe-rl digest helper (efe_rl/trial_digests.py, harness_rewrite.py needs PyYAML): run it
# with the efe-rl project env, not the bare system python (release 38: a missing yaml failed every recipe recompute closed)
GATE_PY  ?= nice -n 10 $(HARBOR_PY) -I

.DEFAULT_GOAL := help
.PHONY: help refs index gate data release media serve size public covers hf-stage hf-upload pages

help: ## List the targets
	@grep -hE '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-7s %s\n", $$1, $$2}'

refs: ## Shallow read-only clones of the EFE site (official demos) and efe-rsi (suite lists) into $(CACHE)
	test -d $(EFE_SITE) || git clone -q --depth 1 https://github.com/Embodied-First-Exam/embodied-first-exam.github.io.git $(EFE_SITE)
	test -d $(RSI) || (git clone -q --depth 1 --filter=blob:none --sparse https://github.com/JamesKrW/efe-rsi.git $(RSI) && git -C $(RSI) sparse-checkout set suites splits)

index: ## Index the existing oracle / no-op / (train-only) model runs into $(CACHE)/runs_index.json
	$(PY) scripts/index_runs.py --registry $(REGISTRY) \
	  --roots $(addprefix $(EFE_RL)/data/ports/,$(PORT_DIRS)) $(EFE_RL)/data/train $(EFE_RL)/data/train_work $(EFE_RL)/data/variants \
	          $(ROOT)/data/legacy/efe_train_work $(ROOT)/data/external/robo_rsi $(EFE_RL)/exps/baseline/smoke $(EFE_RL)/exps/baseline/v2_validation \
	          $(CACHE)/gen/harbor $(wildcard $(EFE_RL)/exps/runs/site_oracle_*/jobs) \
	  --eval-runs $(EFE_RL)/exps/runs --skip-runs $(SKIP_RUNS) \
	  --model-roots $(MODEL_ROOTS) --port-roots $(EFE_RL)/data/ports --gen-roots $(CACHE)/gen/tb \
	  $(if $(wildcard $(PROBE_ROOTS)),--probe-roots $(PROBE_ROOTS),) \
	  $(if $(wildcard $(BASE_RUNS)),--base-runs $(BASE_RUNS),) --out $(CACHE)/runs_index.json

gate: ## The publishing gate (owner decision 53): $(CACHE)/gate.json, with every held task's reason
	$(GATE_PY) scripts/gate.py --splits $(SPLITS_DIR) --runs $(CACHE)/runs_index.json --efe $(EFE) --data $(DATA_REPO) --efe-pool $(EFE_POOL) $(if $(wildcard $(H100)),--h100 $(H100),) --harbor-python $(HARBOR_PY) --work $(CACHE)/gate_work --efe-rl-code $(EFE_RL_CODE) --core-set $(CORE_SET) --efe-rl $(EFE_RL) --live $(LIVE_DATA) $(if $(strip $(PER_TASK)),--per-task $(PER_TASK),) $(if $(strip $(PER_TASK_ALL)),--per-task-all $(PER_TASK_ALL),) $(if $(filter 1,$(NOP_PENDING_OK)),--allow-nop-pending,) $(if $(filter 1,$(SHOW_ALL)),--show-all --answer-hiding $(ANSWER_HIDING),) $(if $(filter 1,$(CARRY_OVER)),--carry-over --carry-archive $(CARRY_ARCHIVE) --rebase-check $(REBASE_CHECK) --rebase-log $(REBASE_LOG) --efe-old-repo $(EFE_OLD_REPO),) --out $(GATE)

data: ## Write data/ and build/media_plan.json: the gated tasks only (GATED=0: every registered task, the old preview)
	rm -rf data/detail
	$(PY) scripts/build_data.py --registry $(REGISTRY) --efe $(EFE) --efe-rl $(EFE_RL) --data $(DATA_REPO) --suites $(DATA_REPO)/suites $(SPLITS_DIR) $(EFE_RL)/data/train/suites \
	  --runs $(CACHE)/runs_index.json --efe-site $(EFE_SITE) --limit $(LIMIT) \
	  $(if $(filter 1,$(GATED)),--gate $(GATE) $(if $(wildcard $(EFE_POOL)),--efe-pool $(EFE_POOL),),--base-rollouts $(if $(filter 1,$(DEMOS)),--efe-demos,) $(if $(wildcard $(EFE_POOL)),--efe-pool $(EFE_POOL) --opus-rollouts,)) --out .

release: ## Re-run the gate and rebuild the public site from it (index, gate, data, media, public); then hf-upload, push
	$(MAKE) index gate data media public

media: ## Make the web videos and posters the plan names (ffmpeg under nice, JOBS<=2)
	$(PY) scripts/media.py --jobs $(JOBS) --cache $(CACHE)/src

serve: ## Preview at http://127.0.0.1:$(PORT)/
	python3 -m http.server $(PORT) --bind 127.0.0.1

size: ## What git would carry: count and size of media/ and data/
	@du -sh --apparent-size media data 2>/dev/null; find media -type f | wc -l

REDACTOR ?= $(EFE_RL)/tools/redact/sirua_redact.py        # the redaction wrapper (tools/redact in efe-rl)
SCAN_PATTERNS ?= $(CACHE)/site_scan_patterns.txt   # the pre-push scan's regex, kept outside the repo
REDACT_PATTERNS ?= $(EFE_RL)/tools/redact/meta_patterns.json
EFE_REDACT ?= /tmp/esi_peek/scripts/efe_redact.py           # EFE's redactor (efe-sync-index), loaded as untrusted code
PROBE_ROOTS ?=   # optional probe hand-off dirs (<task>/artifacts/data/live.mp4), outside the repo
BASE_RUNS ?= $(CACHE)/base_runs.json   # optional, kept outside the repo: approved base-model runs (see scripts/index_runs.py)
H100     ?= $(SPLITS_DIR)/h100_verified.txt   # optional: RTX-only tasks verified on H100 (kept, badged)
HF_REPO  ?= Embodied-First-Exam-RL/efe-rl-site-media
HF_STAGE ?= $(CACHE)/hf_stage
HF_BIN   ?= hf   # the hf CLI on the upload host
UPLOAD_HOST ?=   # the host that uploads (its own HF login); set on the command line
UPLOAD_DIR  ?=   # the staging folder on that host

public: ## Make the built site public-safe in place (no RT-core-only tasks, no model rollouts), then covers, HF staging, page stubs
	$(PY) scripts/public_filter.py --root . $(if $(wildcard $(H100)),--h100-verified $(H100) $(if $(wildcard $(H100:.txt=.json)),--h100-json $(H100:.txt=.json),),) $(if $(wildcard $(BASE_RUNS)),--base-runs $(BASE_RUNS),) $(if $(wildcard $(OPUS_RUNS)),--opus-runs $(OPUS_RUNS),)
	$(PY) scripts/redact_rollouts.py --root . --redactor $(REDACTOR) --efe-redact $(EFE_REDACT) --patterns $(REDACT_PATTERNS) --scan-patterns $(SCAN_PATTERNS) --work $(CACHE)/redact
	$(PY) scripts/covers.py --root .
	$(PY) scripts/hf_media.py --root . --stage $(HF_STAGE) --repo $(HF_REPO)
	$(PY) scripts/pages.py --root .

covers: ## One cover per split and suite from the public media -> media/covers/, data/covers.json (run after public)
	$(PY) scripts/covers.py --root .

hf-stage: ## Stage the public media for the HF dataset (metadata stripped) and write data/hf_media.json
	$(PY) scripts/hf_media.py --root . --stage $(HF_STAGE) --repo $(HF_REPO)

hf-upload: ## Upload the staged media to the public HF dataset from UPLOAD_HOST:UPLOAD_DIR (its own HF login; run the sensitive scan first)
	test -n "$(strip $(UPLOAD_HOST))" && test -n "$(strip $(UPLOAD_DIR))"
	test -f "$(HF_STAGE)/README.md" && test -d "$(HF_STAGE)/site"   # never mirror an empty stage (it would empty the dataset)
	rsync -a --delete --exclude .sources.json "$(HF_STAGE)/" "$(strip $(UPLOAD_HOST)):$(strip $(UPLOAD_DIR))/"
	ssh "$(strip $(UPLOAD_HOST))" 'cd "$(strip $(UPLOAD_DIR))" && $(HF_BIN) upload "$(HF_REPO)" . . --repo-type dataset --delete "site/**"'

pages: ## The per-suite page stubs suite/<split>-<bench>/index.html
	$(PY) scripts/pages.py --root .
