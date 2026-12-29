"""Reusable benchmark results export and visualization functions.

Public entry points:
    export_all()  Read the Harbor job directories and write CSV/JSON results.
    view()    Chart every exported benchmark, version, and task.
"""

import csv
import json
import re
import shlex
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
from IPython.display import Markdown, display


TRIAL_FIELDS = [
    "benchmark",
    "benchmark_version",
    "task",
    "configuration",
    "harness",
    "harness_version",
    "model_provider",
    "model",
    "skills_version",
    "job_name",
    "trial_name",
    "started_at",
    "finished_at",
    "reward",
    "reward_valid",
    "exception_type",
    "exception_message",
    "input_tokens",
    "cache_tokens",
    "output_tokens",
    "total_tokens",
    "tool_calls",
    "tool_call_breakdown",
    "skills_read",
    "cost_usd",
    "task_completion",
]

# (column name, chart title)
METRIC_SPECS = [
    ("task_completion", "Mean task completion (pass rate)"),
    ("input_tokens", "Mean input tokens per trial"),
    ("output_tokens", "Mean output tokens per trial"),
    ("cost_usd", "Mean cost per trial (USD)"),
    ("tool_calls", "Mean tool calls per trial"),
]


# Shell parsing
SHELL_TOOLS = {"exec_command", "shell", "shell_command"}
SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}
COMMAND_WRAPPERS = {"sudo", "env", "command", "nohup", "time", "builtin", "exec"}
# Shell syntax that can come before the command being run.
PREFIX_KEYWORDS = {"!", "if", "then", "else", "elif", "while", "do", "until", "{"}
# Shell syntax that means this segment runs no command of its own.
NON_COMMAND_KEYWORDS = {"fi", "done", "for", "case", "esac", "in", "function"}
MAX_NESTED_SHELLS = 8

COMMAND_NAME = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.+-]*")
VARIABLE_ASSIGNMENT = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*=")
# Group 1 matches text to skip over (quoted strings, escapes, redirects like
# 2>&1). A match without group 1 is a comment or a command separator.
SHELL_STRING = r"'(?:\\.|[^'\\])*'|\"(?:\\.|[^\"\\])*\"|`(?:\\.|[^`\\])*`"
SHELL_SEPARATOR = re.compile(
    rf"({SHELL_STRING}|\\.|[0-9]*[<>]&[0-9-])"
    r"|(?<!\S)\#[^\n]*"
    r"|[;&|()\n]+",
    re.DOTALL,
)
HEREDOC_START = re.compile(r"(?<!<)<<-?(['\"]?)([\w.-]+)\1")

# JavaScript parsing (some harnesses call tools from inside JavaScript)
JS_STRING = SHELL_STRING  # The quoting rules we need are the same.
JS_STRING_OR_COMMENT = rf"{JS_STRING}|//[^\n]*|/\*.*?\*/"
# Group 1 is the tool name in `tools.<name>(`. Strings and comments are matched
# first so that text inside them is not mistaken for a call.
JS_TOOL_CALL = re.compile(
    rf"{JS_STRING_OR_COMMENT}|(?<![\w.])tools\.(\w+)\s*\(\s*",
    re.DOTALL | re.ASCII,
)
# Finds either a `cmd:` / `command:` string value (group 1) or a brace.
JS_COMMAND_PROPERTY = re.compile(
    rf"(?:['\"]?(?:cmd|command)['\"]?)\s*:\s*({JS_STRING})"
    rf"|{JS_STRING_OR_COMMENT}"
    r"|[{}]",
    re.DOTALL,
)

# Web tool operations
WEB_OPERATION_LABELS = {
    "search_query": "web search",
    "image_query": "web image search",
    "open": "web open",
    "click": "web click",
    "find": "web find",
    "screenshot": "web screenshot",
}
WEB_OPERATION = re.compile(
    r"(?<![\w$])(search_query|image_query|open|click|find|screenshot)\s*:"
)

