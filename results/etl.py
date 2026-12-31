"""Export Harbor eval results to CSV and compare setups in tables.

    export_all()  jobs/ -> results/<benchmark>/<job name>.csv, one row per trial
    view()        one table per task, for the newest benchmark version
"""

import json
import re
import subprocess
from collections import Counter
from pathlib import Path

import pandas as pd
from IPython.display import Markdown, display

RESULTS_DIR = Path(__file__).resolve().parent
REPO_DIR = RESULTS_DIR.parent


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def read_findings(trial_dir):
    """Return the IDs the agent reported as a JSON list, or None if not saved."""
    path = trial_dir / "artifacts" / "app" / "findings.txt"
    if not path.is_file():
        return None

    ids = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            ids.add(line.strip())
    return json.dumps(sorted(ids))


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


def read_trial(trial_dir):
    """Return what we keep about one trial."""
    result = read_json(trial_dir / "result.json")

    task_path = (result.get("task_id") or {}).get("path")
    if task_path is None:
        task_path = result["config"]["task"]["path"]

    rewards = (result.get("verifier_result") or {}).get("rewards") or {}
    agent_result = result.get("agent_result") or {}
    tool_calls, opened_skill, skills_read = read_tool_calls(trial_dir)

    return {
        # The path ends in <benchmark>/<task>.
        "benchmark": Path(task_path).parts[-2],
        "task": Path(task_path).parts[-1],
        "trial_name": trial_dir.name,
        "started_at": result.get("started_at"),
        # A trial without a reward counts as a failure.
        "passed": rewards.get("reward") == 1,
        "findings": read_findings(trial_dir),
        "input_tokens": agent_result.get("n_input_tokens"),
        "output_tokens": agent_result.get("n_output_tokens"),
        "cost_usd": agent_result.get("cost_usd"),
        "tool_calls": tool_calls,
        "opened_skill": opened_skill,
        "skills_read": json.dumps(skills_read) if skills_read is not None else None,
    }


def read_make_env(job_dir):
    """Read the KEY=value file that `make eval` writes into a job directory."""
    values = {}
    for line in (job_dir / "make.env").read_text(encoding="utf-8").splitlines():
        key, value = line.split("=", 1)
        values[key] = value
    return values


def reason_to_skip(env):
    """Return why a run cannot be reproduced, or None if it can."""
    if env["BENCH_REV"].endswith("-dirty"):
        return "uncommitted benchmark changes"
    if env["SKILL_COMMIT"].endswith("-dirty") or env["SKILL_COMMIT"] == "unknown":
        return "uncommitted or untracked skill"
    return None


def export_job(job_dir, results_dir, min_trials):
    """Write one CSV per benchmark for this job."""
    env = read_make_env(job_dir)
    reason = reason_to_skip(env)
    if reason:
        print(f"[-] Skipped {job_dir.name}: {reason}")
        return

    agent = read_json(job_dir / "config.json")["agents"][0]
    setup = env["SKILL_ID"] if agent.get("skills") else "baseline"

    trials = []
    for result_path in sorted(job_dir.glob("*__*/result.json")):
        trials.append(read_trial(result_path.parent))
    if not trials:
        print(f"[-] Skipped {job_dir.name}: no finished trials")
        return

    table = pd.DataFrame(trials)
    table["benchmark_version"] = env["BENCH_REV"]
    table["setup"] = setup
    table["harness"] = f"{env['HARNESS']} {env['HARNESS_VERSION']}"
    table["model"] = env["MODEL"]
    table["job_name"] = job_dir.name

    # Drop tasks that do not have enough trials.
    trials_per_task = table.groupby(["benchmark", "task"])["trial_name"].transform("count")
    for task in sorted(table.loc[trials_per_task < min_trials, "task"].unique()):
        print(f"[-] Skipped {job_dir.name} / {task}: fewer than {min_trials} trials")
    table = table[trials_per_task >= min_trials]

    for benchmark, rows in table.groupby("benchmark"):
        destination = results_dir / benchmark / f"{job_dir.name}.csv"
        destination.parent.mkdir(parents=True, exist_ok=True)
        rows.to_csv(destination, index=False)
        print(f"[+] Exported {len(rows)} trials to {destination}")


def export_all(jobs_dir="jobs", results_dir=RESULTS_DIR, min_trials=10):
    """Export every `make eval` job. Oracle and nop jobs have no make.env."""
    for env_path in sorted(Path(jobs_dir).glob("*/make.env")):
        job_dir = env_path.parent
        try:
            export_job(job_dir, Path(results_dir), min_trials)
        except (OSError, KeyError, ValueError) as error:
            print(f"[x] Failed {job_dir.name}: {error}")


