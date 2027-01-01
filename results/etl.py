"""Export Harbor dataset evaluations and compare setups in notebook tables."""

import json
import re
import sys
from pathlib import Path

import pandas as pd
from IPython.display import Markdown, display

RESULTS_DIR = Path(__file__).resolve().parent
REPO_DIR = RESULTS_DIR.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

from scripts.datasets import release_version  # noqa: E402


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_findings(trial_dir):
    """Return reported IDs as a set; a missing artifact means an empty report."""
    path = trial_dir / "artifacts" / "app" / "findings.txt"
    if not path.is_file():
        return set()
    return {
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    }


def read_tool_calls(trial_dir):
    """Return tool call count, whether a skill was opened, and skill names."""
    path = trial_dir / "agent" / "trajectory.atif-e.jsonl"
    if not path.is_file():
        return None, None, None

    tool_calls = 0
    skills_read = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        event = json.loads(line).get("event") or {}
        action = event.get("action") or {}
        if action.get("type") != "tool":
            continue
        tool_calls += 1
        skills_read.update(
            re.findall(r"\.agents/skills/([\w.-]+)/SKILL\.md", json.dumps(action.get("arguments")))
        )
    return tool_calls, bool(skills_read), sorted(skills_read)


def task_name_from_path(task_path, task_versions):
    """Find a task short name in Harbor's local task path."""
    parts = Path(task_path).parts
    matches = [part for part in parts if part in task_versions]
    if matches:
        return matches[-1]
    raise ValueError(f"Task path does not identify a task in this run: {task_path}")


def expected_findings(task, version):
    """Read the machine-readable answer key for one task snapshot."""
    path = REPO_DIR / "tasks" / task / version / "solution" / "expected-findings.json"
    if not path.is_file():
        raise FileNotFoundError(f"Missing findings answer key: {path}")
    value = read_json(path)
    if not isinstance(value, list) or any(
        not isinstance(item, str) or not item for item in value
    ):
        raise ValueError(f"Findings answer key must be an array of non-empty strings: {path}")
    if len(set(value)) != len(value):
        raise ValueError(f"Findings answer key contains duplicate IDs: {path}")
    return set(value)


def read_trial(trial_dir, dataset, task_versions):
    """Return the data we keep about one trial."""
    result = read_json(trial_dir / "result.json")

    task_path = (result.get("task_id") or {}).get("path")
    if task_path is None:
        task_path = result["config"]["task"]["path"]
    task = task_name_from_path(task_path, task_versions)
    version = task_versions[task]

    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    agent_result = result.get("agent_result") or {}
    tool_calls, opened_skill, skills_read = read_tool_calls(trial_dir)
    reported = read_findings(trial_dir)
    expected = expected_findings(task, version)

    return {
        "dataset": dataset,
        "task": task,
        "task_version": version,
        "trial_name": trial_dir.name,
        "started_at": result.get("started_at"),
        "passed": rewards.get("reward") == 1,
        "findings": json.dumps(sorted(reported)),
        "true_positives": len(reported & expected),
        "false_positives": len(reported - expected),
        "false_negatives": len(expected - reported),
        "input_tokens": agent_result.get("n_input_tokens"),
        "output_tokens": agent_result.get("n_output_tokens"),
        "cost_usd": agent_result.get("cost_usd"),
        "tool_calls": tool_calls,
        "opened_skill": opened_skill,
        "skills_read": json.dumps(skills_read) if skills_read is not None else None,
    }


def read_make_env(job_dir):
    """Read the KEY=value file written into a job directory by make eval."""
    values = {}
    for line in (job_dir / "make.env").read_text(encoding="utf-8").splitlines():
        key, value = line.split("=", 1)
        values[key] = value
    return values


def reason_to_skip(env):
    """Return why a run cannot be reproduced, or None if it can."""
    if env["DATASET_REV"].endswith("-dirty"):
        return "uncommitted dataset or task changes"
    if env["SKILL_COMMIT"].endswith("-dirty") or env["SKILL_COMMIT"] == "unknown":
        return "uncommitted or untracked skill"
    return None


def export_job(job_dir, results_dir, min_trials):
    """Write one CSV for one dataset evaluation job."""
    env = read_make_env(job_dir)
    if "DATASET_REV" not in env:
        print(f"[-] Skipped {job_dir.name}: legacy run metadata")
        return
    reason = reason_to_skip(env)
    if reason:
        print(f"[-] Skipped {job_dir.name}: {reason}")
        return

    agent = read_json(job_dir / "config.json")["agents"][0]
    setup = env["SKILL_ID"] if agent.get("skills") else "baseline"
    task_versions = json.loads(env["TASK_VERSIONS"])

    trials = []
    for result_path in sorted(job_dir.glob("*__*/result.json")):
        trials.append(read_trial(result_path.parent, env["DATASET"], task_versions))
    if not trials:
        print(f"[-] Skipped {job_dir.name}: no finished trials")
        return

    table = pd.DataFrame(trials)
    table["dataset_version"] = env["DATASET_VERSION"]
    table["dataset_revision"] = env["DATASET_REV"]
    table["setup"] = setup
    table["harness"] = f"{env['HARNESS']} {env['HARNESS_VERSION']}"
    table["model"] = env["MODEL"]
    table["job_name"] = job_dir.name

    trials_per_task = table.groupby(
        ["dataset", "task", "task_version"]
    )["trial_name"].transform("count")
    for task in sorted(table.loc[trials_per_task < min_trials, "task"].unique()):
        print(f"[-] Skipped {job_dir.name} / {task}: fewer than {min_trials} trials")
    table = table[trials_per_task >= min_trials]
    if table.empty:
        return

    destination = results_dir / env["DATASET"] / f"{job_dir.name}.csv"
    destination.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(destination, index=False)
    print(f"[+] Exported {len(table)} trials to {destination}")