# Skill file reads
READ_COMMAND = re.compile(r"\b(?:cat|sed|head|tail|less|bat|Get-Content)\b")
SKILL_PATH = re.compile(r"([\w.-]+|\*)/SKILL\.md\b")
# Brace expansion such as {a,b}/SKILL.md
SKILL_BRACES = re.compile(r"\{([\w.-]+(?:,[\w.-]+)+)\}/SKILL\.md\b")


def read_json(path):
    with path.open(encoding="utf-8") as source:
        return json.load(source)


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8", newline="") as destination:
        writer = csv.DictWriter(destination, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def remove_heredoc_bodies(script):
    """Drop heredoc contents, which are data and not commands."""
    kept_lines = []
    pending_delimiters = []
    for line in script.splitlines(keepends=True):
        if pending_delimiters:
            # Inside a heredoc body: skip until its closing delimiter.
            if line.strip() == pending_delimiters[0]:
                pending_delimiters.pop(0)
            continue
        kept_lines.append(line)
        pending_delimiters.extend(match[2] for match in HEREDOC_START.finditer(line))
    return "".join(kept_lines)


def find_inline_script(arguments):
    """Return the script passed to a shell with -c, or None if there is none."""
    for flag, value in zip(arguments, arguments[1:]):
        if not flag.startswith("-"):
            return None
        if "c" in flag:
            return value
    return None


def command_names(words, depth):
    """Return the names of the programs run by one simple command."""
    after_wrapper = False
    for index, word in enumerate(words):
        if VARIABLE_ASSIGNMENT.match(word) or word in PREFIX_KEYWORDS:
            continue
        if after_wrapper and word.startswith("-"):
            continue

        name = word.rsplit("/", 1)[-1]  # /usr/bin/ls -> ls
        if name in COMMAND_WRAPPERS:
            after_wrapper = True
            continue

        # For `bash -c "..."`, report what the inner script runs.
        if name in SHELLS and depth < MAX_NESTED_SHELLS:
            script = find_inline_script(words[index + 1:])
            if script is not None:
                return shell_command_names(script, depth + 1) or [name]

        if name in NON_COMMAND_KEYWORDS:
            return []
        if COMMAND_NAME.fullmatch(name):
            return [name]
        return []
    return []


def shell_command_names(script, depth=0):
    """Return the name of every program run by a shell script, in order."""
    script = remove_heredoc_bodies(script)
    names = []
    segment_start = 0
    # The added newline makes sure the last command is also processed.
    for match in SHELL_SEPARATOR.finditer(script + "\n"):
        is_skipped_text = match[1] is not None
        if is_skipped_text:
            continue
        try:
            words = shlex.split(script[segment_start:match.start()])
        except ValueError:
            break  # Unbalanced quoting: keep what was parsed so far.
        names.extend(command_names(words, depth))
        segment_start = match.end()
    return names


def find_command_literal(source, start):
    """Return the `cmd` string of the object literal beginning at `start`.

    Returns None if there is no object there, or if no `cmd` or `command`
    string appears before the first nested or closing brace.
    """
    if not source.startswith("{", start):
        return None
    for match in JS_COMMAND_PROPERTY.finditer(source, start + 1):
        if match[0] in {"{", "}"}:
            return None
        if match[1]:
            return match[1][1:-1]  # Strip the surrounding quotes.
    return None


def unescape_js_string(text):
    special_characters = {"n": "\n", "r": "\r", "t": "\t"}

    def replace(match):
        return special_characters.get(match[1], match[1])

    return re.sub(r"\\([nrt'\"\\`])", replace, text)


def wrapped_tool_names(source):
    """Return the tools called through `tools.<name>(...)` in JavaScript.

    Shell tool calls are replaced by the programs they run, when the command
    is written as a literal string.
    """
    names = []
    for match in JS_TOOL_CALL.finditer(source):
        tool = match[1]
        if not tool:
            continue  # This match was a string or a comment.

        literal = None
        if tool in SHELL_TOOLS:
            literal = find_command_literal(source, match.end())

        if literal:
            command = unescape_js_string(literal)
            names.extend(shell_command_names(command) or [tool])
        else:
            names.append(tool)
    return names


def web_operation_names(source):
    """Return a label for each web operation requested in `source`."""
    # Blank out strings and comments so their contents are not counted.
    code = re.sub(
        JS_STRING_OR_COMMENT,
        lambda match: " " * len(match[0]),
        source,
        flags=re.DOTALL,
    )
    return [WEB_OPERATION_LABELS[operation] for operation in WEB_OPERATION.findall(code)]


def expand_skill_braces(match):
    names = match[1].split(",")
    return " ".join(f"{name}/SKILL.md" for name in names)


def skill_reads(source):
    """Yield the name of each skill whose SKILL.md is read by `source`."""
    source = SKILL_BRACES.sub(expand_skill_braces, source)
    # Split on command separators, including a literal backslash-n.
    for command in re.split(r"&&|[;|\n]|\\n", source):
        reader = READ_COMMAND.search(command)
        if not reader:
            continue
        # Only paths that appear after the read command count.
        for name in SKILL_PATH.findall(command, reader.end()):
            yield "<glob>" if name == "*" else name


def read_trajectory_activity(trial_dir):
    """Count tool calls and skill reads in one trial's trajectory.

    Returns (tool_counts, skill_read_counts), or (None, None) when the trial
    has no trajectory file.
    """
    path = trial_dir / "agent" / "trajectory.atif-e.jsonl"
    if not path.is_file():
        return None, None

    tool_counts = Counter()
    skill_read_counts = Counter()
    with path.open(encoding="utf-8") as source:
        for line in source:
            event = json.loads(line).get("event") or {}
            action = event.get("action") or {}
            if action.get("type") != "tool":
                continue
            raw_call = (action.get("arguments") or {}).get("raw") or ""

            tools = wrapped_tool_names(raw_call)
            tool_counts.update(tool for tool in tools if tool != "web__run")

            # Count web calls by operation (search, open, ...) when possible.
            web_call_count = tools.count("web__run")
            if web_call_count:
                operations = web_operation_names(raw_call)
                tool_counts.update(operations or ["web__run"] * web_call_count)

            skill_read_counts.update(skill_reads(raw_call))
    return dict(tool_counts), dict(skill_read_counts)


@dataclass
class RunInfo:
    """Settings shared by the baseline job and the skills job."""

    benchmark: str
    benchmark_version: str
    task: str
    harness: str
    harness_version: str
    model_provider: str
    model: str

    @property
    def task_path(self):
        return f"benchmarks/{self.benchmark}/{self.task}"


def summarized_trial_names(job_result):
    """Return the trial names listed in a job's reward and exception stats."""
    names = set()

    def collect(value):
        # The stats are nested; trial names are the strings containing "__".
        if isinstance(value, dict):
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)
        elif isinstance(value, str) and "__" in value:
            names.add(value)

    evals = (job_result.get("stats") or {}).get("evals") or {}
    for evaluation in evals.values():
        collect(evaluation.get("reward_stats"))
        collect(evaluation.get("exception_stats"))
    return names


