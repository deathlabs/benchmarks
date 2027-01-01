"""Manage local Harbor datasets and their versioned task snapshots."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path

import tomlkit

REPO_DIR = Path(__file__).resolve().parents[1]
TASKS_DIR = REPO_DIR / "tasks"
DATASETS_DIR = REPO_DIR / "datasets"
CACHE_DIR = REPO_DIR / ".cache" / "harbor-datasets"
TASK_IMAGE_LABEL = "org.deathlabs.task-build-context"
NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
VERSION_PATTERN = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")


@dataclass(frozen=True)
class TaskSnapshot:
    name: str
    short_name: str
    version: str
    path: Path
    digest: str
    image: str


@dataclass(frozen=True)
class Dataset:
    name: str
    short_name: str
    version: str
    manifest_path: Path
    tasks: tuple[TaskSnapshot, ...]


def validate_answer_key(task_path: Path) -> None:
    answer_key_path = task_path / "solution" / "expected-findings.json"
    if not answer_key_path.is_file():
        raise ValueError(
            f"Task snapshot {task_path} is missing solution/expected-findings.json"
        )
    answer_key = json.loads(answer_key_path.read_text(encoding="utf-8"))
    if not isinstance(answer_key, list) or any(
        not isinstance(finding_id, str) or not finding_id
        for finding_id in answer_key
    ):
        raise ValueError(
            f"{answer_key_path} must contain a JSON array of non-empty strings"
        )
    if len(set(answer_key)) != len(answer_key):
        raise ValueError(f"{answer_key_path} contains duplicate finding IDs")


def run_git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=REPO_DIR,
        check=check,
        capture_output=True,
        text=True,
    )


def git_status(paths: list[str]) -> str:
    if not paths:
        return ""
    result = run_git(
        "status",
        "--porcelain",
        "--untracked-files=all",
        "--",
        *paths,
    )
    return result.stdout.strip()


def relative_path(path: Path) -> str:
    return path.resolve().relative_to(REPO_DIR).as_posix()


def load_dataset(short_name: str) -> Dataset:
    if not NAME_PATTERN.fullmatch(short_name):
        raise ValueError(f"Invalid dataset name: {short_name!r}")
    manifest_path = DATASETS_DIR / short_name / "dataset.toml"
    if not manifest_path.is_file():
        raise ValueError(f"No dataset manifest found: {manifest_path}")
    manifest = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    info = manifest.get("dataset", {})
    name = info.get("name", "")
    if name.rsplit("/", 1)[-1] != short_name:
        raise ValueError(
            f"Dataset name {name!r} does not match directory {short_name!r}"
        )
    version = str(info.get("version", ""))
    if not version:
        raise ValueError(f"Dataset {name} has no version in {manifest_path}")

    task_paths = manifest.get("metadata", {}).get("local_task_paths", {})
    task_refs = manifest.get("tasks", [])
    if not task_refs:
        raise ValueError(f"Dataset {name} has no tasks")
    if len({task_ref.get("name") for task_ref in task_refs}) != len(task_refs):
        raise ValueError(f"Dataset {name} contains duplicate task names")
    if set(task_paths) != {task_ref.get("name") for task_ref in task_refs}:
        raise ValueError(
            f"Dataset {name} must map each pinned task name exactly once in "
            "metadata.local_task_paths"
        )

    tasks: list[TaskSnapshot] = []
    for task_ref in task_refs:
        task_name = task_ref["name"]
        digest = task_ref.get("digest", "")
        if not digest.startswith("sha256:"):
            raise ValueError(f"Dataset task {task_name} has no SHA-256 digest")
        raw_path = Path(task_paths[task_name])
        task_path = (manifest_path.parent / raw_path).resolve()
        if not task_path.is_relative_to(TASKS_DIR.resolve()):
            raise ValueError(
                f"Dataset task path must resolve under {TASKS_DIR}: {task_path}"
            )
        task_config_path = task_path / "task.toml"
        if not task_config_path.is_file():
            raise ValueError(f"Task snapshot has no task.toml: {task_path}")
        task_config = tomllib.loads(task_config_path.read_text(encoding="utf-8"))
        task_info = task_config.get("task", {})
        task_version = str(task_info.get("version", ""))
        if not task_version or task_path.name != task_version:
            raise ValueError(
                f"Task snapshot directory {task_path} must match its task.toml version"
            )
        if task_info.get("name") != task_name:
            raise ValueError(
                f"Task name mismatch: manifest has {task_name}, "
                f"task.toml has {task_info.get('name')}"
            )
        validate_answer_key(task_path)
        image = task_config.get("environment", {}).get("docker_image", "")
        expected_image = f"harbor-env-{task_name.rsplit('/', 1)[-1]}:{task_version}"
        if image != expected_image:
            raise ValueError(
                f"{task_path}/task.toml must use docker_image = {expected_image!r}"
            )
        tasks.append(
            TaskSnapshot(
                name=task_name,
                short_name=task_name.rsplit("/", 1)[-1],
                version=task_version,
                path=task_path,
                digest=digest,
                image=image,
            )
        )

    return Dataset(
        name=name,
        short_name=short_name,
        version=version,
        manifest_path=manifest_path,
        tasks=tuple(tasks),
    )


def select_tasks(dataset: Dataset, task_name: str | None) -> tuple[TaskSnapshot, ...]:
    if not task_name:
        return dataset.tasks
    selected = tuple(
        task
        for task in dataset.tasks
        if task_name in {task.short_name, task.name}
    )
    if not selected:
        raise ValueError(
            f"Task {task_name!r} is not a member of dataset {dataset.short_name}"
        )
    return selected


def harbor_digests(task_paths: list[Path]) -> dict[str, str]:
    """Ask Harbor to compute package digests using its own task packager."""
    with tempfile.TemporaryDirectory(prefix="dataset-digest-") as temp_dir:
        manifest_path = Path(temp_dir) / "dataset.toml"
        manifest_path.write_text(
            '[dataset]\nname = "deathlabs/digest-check"\nversion = "1.0.0"\n'
            "tasks = []\n",
            encoding="utf-8",
        )
        subprocess.run(
            ["harbor", "dataset", "add", *map(str, task_paths), "--to", str(manifest_path)],
            cwd=REPO_DIR,
            check=True,
            capture_output=True,
            text=True,
        )
        parsed = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
        return {task["name"]: task["digest"] for task in parsed.get("tasks", [])}


def verify_harbor_digests(tasks: tuple[TaskSnapshot, ...]) -> None:
    actual = harbor_digests([task.path for task in tasks])
    expected = {task.name: task.digest for task in tasks}
    if actual != expected:
        mismatches = []
        for name in sorted(set(actual) | set(expected)):
            if actual.get(name) != expected.get(name):
                mismatches.append(
                    f"{name}: manifest={expected.get(name)}, files={actual.get(name)}"
                )
        raise ValueError("Harbor task digest mismatch: " + "; ".join(mismatches))


def task_release_tag(task: TaskSnapshot) -> str:
    return f"task-{task.short_name}-{task.version}"


def dataset_release_tag(dataset: Dataset, version: str | None = None) -> str:
    return f"{dataset.short_name}-{version or dataset.version}"


def existing_tags(pattern: str) -> list[str]:
    output = run_git("tag", "--list", pattern, "--sort=-version:refname").stdout
    return [tag for tag in output.splitlines() if tag]


def check_task_immutable(task: TaskSnapshot) -> None:
    tag = task_release_tag(task)
    if tag not in existing_tags(tag):
        return
    path = relative_path(task.path)
    status = git_status([path])
    diff = run_git("diff", "--quiet", tag, "--", path, check=False)
    if status or diff.returncode != 0:
        raise ValueError(
            f"Released task snapshot {task.name}@{task.version} is immutable "
            f"(tag {tag}); add a new task version instead"
        )


def tracked_entries(paths: list[str]) -> list[tuple[str, str, str]]:
    if not paths:
        return []
    output = run_git("ls-files", "--stage", "-z", "--", *paths).stdout.encode()
    entries: list[tuple[str, str, str]] = []
    object_format = run_git("rev-parse", "--show-object-format").stdout.strip()
    for record in output.split(b"\0"):
        if not record:
            continue
        metadata, raw_path = record.split(b"\t", 1)
        mode, _index_oid, _stage = metadata.decode("ascii").split()
        path = raw_path.decode("utf-8")
        full_path = REPO_DIR / path
        if not full_path.exists() and not full_path.is_symlink():
            continue
        if full_path.is_symlink():
            content = os.readlink(full_path).encode("utf-8")
            mode = "120000"
        else:
            content = full_path.read_bytes()
            mode = "100755" if full_path.stat().st_mode & stat.S_IXUSR else "100644"
        header = f"blob {len(content)}\0".encode("ascii")
        blob_id = hashlib.new(object_format, header + content).hexdigest()
        entries.append((path, mode, blob_id))
    return entries


def scope_paths(dataset: Dataset) -> list[str]:
    return [
        relative_path(dataset.manifest_path),
        *(relative_path(task.path) for task in dataset.tasks),
    ]


def fingerprint_entries(entries: list[tuple[str, str, str]]) -> str:
    digest = hashlib.sha256()
    for path, mode, blob_id in sorted(entries):
        digest.update(f"{path}\0{mode}\0{blob_id}\n".encode("utf-8"))
    return digest.hexdigest()


def dataset_fingerprint(dataset: Dataset) -> str:
    return fingerprint_entries(tracked_entries(scope_paths(dataset)))


def dataset_is_dirty(dataset: Dataset) -> bool:
    return bool(git_status(scope_paths(dataset)))


def tag_entries(tag: str, paths: list[str]) -> list[tuple[str, str, str]]:
    output = run_git("ls-tree", "-r", "-z", tag, "--", *paths).stdout.encode()
    entries: list[tuple[str, str, str]] = []
    for record in output.split(b"\0"):
        if not record:
            continue
        metadata, raw_path = record.split(b"\t", 1)
        mode, object_type, object_id = metadata.decode("ascii").split()
        if object_type == "blob":
            entries.append((raw_path.decode("utf-8"), mode, object_id))
    return entries


def dataset_fingerprint_at_tag(tag: str, short_name: str) -> str | None:
    manifest_git_path = f"datasets/{short_name}/dataset.toml"
    manifest_result = run_git("show", f"{tag}:{manifest_git_path}", check=False)
    if manifest_result.returncode:
        return None
    manifest = tomllib.loads(manifest_result.stdout)
    local_paths = manifest.get("metadata", {}).get("local_task_paths", {})
    paths = [manifest_git_path]
    for ref in manifest.get("tasks", []):
        raw_path = local_paths.get(ref.get("name"))
        if not raw_path:
            return None
        task_path = (DATASETS_DIR / short_name / raw_path).resolve()
        paths.append(task_path.relative_to(REPO_DIR).as_posix())
    entries = tag_entries(tag, paths)
    if not entries:
        return None
    return fingerprint_entries(entries)


def release_version(short_name: str, revision: str) -> str:
    for tag in existing_tags(f"{short_name}-*"):
        fingerprint = dataset_fingerprint_at_tag(tag, short_name)
        if fingerprint == revision:
            return tag.removeprefix(f"{short_name}-")
    return "unreleased"


def add_task(dataset_name: str, task_name: str, version: str) -> None:
    if not NAME_PATTERN.fullmatch(dataset_name) or not NAME_PATTERN.fullmatch(task_name):
        raise ValueError("Dataset and task names may contain lowercase letters, digits, and hyphens")
    if not VERSION_PATTERN.fullmatch(version):
        raise ValueError(f"Task version must use numeric semantic versioning: {version!r}")
    manifest_path = DATASETS_DIR / dataset_name / "dataset.toml"
    if not manifest_path.is_file():
        raise ValueError(f"No dataset manifest found: {manifest_path}")
    task_path = TASKS_DIR / task_name / version
    if not task_path.is_dir():
        raise ValueError(f"No task snapshot found: {task_path}")
    task_config = tomllib.loads((task_path / "task.toml").read_text(encoding="utf-8"))
    full_name = task_config.get("task", {}).get("name", "")
    expected_name = f"deathlabs/{task_name}"
    if full_name != expected_name:
        raise ValueError(f"Task snapshot name must be {expected_name!r}")

    subprocess.run(
        ["harbor", "dataset", "add", str(task_path), "--to", str(manifest_path)],
        cwd=REPO_DIR,
        check=True,
    )
    document = tomlkit.parse(manifest_path.read_text(encoding="utf-8"))
    metadata = document.setdefault("metadata", tomlkit.table())
    local_task_paths = metadata.setdefault("local_task_paths", tomlkit.table())
    local_task_paths[full_name] = os.path.relpath(task_path, manifest_path.parent)
    manifest_path.write_text(tomlkit.dumps(document), encoding="utf-8")


def create_dataset(short_name: str, version: str) -> None:
    if not NAME_PATTERN.fullmatch(short_name):
        raise ValueError(f"Invalid dataset name: {short_name!r}")
    if not VERSION_PATTERN.fullmatch(version):
        raise ValueError(f"Dataset version must use numeric semantic versioning: {version!r}")
    dataset_dir = DATASETS_DIR / short_name
    if dataset_dir.exists():
        raise ValueError(f"Dataset directory already exists: {dataset_dir}")
    dataset_dir.mkdir(parents=True)
    subprocess.run(
        ["harbor", "dataset", "init", f"deathlabs/{short_name}", "--output-dir", str(dataset_dir)],
        cwd=REPO_DIR,
        check=True,
    )
    manifest_path = dataset_dir / "dataset.toml"
    document = tomlkit.parse(manifest_path.read_text(encoding="utf-8"))
    document["dataset"]["version"] = version
    manifest_path.write_text(tomlkit.dumps(document), encoding="utf-8")


def stage_dataset(dataset_name: str, task_name: str | None) -> Path:
    dataset = load_dataset(dataset_name)
    selected = select_tasks(dataset, task_name)
    verify_harbor_digests(dataset.tasks)
    fingerprint = dataset_fingerprint(dataset)
    suffix = "-dirty" if dataset_is_dirty(dataset) else ""
    stage_dir = CACHE_DIR / dataset.short_name / f"{fingerprint}{suffix}"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True)
    for task in selected:
        (stage_dir / task.short_name).symlink_to(task.path, target_is_directory=True)
    return stage_dir


def task_build_context_hash(task_path: Path) -> str:
    environment = task_path / "environment"
    if not environment.is_dir():
        raise ValueError(f"Task has no environment directory: {task_path}")
    digest = hashlib.sha256()
    for path in sorted(environment.rglob("*")):
        if path.is_dir():
            continue
        relative = path.relative_to(environment).as_posix()
        if path.is_symlink():
            payload = os.readlink(path).encode("utf-8")
            mode = "symlink"
        else:
            payload = path.read_bytes()
            mode = "executable" if path.stat().st_mode & stat.S_IXUSR else "file"
        digest.update(relative.encode("utf-8") + b"\0" + mode.encode("ascii") + b"\0")
        digest.update(len(payload).to_bytes(8, "big"))
        digest.update(payload)
    return digest.hexdigest()


def docker_image_label(image: str) -> str | None:
    result = subprocess.run(
        [
            "docker",
            "image",
            "inspect",
            "--format",
            f'{{{{ index .Config.Labels "{TASK_IMAGE_LABEL}" }}}}',
            image,
        ],
        cwd=REPO_DIR,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip() if result.returncode == 0 else None


def build_dataset(dataset_name: str, task_name: str | None) -> None:
    dataset = load_dataset(dataset_name)
    selected = select_tasks(dataset, task_name)
    verify_harbor_digests(dataset.tasks)
    for task in selected:
        check_task_immutable(task)
        build_hash = task_build_context_hash(task.path)
        existing_label = docker_image_label(task.image)
        if existing_label is not None:
            if existing_label != build_hash:
                raise ValueError(
                    f"Docker image {task.image} has build context {existing_label}, "
                    f"expected {build_hash}; refusing to overwrite a versioned image"
                )
            print(f"[*] Reusing {task.image} ({build_hash[:12]})")
            continue
        subprocess.run(
            [
                "docker",
                "build",
                "-q",
                "--label",
                f"{TASK_IMAGE_LABEL}={build_hash}",
                "-t",
                task.image,
                str(task.path / "environment"),
            ],
            cwd=REPO_DIR,
            check=True,
        )
        print(f"[+] Built {task.image} ({build_hash[:12]})")


def task_path_is_committed_and_clean(task_path: Path) -> None:
    path = relative_path(task_path)
    if git_status([path]):
        raise ValueError(f"Commit all changes under {path} before releasing it")
    if run_git("diff", "--quiet", "HEAD", "--", path, check=False).returncode:
        raise ValueError(f"Commit all changes under {path} before releasing it")
    tree = run_git("ls-tree", "HEAD", "--", path).stdout
    if not tree:
        raise ValueError(f"Task snapshot {path} is not committed at HEAD")


def release_task(task_name: str, version: str) -> None:
    if not NAME_PATTERN.fullmatch(task_name):
        raise ValueError(f"Invalid task name: {task_name!r}")
    if not VERSION_PATTERN.fullmatch(version):
        raise ValueError(f"Task version must use numeric semantic versioning: {version!r}")
    task_path = TASKS_DIR / task_name / version
    if not task_path.is_dir():
        raise ValueError(f"No task snapshot found: {task_path}")
    task_config = tomllib.loads((task_path / "task.toml").read_text(encoding="utf-8"))
    task_info = task_config.get("task", {})
    expected_name = f"deathlabs/{task_name}"
    if task_info.get("name") != expected_name or str(task_info.get("version")) != version:
        raise ValueError(
            f"Task snapshot {task_path} must declare name={expected_name!r} "
            f"and version={version!r}"
        )
    validate_answer_key(task_path)
    snapshot = TaskSnapshot(
        name=task_info["name"],
        short_name=task_name,
        version=version,
        path=task_path.resolve(),
        digest="",
        image=task_config["environment"]["docker_image"],
    )
    expected_image = f"harbor-env-{task_name}:{version}"
    if snapshot.image != expected_image:
        raise ValueError(f"Task snapshot must use docker_image = {expected_image!r}")
    check_task_immutable(snapshot)
    task_path_is_committed_and_clean(task_path)
    tag = task_release_tag(snapshot)
    if tag in existing_tags(tag):
        raise ValueError(f"Task release tag already exists: {tag}")
    run_git("tag", "-a", tag, "-m", f"Release task {task_name} {version}")
    print(f"[+] Released {tag}")


def release_dataset(dataset_name: str, version: str) -> None:
    if not NAME_PATTERN.fullmatch(dataset_name):
        raise ValueError(f"Invalid dataset name: {dataset_name!r}")
    if not VERSION_PATTERN.fullmatch(version):
        raise ValueError(f"Dataset version must use numeric semantic versioning: {version!r}")
    dataset = load_dataset(dataset_name)
    if dataset.version != version:
        raise ValueError(
            f"dataset.toml has version {dataset.version}; update it to {version} first"
        )
    verify_harbor_digests(dataset.tasks)
    for task in dataset.tasks:
        if task_release_tag(task) not in existing_tags(task_release_tag(task)):
            raise ValueError(
                f"Release task {task.name}@{task.version} first with "
                f"make release-task TASK={task.short_name} TASK_VERSION={task.version}"
            )
        check_task_immutable(task)
    paths = scope_paths(dataset)
    if git_status(paths):
        raise ValueError("Commit the dataset manifest and all referenced tasks first")
    if run_git("diff", "--quiet", "HEAD", "--", *paths, check=False).returncode:
        raise ValueError("Commit the dataset manifest and all referenced tasks first")
    tag = dataset_release_tag(dataset, version)
    if tag in existing_tags(tag):
        raise ValueError(f"Dataset release tag already exists: {tag}")
    run_git("tag", "-a", tag, "-m", f"Release dataset {dataset_name} {version}")
    print(f"[+] Released {tag}")


def env_metadata(dataset_name: str, task_name: str | None) -> dict[str, str]:
    dataset = load_dataset(dataset_name)
    selected = select_tasks(dataset, task_name)
    verify_harbor_digests(dataset.tasks)
    revision = dataset_fingerprint(dataset)
    if dataset_is_dirty(dataset):
        revision += "-dirty"
    return {
        "DATASET": dataset.short_name,
        "DATASET_VERSION": dataset.version,
        "DATASET_REV": revision,
        "REPO_COMMIT": run_git("rev-parse", "HEAD").stdout.strip(),
        "TASK_VERSIONS": json.dumps(
            {task.short_name: task.version for task in selected},
            sort_keys=True,
            separators=(",", ":"),
        ),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    init = commands.add_parser("init", help="create a Harbor dataset manifest")
    init.add_argument("--dataset", required=True)
    init.add_argument("--version", required=True)

    add = commands.add_parser("add-task", help="pin a task snapshot in a dataset")
    add.add_argument("--dataset", required=True)
    add.add_argument("--task", required=True)
    add.add_argument("--version", required=True)

    for command in ("check", "stage", "build", "metadata"):
        subparser = commands.add_parser(command)
        subparser.add_argument("--dataset", required=True)
        subparser.add_argument("--task")

    release_task_parser = commands.add_parser("release-task")
    release_task_parser.add_argument("--task", required=True)
    release_task_parser.add_argument("--version", required=True)

    release_dataset_parser = commands.add_parser("release-dataset")
    release_dataset_parser.add_argument("--dataset", required=True)
    release_dataset_parser.add_argument("--version", required=True)

    version_parser = commands.add_parser("release-version")
    version_parser.add_argument("--dataset", required=True)
    version_parser.add_argument("--revision", required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        if args.command == "init":
            create_dataset(args.dataset, args.version)
        elif args.command == "add-task":
            add_task(args.dataset, args.task, args.version)
        elif args.command == "check":
            dataset = load_dataset(args.dataset)
            selected = select_tasks(dataset, args.task)
            verify_harbor_digests(dataset.tasks)
            for task in selected:
                check_task_immutable(task)
            print(f"[+] {dataset.short_name}: {len(selected)} pinned task(s) valid")
        elif args.command == "stage":
            print(stage_dataset(args.dataset, args.task))
        elif args.command == "build":
            build_dataset(args.dataset, args.task)
        elif args.command == "metadata":
            for key, value in env_metadata(args.dataset, args.task).items():
                print(f"{key}={value}")
        elif args.command == "release-task":
            release_task(args.task, args.version)
        elif args.command == "release-dataset":
            release_dataset(args.dataset, args.version)
        elif args.command == "release-version":
            print(release_version(args.dataset, args.revision))
    except (OSError, KeyError, ValueError, subprocess.CalledProcessError) as error:
        print(f"[x] {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