def export_all(jobs_dir="jobs", results_dir=RESULTS_DIR, min_trials=10):
    """Export every clean make eval job. Oracle and nop jobs have no make.env."""
    for env_path in sorted(Path(jobs_dir).glob("*/make.env")):
        job_dir = env_path.parent
        try:
            export_job(job_dir, Path(results_dir), min_trials)
        except (OSError, KeyError, TypeError, ValueError) as error:
            print(f"[x] Failed {job_dir.name}: {error}")


def load_trials(results_dir):
    """Load dataset-schema exports and ignore exports with the earlier schema."""
    frames = []
    for path in sorted(Path(results_dir).glob("*/*.csv")):
        table = pd.read_csv(path)
        if "dataset" not in table.columns or "dataset_revision" not in table.columns:
            continue
        frames.append(table)
    if not frames:
        raise FileNotFoundError(
            "No dataset-schema exports found. Run make export-results first."
        )
    return pd.concat(frames, ignore_index=True)


def mean(values, decimals):
    if values.isna().all():
        return "-"
    return f"{values.mean():,.{decimals}f}"


def summarize_setup(trials):
    """Return aggregate evaluation and findings metrics for one setup."""
    true_positives = int(trials["true_positives"].sum())
    false_positives = int(trials["false_positives"].sum())
    false_negatives = int(trials["false_negatives"].sum())
    precision_denominator = true_positives + false_positives
    recall_denominator = true_positives + false_negatives
    precision = (
        f"{true_positives / precision_denominator:.3f}"
        if precision_denominator
        else "-"
    )
    recall = (
        f"{true_positives / recall_denominator:.3f}"
        if recall_denominator
        else "-"
    )
    metrics = {
        "Passed": f"{trials['passed'].sum()}/{len(trials)}",
        "Correct Findings": true_positives,
        "False Positives": false_positives,
        "Missed Findings": false_negatives,
        "Precision": precision,
        "Recall": recall,
    }

    metrics["Opened a Skill"] = f"{(trials['opened_skill'] == True).sum()}/{len(trials)}"
    skills = sorted({
        skill
        for value in trials["skills_read"].dropna()
        for skill in json.loads(value)
    })
    metrics["Skills Read"] = ", ".join(skills) if skills else "-"
    metrics["Mean Tool Calls"] = mean(trials["tool_calls"], 1)
    metrics["Mean Input Tokens"] = mean(trials["input_tokens"], 0)
    metrics["Mean Output Tokens"] = mean(trials["output_tokens"], 0)
    cost = mean(trials["cost_usd"], 4)
    metrics["Mean Cost (USD)"] = "$" + cost if cost != "-" else cost
    return metrics


def task_table(trials):
    """Compare setups for one task snapshot."""
    rows = {
        setup: summarize_setup(setup_trials)
        for setup, setup_trials in trials.groupby("setup")
    }
    table = pd.DataFrame.from_dict(rows, orient="index")
    ordered = sorted(table.index, key=lambda name: (name != "baseline", name))
    return table.loc[ordered]


def view(results_dir=RESULTS_DIR):
    """Show the newest released dataset revision, with a table per task version."""
    trials = load_trials(results_dir)

    for dataset, dataset_trials in trials.groupby("dataset"):
        newest = (
            dataset_trials.sort_values("started_at")["dataset_revision"].iloc[-1]
        )
        current = dataset_trials[dataset_trials["dataset_revision"] == newest]
        version = release_version(dataset, newest)

        for (harness, model), runs in current.groupby(["harness", "model"]):
            display(Markdown(f"# {dataset} (Version: {version}, Revision: {newest})"))
            display(Markdown(f"## Harness: {harness}, Model: {model}"))

            for (task, task_version), trials_for_task in runs.groupby(
                ["task", "task_version"]
            ):
                table = task_table(trials_for_task)
                table.index.name = None
                table.columns = [
                    column.lower().replace("(usd)", "(USD)")
                    for column in table.columns
                ]
                display(Markdown(f"### {task} {task_version}"))
                display(
                    table.style
                    .set_properties(**{"text-align": "left"})
                    .set_table_styles([
                        {
                            "selector": "th.col_heading, th.row_heading",
                            "props": [
                                ("white-space", "nowrap"),
                                ("max-width", "max-content"),
                            ],
                        }
                    ])
                )