def load_trials(results_dir):
    """Load the exported CSV files: results/<benchmark>/<job name>.csv."""
    paths = sorted(Path(results_dir).glob("*/*.csv"))
    if not paths:
        raise FileNotFoundError("No exports found. Run make export-results first.")

    text_columns = {"benchmark_version": str, "findings": str}
    frames = [pd.read_csv(path, dtype=text_columns) for path in paths]
    return pd.concat(frames, ignore_index=True)


def expected_findings(benchmark, task):
    """Read the answer key: the quoted IDs in the task's solve.sh."""
    path = REPO_DIR / "benchmarks" / benchmark / task / "solution" / "solve.sh"
    if not path.is_file():
        return set()
    # Matches 'runs-as-root' or "none", but not the '%s\n' given to printf.
    return set(re.findall(r"""['"]([a-z][a-z-]*)['"]""", path.read_text(encoding="utf-8")))


def listed_findings(benchmark, task):
    """Return the IDs listed in the task's instruction.md, in the order written."""
    path = REPO_DIR / "benchmarks" / benchmark / task / "instruction.md"
    if not path.is_file():
        return []
    # Matches lines such as:  - `runs-as-root`: the image runs as root
    return re.findall(r"^\s*-\s*`([a-z][a-z-]*)`:", path.read_text(encoding="utf-8"), re.MULTILINE)


def git(*arguments):
    """Run a git command in the repository and return its output."""
    done = subprocess.run(["git", *arguments], cwd=REPO_DIR, capture_output=True, text=True)
    return done.stdout.strip()


def release_version(benchmark, revision):
    """Return the version tagged for this benchmark revision.

    The revision is a short Git hash of benchmarks/<benchmark>/. A release
    tag matches when that folder has the same hash in the tagged commit.
    """
    for tag in git("tag", "--list", f"{benchmark}-*", "--sort=version:refname").splitlines():
        if git("rev-parse", f"{tag}:benchmarks/{benchmark}").startswith(revision):
            # review-dockerfiles-v0.2.0 -> 0.2.0
            return tag.removeprefix(f"{benchmark}-").removeprefix("v")
    return "unreleased"


def mean(values, decimals):
    if values.isna().all():
        return "-"
    return f"{values.mean():,.{decimals}f}"


def summarize_setup(trials, ids, expected):
    """Return one table row: {metric label: value} for one setup."""
    metrics = {"Passed": f"{trials['passed'].sum()}/{len(trials)}"}

    saved = trials["findings"].dropna()
    reported = Counter()
    for findings in saved:
        reported.update(json.loads(findings))

    for finding_id in ids:
        count = f"{reported[finding_id]}/{len(saved)}" if len(saved) else "-"
        metrics[finding_id] = count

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
    metrics["Mean Cost (USD)"] = f"${cost}" if cost != "-" else cost
    return metrics


def task_table(trials, benchmark, task):
    """Compare the setups on one task: one row per setup."""
    expected = expected_findings(benchmark, task)

    # One row for every ID in the instruction, even if no agent reported it.
    ids = listed_findings(benchmark, task)
    # Then any other ID that was expected or reported, such as a typo.
    others = set(expected)
    for findings in trials["findings"].dropna():
        others.update(json.loads(findings))
    ids = [finding_id for finding_id in ids if finding_id != "none"]
    ids += sorted(others - set(ids) - {"none"})

    rows = {}
    for setup, setup_trials in trials.groupby("setup"):
        rows[setup] = summarize_setup(setup_trials, ids, expected)

    table = pd.DataFrame.from_dict(rows, orient="index")
    # Show the baseline first.
    ordered = sorted(table.index, key=lambda name: (name != "baseline", name))
    return table.loc[ordered]


def view(results_dir=RESULTS_DIR):
    """Show the newest version of each benchmark, with a table per task."""
    trials = load_trials(results_dir)

    for benchmark, benchmark_trials in trials.groupby("benchmark"):
        newest = benchmark_trials.sort_values("started_at")["benchmark_version"].iloc[-1]
        current = benchmark_trials[benchmark_trials["benchmark_version"] == newest]
        version = release_version(benchmark, newest)

        for (harness, model), runs in current.groupby(["harness", "model"]):
            display(Markdown(f"# {benchmark} (Version: {version}, Commit: {newest})"))
            display(Markdown(f"## Harness: {harness}, Model: {model}"))

            for task, trials_for_task in runs.groupby("task"):
                table = task_table(trials_for_task, benchmark, task)
                table.index.name = None
                table.columns = [column.lower().replace("(usd)", "(USD)") for column in table.columns]
                display(Markdown(f"### {task}"))
                display(
                    table.style
                    .set_properties(**{"text-align": "left"})
                    .set_table_styles([
                        {
                            "selector": "th.col_heading, th.row_heading",
                            "props": [("white-space", "nowrap"), ("max-width", "max-content")],
                        }
                    ])
                )
