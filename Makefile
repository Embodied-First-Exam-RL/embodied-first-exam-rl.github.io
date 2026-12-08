# EFE-RL splits: a static site (GitHub Pages from main, no build step on the server). `make help` lists the targets.
ROOT     ?= $(abspath $(CURDIR)/..)
REGISTRY ?= $(ROOT)/sirua/eval/efe/splits/registry.json
EFE      ?= $(ROOT)/embodied-first-exam
RSI      ?= /tmp/efe_rsi_ref
EFE_SITE ?= /tmp/efe_site_ref
CACHE    ?= $(HOME)/.cache/efe-rl-site
LIMIT    ?= 0
DEMOS    ?= 1          # 1: use the EFE official demos (HF MLL-Lab/embodied-exam-data) as a fallback video source (labelled "EFE demo")
EFE_POOL ?= $(CACHE)/efe_pool.json   # optional, outside the repo: EFE-pool videos per task (oracle runs; Opus 5.5 rollouts)
OPUS_RUNS ?= $(CACHE)/opus_runs.json # optional, outside the repo: {"approved": true, "runs": [...]}; absent / not approved = no Opus rollout public
JOBS     ?= 2
PORT     ?= 8871
PY       ?= nice -n 10 python3 -I

.DEFAULT_GOAL := help
.PHONY: help refs index data media serve size public covers hf-stage hf-upload pages

help: ## List the targets
	@grep -hE '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-7s %s\n", $$1, $$2}'

refs: ## Shallow read-only clones of the EFE site (official demos) and efe-rsi (suite lists) into /tmp
	test -d $(EFE_SITE) || git clone -q --depth 1 https://github.com/Embodied-First-Exam/embodied-first-exam.github.io.git $(EFE_SITE)
	test -d $(RSI) || (git clone -q --depth 1 --filter=blob:none --sparse https://github.com/JamesKrW/efe-rsi.git $(RSI) && git -C $(RSI) sparse-checkout set suites splits)

index: ## Index the existing oracle / no-op / (train-only) model runs into $(CACHE)/runs_index.json
	$(PY) scripts/index_runs.py --registry $(REGISTRY) \
	  --roots $(ROOT)/efe_ports $(ROOT)/efe_train $(ROOT)/efe_train_work $(ROOT)/efe_train_ports_work $(ROOT)/taskbuilder_data \
	          $(ROOT)/efe_variants $(ROOT)/robo_rsi $(ROOT)/efe_baseline/smoke $(ROOT)/efe_baseline/v2_validation $(CACHE)/gen/harbor \
	          $(wildcard $(ROOT)/efe_runs/site_oracle_*/jobs) \
	  --model-roots $(ROOT)/efe_runs $(ROOT)/efe_baseline --port-roots $(ROOT)/efe_ports --gen-roots $(CACHE)/gen/tb \
	  $(if $(wildcard $(BASE_RUNS)),--base-runs $(BASE_RUNS),) --out $(CACHE)/runs_index.json

data: ## Write data/ (LIMIT=10: the prototype) and build/media_plan.json
	rm -rf data/detail
	$(PY) scripts/build_data.py --registry $(REGISTRY) --efe $(EFE) --suites $(RSI)/suites $(ROOT)/sirua/eval/efe/splits $(ROOT)/efe_train/suites \
	  --runs $(CACHE)/runs_index.json --efe-site $(EFE_SITE) --base-rollouts --limit $(LIMIT) $(if $(filter 1,$(DEMOS)),--efe-demos,) \
	  $(if $(wildcard $(EFE_POOL)),--efe-pool $(EFE_POOL) --opus-rollouts,) --out .

media: ## Make the web videos and posters the plan names (ffmpeg under nice, JOBS<=2)
	$(PY) scripts/media.py --jobs $(JOBS) --cache $(CACHE)/src

serve: ## Preview at http://127.0.0.1:$(PORT)/
	python3 -m http.server $(PORT) --bind 127.0.0.1

size: ## What git would carry: count and size of media/ and data/
	@du -sh --apparent-size media data 2>/dev/null; find media -type f | wc -l

REDACTOR ?= $(ROOT)/sirua/tools/redact/sirua_redact.py        # the sirua redaction wrapper (tools/redact on sirua main)
SCAN_PATTERNS ?= $(CACHE)/site_scan_patterns.txt   # the pre-push scan's regex, kept outside the repo
REDACT_PATTERNS ?= $(ROOT)/sirua/tools/redact/meta_patterns.json
EFE_REDACT ?= /tmp/esi_peek/scripts/efe_redact.py           # EFE's redactor (efe-sync-index), loaded as untrusted code
BASE_RUNS ?= $(CACHE)/base_runs.json   # optional, kept outside the repo: approved base-model runs (see scripts/index_runs.py)
H100     ?= $(ROOT)/sirua/eval/efe/splits/h100_verified.txt   # optional: RTX-only tasks verified on H100 (kept, badged)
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
