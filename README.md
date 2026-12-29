# `benchmarks`

This repository contains the benchmarks we use at deathlabs to evaluate agent performance.

## What has been tested?

| Harness | Harness Version | Skills Version | Benchmark | Benchmark Version | Task | Change |
| --- | --- | --- | --- | --- | --- | --- |
| codex | 0.180.0 | 0.1.14 | review-dockerfiles | 0.1.1 | runs-as-root | Used the latest version of cyberphor's `skills` repo |
| codex | 0.180.0 | 0.1.15 | review-dockerfiles | 0.1.1 | runs-as-root | Deleted the `security-findings` skill from the local copy of cyberphor's `skills` repo |
| codex | 0.180.0 | 0.1.15 | review-dockerfiles | 0.1.2 | runs-as-root | Updated `instruction.md` so it explicitly says to use the `dockerfiles` skill |

## How is each evaluation performed?

**Step 1.** Create a new benchmark version when you need to evaluate a new task version. `new-benchmark` copies the selected version and sets the copied task's `[task].version` in `task.toml` to `NEW_VERSION`.

```sh
make new-benchmark \
  BENCHMARK=review-dockerfiles \
  BENCHMARK_VERSION=0.1.1 \
  NEW_VERSION=0.1.2 \
  TASK=runs-as-root
```

**Step 2.** Skip this step for benchmark versions that already exist. Use that version as `BENCHMARK_VERSION` in every later command. In this example, use `0.1.2`. Build the environment image for the selected benchmark version.

```sh
make build \
  BENCHMARK=review-dockerfiles \
  BENCHMARK_VERSION=0.1.2 \
  TASK=runs-as-root
```

**Step 3.** Validate the task using the oracle and nop agents.

```sh
make validate \
  BENCHMARK=review-dockerfiles \
  BENCHMARK_VERSION=0.1.2 \
  TASK=runs-as-root
```


**Step 5.** Skip this step if the skill pack you want to evaluate already exists in the task in question. 

```sh
make clone-skills \
  BENCHMARK=review-dockerfiles \
  BENCHMARK_VERSION=0.1.2 \
  TASK=runs-as-root \
  SKILL_VERSION=0.1.15
```

**Step 4.** Run a job baseline that doesn't use agent skills to create a baseline.

```sh
make run-trial-baseline \
  BENCHMARK=review-dockerfiles \
  BENCHMARK_VERSION=0.1.2 \
  TASK=runs-as-root
```

**Step 6.** Run a job that uses the agent skills.

```sh
make run-trial-with-skills \
  BENCHMARK=review-dockerfiles \
  BENCHMARK_VERSION=0.1.2 \
  TASK=runs-as-root \
  SKILL_VERSION=0.1.15
```

## How do I view the results?

**Step 1.** Export the results.

```sh
make export-results \
  BENCHMARK=review-dockerfiles \
  BENCHMARK_VERSION=0.1.2 \
  TASK=runs-as-root \
  SKILL_VERSION=0.1.15
```

**Step 2.** Open the provided Jupyter Notebook.

## How are these benchmarks used to inform Night Shift?

![feedback-loop](assets/benchmark-feedback-loop.svg)
