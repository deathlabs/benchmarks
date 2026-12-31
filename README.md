# `benchmarks`

This repository contains the benchmarks we use at deathlabs to evaluate agent performance.
* [Making and testing a change](#making-and-testing-a-change)
* [Comparing results](#comparing-results)
* [Releasing a new benchmark version](#releasing-a-new-benchmark-version)
* [What do I do next?](#what-do-i-do-next)

## Making and testing a change

Make one change to a skill at a time, and write an Architecture Decision Record (ADR) for each. Run `source ~/.env` first if you haven't in this terminal.

**Step 1.** Pick one failure from the last run you kept.

```bash
make view
```

**Step 2.** Write an [ADR](#adr-template) with the status `Proposed`.

**Step 3.** Make one change to the skill.

**Step 4.** Try it with a few trials.

```bash
make eval SKILL=../skills/dockerfiles
```

**Step 5.** If it looks better, commit the change in the skills repository, then confirm it with 10 trials per task.

```bash
make eval SKILL=../skills/dockerfiles K=10
```

**Step 6.** Record the scores in the ADR and set its status to `Accepted` or `Rejected`. If you reject the change, revert it in the skills repository.

To evaluate a released version of a skill instead of a local folder:

```bash
make eval SKILL_REF=0.1.14 SKILL_NAME=dockerfiles K=10
```

### ADR template

Save each ADR as `results/<benchmark>/ADR-<id>.md`. Number them in order, starting at `0001`.

Keep rejected ADRs, so you don't try the same change twice. If a later change replaces an accepted one, set the old status to `Superseded` and link to the new ADR.

Use the following template.

```markdown
# ADR-0001: Short name of the change

## Decision

**What are we proposing and/or going to do?**

The one change to the skill, with its commit hash.

## Context

**What is motivating this change?**

The failure seen, the task it happened in and why we think it happened.

Benchmark: review-dockerfiles <version>. Runs use K=10.

| Task | Before | After |
|---|---|---|
| runs-as-root | /10 | /10 |
| runs-as-nonroot | /10 | /10 |

Before: `<job name of the last kept run>`
After: `<job name of this run>`

## Consequences

**What will become easier to do because of this change?**

**What will become harder to do because of this change?**

**How does this change increase or reduce the current level of risk (in the context of security, privacy, financial, and/or performance)?**

## Status

**What is the status of this change (i.e., proposed, accepted, rejected, deprecated, or superseded)?**

Proposed.

**If the change has been superseded, what URL can we use to read and reference the new Architecture Decision Record?**

n/a
```

## Comparing results

**Step 1.** Export the results.

```bash
make export-results
```

This exports every `make eval` run that has at least 10 trials per task and no uncommitted benchmark or skill changes. Runs without skills are the baselines. To include smaller runs, add `MIN_K=3`.

**Step 2.** Open `results/analysis.ipynb` and run it. It compares the setups on the newest benchmark version.

## Releasing a new benchmark version

We release new benchmark versions whenever we add, update, or delete a task to a benchmark. While a benchmark's version is below 1.0.0, we increment the minor version (0.1.0 becomes 0.2.0) when a change can affect scores, such as adding or deleting a task or changing how a task is scored. We increment the patch version (0.1.0 becomes 0.1.1) when a change can't affect scores. Below describes how the release process works. 

**Step 1.** Load your API key. 

```bash
source ~/.env
```

**Step 2.** Make the change. 

**Step 3.** If you changed a task's instruction, environment or tests, increment `version` under `[task]` in its `task.toml`.

**Step 4.** Run the command below to validate the tasks. `oracle` should score 1 and `nop` should score 0 on every task.

```bash
make validate
```

**Step 5.** Commit the change.

```bash
git add -A && git commit -m "Update benchmark X scoring criteria"
```

**Step 6.** Tag the new version. 

```bash
make release VERSION=0.2.0
```

**Step 7.** Push the commit and the tag.

```bash
git push --follow-tags
```

**Step 8.** Establish a baseline for the benchmark. This is an evaluation of having the harness and model attempt to complete the tasks within the benchmark without using agent skills. 

```bash
make eval K=10
```

**Step 9.** Run an evaluation that has the harness and model attempt to complete the tasks within the benchmark with using agent skills. 

```bash
make eval K=10 SKILL=../skills/dockerfiles
```

## What do I do next?

```mermaid
flowchart TD
    start([Start]) --> changed{"Did anything under<br>benchmarks/ change?"}

    changed -- Yes --> validate["make validate\nto validate the benchmark"]
    validate --> valid{"oracle scores 1<br>and nop scores 0?"}
    valid -- Yes --> release["Commit, make release,<br>git push --follow-tags"]
    valid -- No --> fix["Fix the task"] --> validate
    release --> baseline["Run the baseline and the last<br>accepted skill with K=10"]
    baseline --> pick

    changed -- No --> pick["make view:<br>pick one failure"]
    pick --> adr["Write a Proposed ADR"]
    adr --> change["Make one skill change"]
    change --> try["make eval SKILL=..."]
    try --> better{"Looks better?"}
    better -- Yes --> confirm["Commit the skill, then<br>make eval SKILL=... K=10"]
    confirm --> still{"Still better?"}
    still -- Yes --> accept["Mark the ADR Accepted"]
    still -- No --> reject["Mark the ADR Rejected<br>and revert the change"]
    better -- No --> reject
    accept --> compare["make export-results,<br>then run the notebook"]
    reject --> compare
    compare --> pick
```