def load_job(job_dir):
    """Return (job_result, job_config) for a Harbor job directory."""
    if not job_dir.is_dir():
        raise FileNotFoundError(f"Harbor job directory not found: {job_dir}")
    result_path = job_dir / "result.json"
    config_path = job_dir / "config.json"
    if not result_path.is_file() or not config_path.is_file():
        raise FileNotFoundError(f"Expected Harbor result.json and config.json in {job_dir}")
    return read_json(result_path), read_json(config_path)


def validate_job_config(run, job_dir, job_config, configuration):
    """Check that the job matches what we expect. Return its configured skills."""
    agents = job_config.get("agents", [])
    if not agents:
        raise ValueError(f"No agent configuration found in {job_dir}")
    agent = agents[0]

    skills = agent.get("skills") or []
    if configuration == "baseline" and skills:
        raise ValueError(f"Expected a no-skills baseline job, found skills in {job_dir}")
    if configuration == "skills" and not skills:
        raise ValueError(f"Expected a skills job, but no skills were configured in {job_dir}")

    if agent.get("name") != run.harness:
        raise ValueError(f"Unexpected harness in {job_dir}: {agent.get('name')}")

    tasks = job_config.get("tasks", [])
    if tasks and not any(task.get("path") == run.task_path for task in tasks):
        raise ValueError(f"Expected task path {run.task_path!r} in {job_dir}")
    return skills


