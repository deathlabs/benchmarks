# Dataset And Task Versioning Plan

## Goal

Move this repository from benchmark-named task collections to Harbor datasets, store reusable tasks as versioned snapshots, and make local runs and releases identify the exact task contents they use. The workflow will use local Make targets and Git; it will not add CI.

## 1. Separate Task Snapshots From Datasets

**Before**

Harbor task packages live inside collection directories such as `benchmarks/review-dockerfiles/build-stage-root/`. A task cannot be referenced by another collection without copying it.

**After**

Store each task version as a complete Harbor task package under `tasks/<task>/<version>/`. Store each collection under `datasets/<dataset>/dataset.toml`. Harbor manifests pin task packages by name and content digest; a `metadata.local_task_paths` map will connect each pinned task name to its versioned path in this repo. A task snapshot can be referenced by multiple datasets without duplication.

Example:

```text
tasks/
  build-stage-root/
    1.0.0/
      task.toml
      instruction.md
      environment/
      tests/
      solution/
datasets/
  review-dockerfiles/
    dataset.toml
```

The snapshot directory version must match `[task].version` in its `task.toml`. Dataset manifests are the single source of truth for task membership. The local helper will verify each Harbor digest against its mapped task path and stage symlinks to those task directories, because the installed Harbor CLI's local `-p` option accepts task directories rather than a `dataset.toml` file.

## 2. Release And Freeze Task Versions

**Before**

Task versions are fields in `task.toml`, but task files live at mutable paths. Dataset release tags cover the current collection directory; there is no separate task version release or check that previously released task contents stayed unchanged.

**After**

Release task snapshots in this repo with annotated Git tags named `task-<task>-<version>`, with no `v` prefix (for example, `task-build-stage-root-1.0.0`). Release datasets with the existing dataset-name-and-version tag convention, also without a `v` prefix. A task release tag marks that exact task snapshot as immutable; a dataset tag marks the manifest and task versions selected by that dataset.

Provide local Make targets that check the task version/path match, require a clean relevant worktree, reject reuse of an existing tag for different content, and prevent changes to task snapshots already released by task tags. No CI workflow will be added.

To update a released task, add a new version directory and tag it. Update only the dataset manifests that should adopt it, validate those datasets, then release new versions of those datasets.

Score-affecting task changes bump the task version and every referencing dataset version. Dataset membership or scoring changes also bump the dataset version. Non-score-affecting changes to a released snapshot still require a new task snapshot; datasets that adopt it get a patch-version bump.

## 3. Account For Dataset Revisions

**Before**

`make eval` records a revision hash for `benchmarks/<benchmark>/` and checks that path for uncommitted changes. This does not cover task content after tasks move outside the dataset directory.

**After**

Compute a deterministic dataset fingerprint from the tracked contents of its `dataset.toml` and every referenced task snapshot. Record that fingerprint and the full repository commit in each run's `make.env` metadata. A changed manifest or referenced task produces a different fingerprint.

The local run and release checks will mark/reject a dataset as dirty when its manifest or referenced task snapshots have uncommitted changes. Untracked files in referenced task snapshots make the run dirty and do not enter the fingerprint. Dataset tags and ETL release lookup will use this same fingerprint scope.

## 4. Pin Docker Images To Task Versions

**Before**

Task environment image names use the task name only, so multiple snapshots can overwrite the same Docker image tag.

**After**

Require a unique Docker image tag for each task snapshot, such as `harbor-env-build-stage-root:1.0.0`. `make build` will check that the image tag matches the task and version, calculate a hash of the environment build context, and put that hash on the built image as a Docker label. If an existing image tag has the same hash, reuse it; if it has a different hash, fail instead of silently replacing it. If no image exists, build and label it.

## 5. Update Make Targets And Task Selection

**Before**

`BENCHMARK`, `BENCH_DIR`, and `TARGET` point into `benchmarks/<benchmark>/`. Build loops over child directories, and Harbor runs target that directory or one child task.

**After**

Replace benchmark variables with dataset variables. Add local targets to initialize a dataset manifest and add task snapshots to it. Build, validate, and eval resolve task snapshots from the selected Harbor dataset manifest. `TASK=<name>` remains available for a single-task operation, but the command fails unless that task is included in the selected dataset. Add a local task-release target and update dataset release checks to use the dataset fingerprint.

## 6. Generalize Findings Analysis

**Before**

The ETL infers finding IDs from review-task instructions and `solution/solve.sh`. It does not use the extracted expected set to calculate correctness metrics, and its ID parsing is tied to the review task format.

**After**

Use one findings contract for all finding-oriented tasks:

* `solution/expected-findings.json` contains the canonical expected IDs as a JSON string array. An empty array means no findings are expected.
* The agent writes `findings.txt`, with one reported ID per line, at the already collected artifact path `/app/findings.txt`.
* ETL compares expected and reported ID sets per trial and reports true positives, false positives, false negatives, precision, and recall, alongside Harbor's existing pass count.

Migrate existing review tasks and the security-finding task to this contract. Keep task verifier scoring separate from the ETL analysis metrics.

## 7. Rename Dataset References And Result Fields

**Before**

The Makefile, README, ETL, notebook, job names, CSV fields, and result headings use benchmark terminology and assume task paths end in `<benchmark>/<task>`.

**After**

Use dataset terminology in repository instructions, Make variables and help, run names, ETL fields, CSV output, and notebook headings. Read dataset identity from run metadata and task identity/version from the task snapshot, rather than inferring the dataset from the Harbor task path.

Update result export paths and release lookup to use datasets and dataset fingerprints. Historical exports do not need migration as part of this work.

## 8. Move ADRs To The Skills Repository Root

**Before**

Skill-change ADRs are stored under `results/<benchmark>/` in this repository.

**After**

Move the ADR convention to the root of the skills repository. Use one repository-wide sequence of `ADR-<id>.md` filenames. ADRs will record relevant dataset/task versions and run IDs as evidence. This is a follow-up change in the skills repository, not a CI change.

## 9. Update The Workflow Documentation

**Before**

The README explains benchmark directories, benchmark releases, and validation/evaluation against those directories. Task creation guidance places a task inside a benchmark directory.

**After**

Document the `tasks/` and `datasets/` layout, Harbor manifest workflow, task snapshot and Docker image naming, local task and dataset release commands, dirty checks, version-bump rules, and findings contract. Update the workflow diagram and examples to use dataset names. Keep validation local; add no CI configuration.

## Local Acceptance Checks

Before considering the implementation complete, verify locally that:

1. One task snapshot can be referenced by two dataset manifests without copying it.
2. A task-only command succeeds for a member and fails for a non-member.
3. A changed released task snapshot fails the local immutability check; a new version can be released.
4. A relevant uncommitted or untracked task change makes dataset evaluation/release dirty.
5. Two task versions build to distinct image tags, and a mismatched existing image label is rejected.
6. Oracle and nop validation work for a whole dataset and a selected member task.
7. Findings analysis reports correct, false-positive, and missed IDs for both existing review tasks and security-finding tasks.
8. A clean dataset run records a fingerprint that resolves to the matching dataset release tag.
