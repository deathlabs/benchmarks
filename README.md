# Harbor Datasets

This repository contains versioned Harbor task snapshots, datasets that compose those tasks, and the tools used to validate and evaluate them.

## Repository Layout

* `tasks/<task>/<version>/` contains one complete, versioned Harbor task snapshot.
* `datasets/<dataset>/dataset.toml` lists task names and Harbor content digests.
* Each dataset manifest's `metadata.local_task_paths` maps those task names to versioned directories in this repository.
* `results/` contains the ETL, notebook, and exported evaluation data.

A task snapshot's directory version must match `[task].version` in its `task.toml`. Its `docker_image` must be `harbor-env-<task>:<version>` (for example, `harbor-env-build-stage-root:1.1.0`). A task snapshot becomes immutable when its task release tag is created.

## Add Or Change A Task

Create a dataset manifest before adding its first task:

```bash
make init-dataset DATASET=<dataset> VERSION=0.1.0
```

Create a new snapshot for every task change. Do not edit a released task snapshot in place.

Harbor's task initializer creates a directory named after the task, so scaffold it first and move the result into the versioned path:

```bash
harbor task init deathlabs/<task> --tasks-dir .cache/task-scaffold --verifier-mode shared
```

```bash
mkdir -p tasks/<task>
mv .cache/task-scaffold/<task> tasks/<task>/<version>
```

Set `[task].version` and the versioned Docker image name in `task.toml`. Add the snapshot to each dataset that should include it:

```bash
make add-task DATASET=<dataset> TASK=<task> TASK_VERSION=<version>
```

This command updates Harbor's task digest and the local task path in `dataset.toml`. Update the dataset version after changing its membership or adopting a task version.

Task snapshots use semantic versions. Use a minor version for a change that can affect agent scores and a patch version for a change that cannot. For datasets below `1.0.0`, use a minor dataset version for score-affecting changes, such as task membership or instructions, and a patch version for changes that cannot affect scores.

## Validate And Release

Validation builds the task images, checks Harbor digests and local paths, and runs Harbor's `oracle` and `nop` agents. The expected result is reward 1 for `oracle` and reward 0 for `nop`.

Validate a whole dataset:

```bash
make validate DATASET=<dataset>
```

Validate one dataset member:

```bash
make validate DATASET=<dataset> TASK=<task>
```

After the task and dataset changes are committed, release each new task snapshot and dataset version. Task tags use `task-<task>-<version>` and dataset tags use `<dataset>-<version>`. Neither tag format uses a `v` prefix.

```bash
make release-task TASK=<task> TASK_VERSION=<version>
```

```bash
make release DATASET=<dataset> VERSION=<version>
```

The local release commands require the relevant files to be committed, prevent reuse of a release tag, and ensure released task snapshots have not changed. Dataset evaluation metadata includes a content fingerprint of the manifest and referenced tracked task files, plus the full repository commit. Untracked files in a referenced task make a run dirty. The local Harbor runner stages links to the manifest's task snapshots because Harbor's local path option runs task directories.

## Evaluate Skills

Write one ADR for each skill change at the root of the skills repository, using a single repository-wide sequence such as `ADR-0001.md`. Follow the writing guidance in `../skills/adr/SKILL.md` and consult its examples. Include the dataset and task versions, the before and after job names, and the evidence for the change. Keep rejected ADRs. If a later change replaces an accepted one, mark the old ADR as superseded and link to the new ADR.

Run a first evaluation with a few trials:

```bash
make eval DATASET=review-dockerfiles SKILL=../skills/dockerfiles
```

If it looks better, commit the skill and confirm with 10 trials per task:

```bash
make eval DATASET=review-dockerfiles SKILL=../skills/dockerfiles K=10
```

To evaluate a released skill version:

```bash
make eval DATASET=review-dockerfiles SKILL_REF=0.1.15 SKILL_NAME=dockerfiles K=10
```

Runs with uncommitted dataset/task changes or uncommitted skills are marked dirty and excluded from export.

## Findings Analysis Contract

Every task analyzed for findings must include `solution/expected-findings.json`, a JSON array of canonical finding IDs. Use an empty array when no findings are expected.

The agent writes `/app/findings.txt` with one finding ID per line, sorted and unique. Leave the file empty when there are no findings. The Harbor verifier continues to determine the pass score. ETL separately reports correct findings, false positives, missed findings, precision, and recall.

## Compare Results

Export clean evaluation runs with at least 10 trials per task:

```bash
make export-results
```

Include smaller runs when needed:

```bash
make export-results MIN_K=3
```

Open `results/analysis.ipynb` to compare setups on the newest clean dataset revision. Historical CSV files with the earlier result schema are retained but ignored by the new ETL.

## What To Do Next

If a task or dataset changed, validate it, commit the files, release its task and dataset versions, then establish a new baseline and run the last accepted skill with `K=10`.

If no dataset changed, use `make view` to pick a failure, write a proposed ADR, make one skill change, and compare the before and after runs.