def check_trial_task_path(run, result, result_path):
    task_path = (result.get("task_id") or {}).get("path")
    if task_path is None:
        task_path = ((result.get("config") or {}).get("task") or {}).get("path")
    expected = Path(run.task_path).parts
    if task_path is None or Path(task_path).parts[-len(expected):] != expected:
        raise ValueError(
            f"Unexpected task path in {result_path}: {task_path!r}; expected {run.task_path!r}"
        )


def build_trial_row(run, result, trial_dir, trial_name, job_name, configuration, skills_version):
    """Turn one trial's result.json and trajectory into a CSV row."""
    agent_info = result.get("agent_info") or {}
    agent_result = result.get("agent_result") or {}
    model_info = agent_info.get("model_info") or {}
    rewards = (result.get("verifier_result") or {}).get("rewards") or {}

    exception = result.get("exception_info") or {}
    if not isinstance(exception, dict):
        exception = {"type": type(exception).__name__, "message": str(exception)}

    input_tokens = agent_result.get("n_input_tokens")
    output_tokens = agent_result.get("n_output_tokens")
    total_tokens = None
    if input_tokens is not None and output_tokens is not None:
        total_tokens = input_tokens + output_tokens

    tool_counts, skill_read_counts = read_trajectory_activity(trial_dir)
    tool_calls = None
    tool_call_breakdown = None
    if tool_counts is not None:
        tool_calls = sum(tool_counts.values())
        tool_call_breakdown = json.dumps(tool_counts, sort_keys=True)
    skills_read = None
    if skill_read_counts is not None:
        skills_read = json.dumps(skill_read_counts, sort_keys=True)

    return {
        "benchmark": run.benchmark,
        "benchmark_version": run.benchmark_version,
        "task": run.task,
        "configuration": configuration,
        "harness": agent_info.get("name", run.harness),
        "harness_version": agent_info.get("version", run.harness_version),
        "model_provider": model_info.get("provider", run.model_provider),
        "model": model_info.get("name", run.model),
        "skills_version": skills_version,
        "job_name": job_name,
        "trial_name": trial_name,
        "started_at": result.get("started_at"),
        "finished_at": result.get("finished_at"),
        "reward": rewards.get("reward"),
        "reward_valid": result.get("reward_valid"),
        "exception_type": exception.get("type"),
        "exception_message": exception.get("message"),
        "input_tokens": input_tokens,
        "cache_tokens": agent_result.get("n_cache_tokens"),
        "output_tokens": output_tokens,
        "total_tokens": total_tokens,
        "tool_calls": tool_calls,
        "tool_call_breakdown": tool_call_breakdown,
        "skills_read": skills_read,
        "cost_usd": agent_result.get("cost_usd"),
        "task_completion": rewards.get("reward"),
    }


