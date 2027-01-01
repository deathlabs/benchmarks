.DEFAULT_GOAL := help

DATASET   ?= review-dockerfiles
# Empty TASK means every task in the dataset.
TASK      ?=
TASK_VERSION ?=
HARNESS   ?= codex
# Must match the version pinned in the task Dockerfiles.
HARNESS_VERSION ?= 0.180.0
MODEL     ?= openai/gpt-6-luna
K         ?= 3
MIN_K     ?= 10
N         ?= 4

# SKILL_REF = released tag to fetch. SKILL = local folder you are editing.
SKILL_REPO ?= https://github.com/cyberphor/skills.git
SKILL_REF  ?=
SKILL      ?=
# With SKILL_REF, empty loads the whole pack; a name such as dockerfiles loads one skill.
SKILL_NAME ?=

PYTHON      = uv run --project results python
SKILL_CACHE = .cache/skills/$(SKILL_REF)
SKILL_PATH  = $(or $(SKILL),$(if $(SKILL_REF),$(SKILL_CACHE)$(if $(SKILL_NAME),/$(SKILL_NAME))))
LABEL       = $(if $(SKILL),skills-local,$(if $(SKILL_REF),skills-$(SKILL_REF)$(if $(SKILL_NAME),-$(SKILL_NAME)),no-skills))
STAMP      := $(shell date +%Y%m%d-%H%M%S)
JOB         = $(STAMP)_$(DATASET)_$(or $(TASK),all)_$(LABEL)
TASK_ARG    = $(if $(TASK),--task "$(TASK)")

.PHONY: help init-dataset add-task build check-dataset validate fetch-skills eval view export-results release release-task
.SILENT:

help:
	printf '  %-54s    %s\n' \
		'make build [DATASET=x] [TASK=x]' 'build pinned task images' \
		'make check-dataset [DATASET=x] [TASK=x]' 'check manifest and task pins' \
		'make validate [DATASET=x] [TASK=x]' 'oracle and nop checks' \
		'make eval [DATASET=x] [TASK=x]' 'baseline, no skills' \
		'make eval SKILL=path' 'local skills you are editing' \
		'make eval SKILL_REF=0.1.15 SKILL_NAME=dockerfiles K=10' 'evaluate a released skill' \
		'make init-dataset DATASET=x VERSION=0.1.0' 'create a Harbor dataset manifest' \
		'make add-task DATASET=x TASK=x TASK_VERSION=1.0.0' 'pin a task snapshot in a dataset' \
		'make release-task TASK=x TASK_VERSION=1.0.0' 'release an immutable task snapshot' \
		'make release DATASET=x VERSION=0.1.0' 'release a dataset' \
		'make view' 'open Harbor results' \
		'make export-results' 'export clean evaluation runs'

# Runs before validation and evaluation so Harbor only sees manifest-pinned snapshots.
check-dataset:
	$(PYTHON) scripts/datasets.py check --dataset "$(DATASET)" $(TASK_ARG)

init-dataset:
	test -n "$(VERSION)" || { echo "[x] Set VERSION, for example VERSION=0.1.0"; exit 1; }
	$(PYTHON) scripts/datasets.py init --dataset "$(DATASET)" --version "$(VERSION)"

add-task:
	test -n "$(TASK)" || { echo "[x] Set TASK"; exit 1; }
	test -n "$(TASK_VERSION)" || { echo "[x] Set TASK_VERSION"; exit 1; }
	$(PYTHON) scripts/datasets.py add-task --dataset "$(DATASET)" --task "$(TASK)" --version "$(TASK_VERSION)"

build:
	$(PYTHON) scripts/datasets.py build --dataset "$(DATASET)" $(TASK_ARG)

validate: build
	set -e; \
	stage=$$($(PYTHON) scripts/datasets.py stage --dataset "$(DATASET)" $(TASK_ARG)); \
	harbor run --job-name "$(STAMP)_$(DATASET)_$(or $(TASK),all)_oracle" -p "$$stage" -a oracle -k 1; \
	harbor run --job-name "$(STAMP)_$(DATASET)_$(or $(TASK),all)_nop" -p "$$stage" -a nop -k 1

fetch-skills:
	if [ -z "$(SKILL)" ] && [ -n "$(SKILL_REF)" ] && [ ! -d "$(SKILL_CACHE)" ]; then \
		git -c advice.detachedHead=false clone -q --depth 1 --branch "$(SKILL_REF)" "$(SKILL_REPO)" "$(SKILL_CACHE)"; \
	fi

eval: build fetch-skills
	set -e; \
	if [ -n "$(SKILL_PATH)" ]; then \
		test -d "$(SKILL_PATH)" || { echo "[x] No such skill folder: $(SKILL_PATH)"; exit 1; }; \
		ls "$(SKILL_PATH)"/SKILL.md "$(SKILL_PATH)"/*/SKILL.md 2>/dev/null | grep -q . \
			|| { echo "[x] No SKILL.md in $(SKILL_PATH) or its subfolders"; exit 1; }; \
		commit=$$(git -C "$(SKILL_PATH)" describe --always --dirty 2>/dev/null || echo unknown); \
	else commit=none; fi; \
	stage=$$($(PYTHON) scripts/datasets.py stage --dataset "$(DATASET)" $(TASK_ARG)); \
	harbor run --job-name "$(JOB)" -p "$$stage" \
		-a "$(HARNESS)" -m "$(MODEL)" --ak skip_install=true \
		--artifact /app/findings.txt \
		--ak config=harnesses/codex.toml \
		-k "$(K)" -n "$(N)" $(if $(SKILL_PATH),--skill "$(SKILL_PATH)"); \
	metadata=$$($(PYTHON) scripts/datasets.py metadata --dataset "$(DATASET)" $(TASK_ARG)); \
	{ printf '%s\n' "$$metadata"; printf '%s\n' "SKILL_ID=$(or $(SKILL_REF),local-$$commit)$(if $(SKILL_NAME),-$(SKILL_NAME))" "SKILL_COMMIT=$$commit" \
		"HARNESS=$(HARNESS)" "HARNESS_VERSION=$(HARNESS_VERSION)" "MODEL=$(MODEL)"; } > "jobs/$(JOB)/make.env"; \
	echo "[+] jobs/$(JOB)"

view:
	harbor view ./jobs

export-results:
	PYTHONPATH=results uv run --project results python -c 'from etl import export_all; export_all(min_trials=$(MIN_K))'

release-task:
	test -n "$(TASK)" || { echo "[x] Set TASK"; exit 1; }
	test -n "$(TASK_VERSION)" || { echo "[x] Set TASK_VERSION"; exit 1; }
	$(PYTHON) scripts/datasets.py release-task --task "$(TASK)" --version "$(TASK_VERSION)"

release:
	test -n "$(VERSION)" || { echo "[x] Set VERSION, for example VERSION=0.4.0"; exit 1; }
	$(PYTHON) scripts/datasets.py release-dataset --dataset "$(DATASET)" --version "$(VERSION)"
