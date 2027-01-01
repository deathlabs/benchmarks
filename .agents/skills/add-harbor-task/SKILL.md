---
name: add-harbor-task
description: Use when adding a Harbor task snapshot to this repository.
metadata:
  author: Victor Fernandez III
---

1. If the user did not specify a task name, ask them to identify one.

2. If the user did not specify a task version, ask them to identify one.

3. If the user wants the task in a new dataset, initialize that dataset with
   the Make target before adding the task.

```bash
make init-dataset DATASET=$DATASET_NAME VERSION=$DATASET_VERSION
```

4. Initialize the task in a temporary scaffold directory unique to its name and
   version.

```bash
harbor task init deathlabs/$TASK_NAME \
  --tasks-dir .cache/task-scaffold/$TASK_NAME-$TASK_VERSION \
  --verifier-mode shared
```

5. Move the generated task into its versioned location.

```bash
mkdir -p tasks/$TASK_NAME
mv .cache/task-scaffold/$TASK_NAME-$TASK_VERSION/$TASK_NAME \
  tasks/$TASK_NAME/$TASK_VERSION
```

6. In the new `task.toml`, set `[task].version` to `$TASK_VERSION` and set
   `environment.docker_image` to `harbor-env-$TASK_NAME:$TASK_VERSION`.

7. If the task should belong to one or more datasets, use the Make target to
   add it to each dataset. Harbor's digest and the local task path are updated
   together by the target.

```bash
make add-task DATASET=$DATASET_NAME TASK=$TASK_NAME TASK_VERSION=$TASK_VERSION
```

8. Check each dataset that includes the task. Then validate it before committing.

```bash
make check-dataset DATASET=$DATASET_NAME TASK=$TASK_NAME
```

```bash
make validate DATASET=$DATASET_NAME TASK=$TASK_NAME
```

9. Commit the task snapshot and any dataset manifests. Release the task version
   with an annotated Git tag. A released task snapshot must not be edited; make
   a new version for subsequent changes.

```bash
make release-task TASK=$TASK_NAME TASK_VERSION=$TASK_VERSION
```
