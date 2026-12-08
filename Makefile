# EFE-RL splits: a static site (GitHub Pages from main, no build step on the server). `make help` lists the targets.
ROOT     ?= $(abspath $(CURDIR)/..)
REGISTRY ?= $(ROOT)/sirua/eval/efe/splits/registry.json
EFE      ?= $(ROOT)/embodied-first-exam
RSI      ?= /tmp/efe_rsi_ref
EFE_SITE ?= /tmp/efe_site_ref
CACHE    ?= $(HOME)/.cache/efe-rl-site
LIMIT    ?= 0
DEMOS    ?= 0          # 1: also use the EFE official demos (HF MLL-Lab/embodied-exam-data) as a video source
JOBS     ?= 2
PORT     ?= 8871
PY       ?= nice -n 10 python3 -I

.DEFAULT_GOAL := help
.PHONY: help refs index data media serve size public

help: ## List the targets
	@grep -hE '^[a-z-]+:.*?## ' $(MAKEFILE_LIST) | awk -F':.*?## ' '{printf "  %-7s %s\n", $$1, $$2}'

refs: ## Shallow read-only clones of the EFE site (official demos) and efe-rsi (suite lists) into /tmp
	test -d $(EFE_SITE) || git clone -q --depth 1 https://github.com/Embodied-First-Exam/embodied-first-exam.github.io.git $(EFE_SITE)
	test -d $(RSI) || (git clone -q --depth 1 --filter=blob:none --sparse https://github.com/JamesKrW/efe-rsi.git $(RSI) && git -C $(RSI) sparse-checkout set suites splits)

index: ## Index the existing oracle / no-op / (train-only) model runs into $(CACHE)/runs_index.json
	$(PY) scripts/index_runs.py --registry $(REGISTRY) \
	  --roots $(ROOT)/efe_ports $(ROOT)/efe_train $(ROOT)/efe_train_work $(ROOT)/efe_train_ports_work $(ROOT)/taskbuilder_data \
	          $(ROOT)/efe_variants $(ROOT)/robo_rsi $(ROOT)/efe_baseline/smoke $(ROOT)/efe_baseline/v2_validation $(CACHE)/gen/harbor \
	  --model-roots $(ROOT)/efe_runs $(ROOT)/efe_baseline --port-roots $(ROOT)/efe_ports --gen-roots $(CACHE)/gen/tb --out $(CACHE)/runs_index.json

data: ## Write data/ (LIMIT=10: the prototype) and build/media_plan.json
	rm -rf data/detail
	$(PY) scripts/build_data.py --registry $(REGISTRY) --efe $(EFE) --suites $(RSI)/suites $(ROOT)/sirua/eval/efe/splits $(ROOT)/efe_train/suites \
	  --runs $(CACHE)/runs_index.json --efe-site $(EFE_SITE) --train-rollouts --limit $(LIMIT) $(if $(filter 1,$(DEMOS)),--efe-demos,) --out .

media: ## Make the web videos and posters the plan names (ffmpeg under nice, JOBS<=2)
	$(PY) scripts/media.py --jobs $(JOBS) --cache $(CACHE)/src

serve: ## Preview at http://127.0.0.1:$(PORT)/
	python3 -m http.server $(PORT) --bind 127.0.0.1

size: ## What git would carry: count and size of media/ and data/
	@du -sh --apparent-size media data 2>/dev/null; find media -type f | wc -l

public: ## Make the built site public-safe in place: drop RT-core tasks and model rollouts (run after data + media)
	$(PY) scripts/public_filter.py --root .
