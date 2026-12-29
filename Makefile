# ---------------------------------------------------------
# Set default values
# ---------------------------------------------------------

.DEFAULT_GOAL := help

BENCHMARK ?= review-dockerfiles
BENCHMARK_VERSION ?= 0.1.1
TASK ?= runs-as-root
BENCHMARK_VERSION_DIR := benchmarks/$(BENCHMARK)/$(BENCHMARK_VERSION)
TASK_DIR := $(BENCHMARK_VERSION_DIR)/$(TASK)

BENCHMARK_IMAGE ?= harbor-env-dockerfile-review
IMAGE ?= $(BENCHMARK_IMAGE):$(BENCHMARK_VERSION)
HARNESS ?= codex
HARNESS_VERSION ?= 0.180.0
MODEL_PROVIDER ?= openai
MODEL ?= gpt-6-luna
TRIAL_COUNT ?= 10
SKILL_VERSION ?= 0.1.14
SKILL_REPO ?= https://github.com/cyberphor/skills.git
SKILL_DIR := $(TASK_DIR)/skills/$(SKILL_VERSION)
BASELINE_JOB_NAME := $(BENCHMARK)_$(BENCHMARK_VERSION)_$(HARNESS)-$(HARNESS_VERSION)_$(MODEL_PROVIDER)-$(MODEL)_no-skills
SKILLS_JOB_NAME := $(BENCHMARK)_$(BENCHMARK_VERSION)_$(HARNESS)-$(HARNESS_VERSION)_$(MODEL_PROVIDER)-$(MODEL)_skills-$(SKILL_VERSION)
RESULT_DIR := results/$(BENCHMARK)/$(BENCHMARK_VERSION)/$(TASK)/$(HARNESS)-$(HARNESS_VERSION)/$(MODEL_PROVIDER)-$(MODEL)
NEW_VERSION ?=

# ---------------------------------------------------------
# Show available phases
# ---------------------------------------------------------

.PHONY: help
.SILENT: help

help:
	echo "Available targets:"
	printf '  %-24s %s\n' 'build' 'Build the task environment image'
	printf '  %-24s %s\n' 'validate' 'Run oracle and nop checks'
	printf '  %-24s %s\n' 'run-trial-baseline' 'Run trials without a skill'
	printf '  %-24s %s\n' 'clone-skills' 'Clone SKILL_VERSION into its task subdirectory'
	printf '  %-24s %s\n' 'run-trial-with-skills' 'Run trials with the skill repo in TASK_DIR'
	printf '  %-24s %s\n' 'compare' 'Open Harbor results in the jobs directory'
	printf '  %-24s %s\n' 'export-results' 'Export baseline and skills trial data to results/'
	printf '  %-24s %s\n' 'new-benchmark' 'Copy BENCHMARK_VERSION to NEW_VERSION'

# ---------------------------------------------------------
# Build the task environment image
# ---------------------------------------------------------

.PHONY: build
.SILENT: build

build:
	docker build \
		-f "$(TASK_DIR)/environment/Dockerfile" \
		-t "$(IMAGE)" \
		"$(TASK_DIR)/environment/"

# ---------------------------------------------------------
# Validate the task with oracle and nop
# ---------------------------------------------------------

.PHONY: validate validate-oracle validate-nop
.SILENT: validate validate-oracle validate-nop

validate: validate-oracle validate-nop

validate-oracle:
	harbor run \
		--job-name "$(BENCHMARK)_$(BENCHMARK_VERSION)_oracle" \
		-p "$(TASK_DIR)" \
		-a oracle \
		-k 1

validate-nop:
	harbor run \
		--job-name "$(BENCHMARK)_$(BENCHMARK_VERSION)_nop" \
		-p "$(TASK_DIR)" \
		-a nop \
		-k 1

# ---------------------------------------------------------
# Establish a no-skill baseline
# ---------------------------------------------------------

.PHONY: run-trial-baseline
.SILENT: run-trial-baseline

run-trial-baseline:
	harbor run \
		--job-name "$(BENCHMARK)_$(BENCHMARK_VERSION)_$(HARNESS)-$(HARNESS_VERSION)_$(MODEL_PROVIDER)-$(MODEL)_no-skills" \
		-p "$(TASK_DIR)" \
		-a "$(HARNESS)" \
		--ak "skip_install=true" \
		-m "$(MODEL_PROVIDER)/$(MODEL)" \
		-k "$(TRIAL_COUNT)" \
		-n 1

# ---------------------------------------------------------
# Clone the selected skill repository tag into this task
# ---------------------------------------------------------

.PHONY: clone-skills
.SILENT: clone-skills

clone-skills:
	test ! -e "$(SKILL_DIR)" || { echo "[x] Skill directory already exists: $(SKILL_DIR)"; exit 1; }
	git clone --depth 1 --branch "$(SKILL_VERSION)" "$(SKILL_REPO)" "$(SKILL_DIR)"

# ---------------------------------------------------------
# Run trials with the skill repository for this task
# ---------------------------------------------------------

.PHONY: run-trial-with-skills
.SILENT: run-trial-with-skills

run-trial-with-skills:
	test -d "$(SKILL_DIR)" || { echo "[x] Skill repository not found at $(SKILL_DIR)"; exit 1; }
	harbor run \
		--job-name "$(BENCHMARK)_$(BENCHMARK_VERSION)_$(HARNESS)-$(HARNESS_VERSION)_$(MODEL_PROVIDER)-$(MODEL)_skills-$(SKILL_VERSION)" \
		-p "$(TASK_DIR)" \
		-a "$(HARNESS)" \
		--ak "skip_install=true" \
		-m "$(MODEL_PROVIDER)/$(MODEL)" \
		-k "$(TRIAL_COUNT)" \
		-n 1 \
		--skill "$(SKILL_DIR)"

# ---------------------------------------------------------
# Export baseline and skills trial results
# ---------------------------------------------------------

.PHONY: export-results
.SILENT: export-results

export-results:
	PYTHONPATH=results uv run --project results python -c 'from etl import export; export(baseline_job_dir="jobs/$(BASELINE_JOB_NAME)", skills_job_dir="jobs/$(SKILLS_JOB_NAME)", output_dir="$(RESULT_DIR)", benchmark="$(BENCHMARK)", benchmark_version="$(BENCHMARK_VERSION)", task="$(TASK)", harness="$(HARNESS)", harness_version="$(HARNESS_VERSION)", model_provider="$(MODEL_PROVIDER)", model="$(MODEL)", skills_version="$(SKILL_VERSION)")'

# ---------------------------------------------------------
# Create a new benchmark version
# ---------------------------------------------------------

.PHONY: new-benchmark
.SILENT: new-benchmark

new-benchmark:
	test -n "$(NEW_VERSION)" || { echo "[x] Set NEW_VERSION, for example NEW_VERSION=0.2.0"; exit 1; }
	test ! -e "benchmarks/$(BENCHMARK)/$(NEW_VERSION)" || { echo "[x] benchmarks/$(BENCHMARK)/$(NEW_VERSION) already exists"; exit 1; }
	cp -R "benchmarks/$(BENCHMARK)/$(BENCHMARK_VERSION)" "benchmarks/$(BENCHMARK)/$(NEW_VERSION)"
	sed -i '/^\[task\]/,/^\[/{s/^version = .*/version = "$(NEW_VERSION)"/;}' "benchmarks/$(BENCHMARK)/$(NEW_VERSION)/$(TASK)/task.toml"
	echo "[+] Created benchmarks/$(BENCHMARK)/$(NEW_VERSION)"