def collect_trials(run, job_dir, job_result, job_name, configuration, skills_version):
    """Return a row for every finished trial of this task in the job."""
    summarized = summarized_trial_names(job_result)
    trials = []
    for trial_dir in sorted(job_dir.glob(f"{run.task}__*/")):
        result_path = trial_dir / "result.json"
        if not result_path.is_file():
            continue
        result = read_json(result_path)
        check_trial_task_path(run, result, result_path)

        trial_name = result.get("trial_name", trial_dir.name)
        # Skip trials that the job summary does not include.
        if summarized and trial_name not in summarized:
            continue

        trials.append(build_trial_row(
            run, result, trial_dir, trial_name, job_name, configuration, skills_version
        ))

    if not trials:
        raise ValueError(f"No trial result files found for task {run.task!r} in {job_dir}")
    return trials


def total(trials, field):
    values = [trial[field] for trial in trials if trial[field] is not None]
    return sum(values) if values else None


def build_summary(run, job_result, trials, job_name, configuration, skills_version):
    """Return the one-row summary of this task's trials in a job."""
    return {
        "benchmark": run.benchmark,
        "benchmark_version": run.benchmark_version,
        "task": run.task,
        "configuration": configuration,
        "harness": run.harness,
        "harness_version": run.harness_version,
        "model_provider": run.model_provider,
        "model": run.model,
        "skills_version": skills_version,
        "job_name": job_name,
        "started_at": job_result.get("started_at"),
        "finished_at": job_result.get("finished_at"),
        "n_total_trials": len(trials),
        "n_completed_trials": sum(1 for trial in trials if trial["finished_at"]),
        "n_errored_trials": sum(1 for trial in trials if trial["exception_type"]),
        # A trial with no reward counts as a failure.
        "mean_reward": sum(trial["reward"] or 0 for trial in trials) / len(trials),
        "n_input_tokens": total(trials, "input_tokens"),
        "n_cache_tokens": total(trials, "cache_tokens"),
        "n_output_tokens": total(trials, "output_tokens"),
        "cost_usd": total(trials, "cost_usd"),
    }


def read_harbor_version(job_dir):
    lock_path = job_dir / "lock.json"
    if not lock_path.is_file():
        return None
    return (read_json(lock_path).get("harbor") or {}).get("version")


def export_job(run, job_dir, configuration, skills_version):
    """Read one job directory. Return (trials, summary, metadata)."""
    job_result, job_config = load_job(job_dir)
    skills = validate_job_config(run, job_dir, job_config, configuration)
    job_name = job_config.get("job_name", job_dir.name)

    trials = collect_trials(run, job_dir, job_result, job_name, configuration, skills_version)
    summary = build_summary(run, job_result, trials, job_name, configuration, skills_version)
    metadata = {
        "job_name": job_name,
        "job_id": job_result.get("id"),
        "harbor_version": read_harbor_version(job_dir),
        "skills": skills,
        "trial_count_exported": len(trials),
    }
    return trials, summary, metadata


def write_job_export(destination, trials, summary, metadata):
    destination.mkdir(parents=True, exist_ok=True)
    write_csv(destination / "trials.csv", TRIAL_FIELDS, trials)
    write_csv(destination / "summary.csv", list(summary), [summary])
    metadata_text = json.dumps(metadata, indent=2) + "\n"
    (destination / "metadata.json").write_text(metadata_text, encoding="utf-8")
    print(f"[+] Exported {len(trials)} {summary['configuration']} trials to {destination}")


