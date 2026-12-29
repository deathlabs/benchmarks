# `benchmarks`

This repository contains the benchmarks we use at deathlabs to evaluate agent performance.

## Set up

```sh
source ~/.env
```

## How do I change a benchmark?

Do this only when a task's instruction, environment or tests change, or a task is added or removed.

```sh
make validate                  # oracle should score 1, nop 0
git add -A
git commit -m "Describe the benchmark change"
make release VERSION=0.2.0     # use the next version number
make eval K=10                 # new no-skill baseline
```

Scores from different benchmark versions are not comparable.

## How do I improve a skill?

1. Pick one failure from the last run you kept (`make view`).
2. Write a `Proposed` ADR before you run anything.
3. Make one change to the skill and commit it in the skills repository.
4. Run it: `make eval SKILL=../skills/dockerfiles`
5. If it looks better, confirm it: `make eval SKILL=../skills/dockerfiles K=10`
6. Record the scores and set the ADR's status. Revert the change if you reject it.

To run a released version: `make eval SKILL_REF=0.1.14 SKILL_NAME=dockerfiles K=10`

## Where do I record iterations?

In `results/<benchmark>/LOG.md`, as Architecture Decision Records (ADRs), newest first. There is one ADR per change you try. Keep the log outside `benchmarks/`, so that writing notes doesn't change the benchmark revision.

Write the ADR with status `Proposed` before the run. After the run, fill in the "After" column and set the status to `Accepted` or `Rejected`. Keep rejected ADRs, so you don't try them twice. If a later change replaces an accepted one, set the old status to `Superseded` and link to the new ADR.

```markdown
## ADR-0001: Short name of the change

### Decision

**What are we proposing and/or going to do?**

The one change to the skill, with its commit hash.

### Context

**What is motivating this change?**

The failure seen, the task it happened in and why we think it happened.

Benchmark: review-dockerfiles 0.1.0. Runs use K=10.

| Task | Before | After |
|---|---|---|
| runs-as-root | /10 | /10 |
| runs-as-nonroot | /10 | /10 |

Before: `<job name of the last kept run>`
After: `<job name of this run>`

### Consequences

**What will become easier to do because of this change?**

**What will become harder to do because of this change?**

**How does this change increase or reduce the current level of risk (in the context of security, privacy, financial, and/or performance)?**

### Status

**What is the status of this change (i.e., proposed, accepted, rejected, deprecated, or superseded)?**

Proposed.

**If the change has been superseded, what URL can we use to read and reference the new Architecture Decision Record?**

n/a
```

## How do I export and view results?

```sh
make export-results
```

This exports every `make eval` run with at least 10 trials per task and no uncommitted benchmark or skill changes. Runs without skills are the baselines. Use `make export-results MIN_K=3` to include smaller runs.

Then open `results/analysis.ipynb` and run it.
