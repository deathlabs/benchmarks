.DEFAULT_GOAL := help

BENCHMARK  ?= review-dockerfiles
# Empty TASK means every task in the benchmark
TASK       ?=
HARNESS    ?= codex
# Must match the version pinned in the task Dockerfiles
HARNESS_VERSION ?= 0.180.0
MODEL      ?= openai/gpt-6-luna
K          ?= 3
N          ?= 4

# SKILL_REF = released tag to fetch. SKILL = local folder you are editing.
SKILL_REPO ?= https://github.com/cyberphor/skills.git
SKILL_REF  ?=
SKILL      ?=
# With SKILL_REF, empty loads the whole pack; a name such as dockerfiles loads one skill
SKILL_NAME ?=

BENCH_DIR   = benchmarks/$(BENCHMARK)
TARGET      = $(BENCH_DIR)$(if $(TASK),/$(TASK))
SKILL_CACHE = .cache/skills/$(SKILL_REF)
SKILL_PATH  = $(or $(SKILL),$(if $(SKILL_REF),$(SKILL_CACHE)$(if $(SKILL_NAME),/$(SKILL_NAME))))
LABEL       = $(if $(SKILL),skills-local,$(if $(SKILL_REF),skills-$(SKILL_REF)$(if $(SKILL_NAME),-$(SKILL_NAME)),no-skills))
STAMP      := $(shell date +%Y%m%d-%H%M%S)
JOB         = $(STAMP)_$(BENCHMARK)_$(or $(TASK),all)_$(LABEL)

.PHONY: help build validate fetch-skills eval view export-results release
.SILENT:

help:
	echo "make build [TASK=x]                     build images named in task.toml"
	echo "make validate [TASK=x]                  oracle and nop checks"
	echo "make eval [TASK=x]                      baseline, no skills"
	echo "make eval SKILL=path                    local skills you are editing"
	echo "make eval SKILL_REF=0.1.14 K=10         released skills"
	echo "make view                               open Harbor results"
	echo "make export-results TASK=x BASE=jobs/a CAND=jobs/b"
	echo "make release VERSION=0.2.0              tag the benchmark"

# Runs before validate and eval, so an edited target is never tested stale
build:
	set -e; seen=" "; \
	for dir in $(BENCH_DIR)/$(or $(TASK),*)/; do \
		image=$$(sed -n 's/^docker_image *= *"\(.*\)".*/\1/p' "$$dir/task.toml"); \
		[ -n "$$image" ] || continue; \
		case "$$seen" in *" $$image "*) echo "[x] Two tasks share the image $$image"; exit 1;; esac; \
		seen="$$seen$$image "; \
		docker build -q -t "$$image" "$${dir}environment"; \
	done

validate: build
	harbor run --job-name "$(STAMP)_$(BENCHMARK)_oracle" -p "$(TARGET)" -a oracle -k 1
	harbor run --job-name "$(STAMP)_$(BENCHMARK)_nop" -p "$(TARGET)" -a nop -k 1

fetch-skills:
	if [ -z "$(SKILL)" ] && [ -n "$(SKILL_REF)" ] && [ ! -d "$(SKILL_CACHE)" ]; then \
		git -c advice.detachedHead=false clone -q --depth 1 --branch "$(SKILL_REF)" "$(SKILL_REPO)" "$(SKILL_CACHE)"; \
	fi

eval: build fetch-skills
	set -e; \
	rev=$$(git rev-parse --short "HEAD:$(BENCH_DIR)"); \
	if [ -n "$$(git status --porcelain -- "$(BENCH_DIR)")" ]; then rev=$$rev-dirty; fi; \
	commit=none; \
	if [ -n "$(SKILL_PATH)" ]; then \
		test -d "$(SKILL_PATH)" || { echo "[x] No such skill folder: $(SKILL_PATH)"; exit 1; }; \
		ls "$(SKILL_PATH)"/SKILL.md "$(SKILL_PATH)"/*/SKILL.md 2>/dev/null | grep -q . \
			|| { echo "[x] No SKILL.md in $(SKILL_PATH) or its subfolders"; exit 1; }; \
		commit=$$(git -C "$(SKILL_PATH)" describe --always --dirty 2>/dev/null || echo unknown); \
	fi; \
	harbor run --job-name "$(JOB)" -p "$(TARGET)" \
		-a "$(HARNESS)" -m "$(MODEL)" --ak skip_install=true \
		-k "$(K)" -n "$(N)" $(if $(SKILL_PATH),--skill "$(SKILL_PATH)"); \
	printf '%s\n' "BENCH_REV=$$rev" "SKILL_ID=$(or $(SKILL_REF),local-$$commit)$(if $(SKILL_NAME),-$(SKILL_NAME))" "SKILL_COMMIT=$$commit" \
		"HARNESS=$(HARNESS)" "HARNESS_VERSION=$(HARNESS_VERSION)" "MODEL=$(MODEL)" \
		> "jobs/$(JOB)/make.env"; \
	echo "[+] jobs/$(JOB)"

view:
	harbor view ./jobs

export-results:
	test -n "$(TASK)" -a -n "$(BASE)" -a -n "$(CAND)" || { echo "[x] Set TASK, BASE and CAND"; exit 1; }
	set -e; \
	. "./$(BASE)/make.env"; base="$$BENCH_REV $$HARNESS $$HARNESS_VERSION $$MODEL"; \
	. "./$(CAND)/make.env"; \
	test "$$base" = "$$BENCH_REV $$HARNESS $$HARNESS_VERSION $$MODEL" \
		|| { echo "[x] Runs differ in benchmark, harness or model"; exit 1; }; \
	export BENCH_REV SKILL_ID HARNESS HARNESS_VERSION MODEL; \
	PYTHONPATH=results uv run --project results python -c 'import os; from etl import export; e = os.environ; provider, model = e["MODEL"].split("/", 1); export(baseline_job_dir="$(BASE)", skills_job_dir="$(CAND)", output_dir="results/$(BENCHMARK)/$(notdir $(CAND))/$(TASK)", benchmark="$(BENCHMARK)", benchmark_version=e["BENCH_REV"], task="$(TASK)", harness=e["HARNESS"], harness_version=e["HARNESS_VERSION"], model_provider=provider, model=model, skills_version=e["SKILL_ID"])'

release:
	test -n "$(VERSION)" || { echo "[x] Set VERSION, for example VERSION=0.2.0"; exit 1; }
	test -z "$$(git status --porcelain -- "$(BENCH_DIR)")" || { echo "[x] Commit benchmark changes first"; exit 1; }
	git tag -a "$(BENCHMARK)-$(VERSION)" -m "$(BENCHMARK) $(VERSION)"