def read_make_env(path):
    """Read the KEY=value file that `make eval` leaves in each job directory."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def job_tasks(job_dir):
    """Return a Counter of (benchmark, task) over the trials in a job."""
    tasks = Counter()
    for result_path in job_dir.glob("*__*/result.json"):
        result = read_json(result_path)
        task_path = (result.get("task_id") or {}).get("path")
        if task_path is None:
            task_path = ((result.get("config") or {}).get("task") or {}).get("path")
        if task_path is None:
            raise ValueError(f"No task path in {result_path}")
        tasks[Path(task_path).parts[-2:]] += 1
    return tasks


def reason_to_skip(env):
    """Return why a run cannot be reproduced, or None if it can."""
    if env["BENCH_REV"].endswith("-dirty"):
        return "uncommitted benchmark changes"
    if env["SKILL_COMMIT"].endswith("-dirty") or env["SKILL_COMMIT"] == "unknown":
        return "uncommitted or untracked skill"
    return None


def export_run(job_dir, results_root, min_trials):
    """Export every task of one job. Return the number of tasks exported."""
    env = read_make_env(job_dir / "make.env")
    reason = reason_to_skip(env)
    if reason:
        print(f"[-] Skipped {job_dir.name}: {reason}")
        return 0

    _, job_config = load_job(job_dir)
    agents = job_config.get("agents") or [{}]
    configuration = "skills" if agents[0].get("skills") else "baseline"
    skills_version = env["SKILL_ID"] if configuration == "skills" else "none"
    provider, model = env["MODEL"].split("/", 1)
    folder = f"skills-{skills_version}" if configuration == "skills" else "baseline"

    exported = 0
    for (benchmark, task), count in sorted(job_tasks(job_dir).items()):
        if count < min_trials:
            print(f"[-] Skipped {job_dir.name} / {task}: {count} trials, need {min_trials}")
            continue
        run = RunInfo(benchmark, env["BENCH_REV"], task, env["HARNESS"],
                      env["HARNESS_VERSION"], provider, model)
        destination = results_root / benchmark / job_dir.name / task / folder
        write_job_export(destination, *export_job(run, job_dir, configuration, skills_version))
        exported += 1
    return exported


def export_all(jobs_dir="jobs", results_root="results", min_trials=10):
    """Export every reproducible run that has enough trials.

    Jobs without make.env (oracle and nop checks) are ignored.
    """
    env_files = sorted(Path(jobs_dir).glob("*/make.env"))
    exported = 0
    for env_file in env_files:
        try:
            exported += export_run(env_file.parent, Path(results_root), min_trials)
        except (OSError, KeyError, ValueError) as error:
            print(f"[x] Failed {env_file.parent.name}: {error}")
    print(f"[+] {exported} task results exported from {len(env_files)} eval jobs")


def load_trials(results_root):
    """Load every exported trials.csv."""
    files = sorted(Path(results_root).glob("*/**/trials.csv"))
    files = [path for path in files if ".venv" not in path.parts]
    if not files:
        raise FileNotFoundError(
            f"No exports found under {results_root}. Run make export-results first."
        )

    versions_as_text = {"benchmark_version": str, "skills_version": str, "harness_version": str}
    trials = pd.concat(
        [pd.read_csv(path, dtype=versions_as_text) for path in files], ignore_index=True
    )
    # Guard against the same run having been exported to two places.
    trials = trials.drop_duplicates(subset=["job_name", "trial_name"], ignore_index=True)

    metric_columns = [metric for metric, _ in METRIC_SPECS]
    required_columns = [
        "benchmark", "benchmark_version", "task", "configuration", "skills_version",
        "tool_call_breakdown", "skills_read", *metric_columns,
    ]
    for column in required_columns:
        if column not in trials.columns:
            raise ValueError(
                f"Exported trial data is missing {column}. Run make export-results again."
            )

    for column in metric_columns:
        trials[column] = pd.to_numeric(trials[column], errors="coerce")
    return trials


def add_setup_labels(trials):
    """Label each trial by setup. Return (trials, legend_order, palette)."""
    is_skills = trials["configuration"] == "skills"
    skills_versions = trials.loc[is_skills, "skills_version"].dropna().unique()
    versions = sorted(str(version) for version in skills_versions)

    if "baseline" not in set(trials["configuration"]):
        raise ValueError("The exported results do not include baseline trials.")

    labels = {version: f"Skills ({version})" for version in versions}

    def label_for(trial):
        if trial["configuration"] == "baseline":
            return "Baseline"
        return labels[str(trial["skills_version"])]

    trials["Legend"] = trials.apply(label_for, axis=1)
    order = ["Baseline", *labels.values()]

    palette = {"Baseline": "#2563eb"}
    colors = sns.color_palette("husl", n_colors=len(versions))
    for version, color in zip(versions, colors):
        palette[labels[version]] = color
    return trials, order, palette


def plot_metrics(title_prefix, data, order, palette):
    """Draw each metric as its own bar chart."""
    for metric, title in METRIC_SPECS:
        fig, ax = plt.subplots(figsize=(10, 5), constrained_layout=True)
        sns.barplot(
            data=data, x="Legend", y=metric, order=order, hue="Legend", hue_order=order,
            palette=palette, dodge=False, errorbar=None, saturation=1, legend=False, ax=ax,
        )
        ax.set_xlabel("Setup")
        ax.set_ylabel(title)
        ax.tick_params(axis="x", rotation=15)
        if metric == "task_completion":
            ax.set_ylim(0, 1)
        ax.set_title(f"{title_prefix}: {title}")
        plt.show()


def expand_counts(data, column):
    """Turn a column of JSON {name: count} strings into long-form rows.

    Every trial gets a row for every name, with 0 where it has no count, so
    that means are taken over all trials.
    """
    counts_per_trial = [
        json.loads(value) if pd.notna(value) else {}
        for value in data[column]
    ]
    names = sorted({name for counts in counts_per_trial for name in counts})

    rows = []
    for legend, counts in zip(data["Legend"], counts_per_trial):
        for name in names:
            rows.append({"Legend": legend, "name": name, "count": counts.get(name, 0)})
    return pd.DataFrame(rows), names


def plot_counts(counts, order, palette, *, figsize, title, xlabel, ylabel, rotation):
    """Draw grouped bars of the mean count per trial for each name."""
    fig, ax = plt.subplots(figsize=figsize, constrained_layout=True)
    sns.barplot(
        data=counts, x="name", y="count", hue="Legend", hue_order=order,
        palette=palette, errorbar=None, saturation=1, ax=ax,
    )
    ax.set_title(title)
    ax.set_xlabel(xlabel)
    ax.set_ylabel(ylabel)
    ax.tick_params(axis="x", rotation=rotation)
    ax.legend(title="Setup")
    plt.show()


def plot_group(key, data, order, palette):
    """Draw all charts for one benchmark task, harness and model."""
    benchmark, version, task, harness, harness_version, model = key
    title_prefix = f"{benchmark} {version} / {task} ({harness} {harness_version}, {model})"
    display(Markdown(f"## {title_prefix}"))

    plot_metrics(title_prefix, data, order, palette)

    tool_counts, tool_names = expand_counts(data, "tool_call_breakdown")
    if tool_names:
        plot_counts(
            tool_counts, order, palette,
            figsize=(max(12, 0.65 * len(tool_names)), 6),
            title=f"{title_prefix}: mean tool calls per trial by setup",
            xlabel="Tool or shell command",
            ylabel="Mean calls per trial",
            rotation=60,
        )

    skill_counts, skill_names = expand_counts(data, "skills_read")
    if skill_names:
        plot_counts(
            skill_counts, order, palette,
            figsize=(max(8, 0.8 * len(skill_names)), 5),
            title=f"{title_prefix}: mean skill reads per trial by setup",
            xlabel="Skill file",
            ylabel="Mean reads per trial",
            rotation=30,
        )


def view(results_root=None):
    """Render visualizations for every exported benchmark, version, and task."""
    if results_root is None:
        results_root = Path(__file__).resolve().parent
    trials, order, palette = add_setup_labels(load_trials(Path(results_root)))

    group_columns = [
        "benchmark", "benchmark_version", "task", "harness", "harness_version", "model",
    ]
    for key, group in trials.groupby(group_columns, sort=True, dropna=False):
        plot_group(key, group, order, palette)
