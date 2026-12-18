#!/usr/bin/env python3
"""Run Terminal-Bench evaluation workers in manually started tmux stages."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time
from urllib.parse import urlsplit
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from init_seed_tasks import import_seed_tasks
from scripts.configure_gateway import claude_environment
from scripts.smoke_test_tbench21 import REVISION, pull_tasks
from shared_tools.pipeline_lock import exclusive_lock
from task_manager.task_manager import TaskManager

SEEDS = ("multi-source-data-merger", "cancel-async-tasks",
         "constraints-scheduling", "log-summary-date-ranges")
STAGES = {
    "idea": ("seed_dp", "idea_agent_workspace", (
        "get_idea_refinement_details", "get_task_parameters")),
    "build": ("draft_dp", "dp_builder_workspace", ("create_dp", "add_dp_to_review")),
    "review": ("review_dp", "review_agent_workspace", (
        "approve_datapoint", "cancel_datapoint", "read_datapoint", "show_categories_tags")),
}
RUN = ROOT / "state" / "tmux-pilot"
STATE = RUN / "queue.json"
SOCKET = "tbench-" + hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:12]
SESSION = "pipeline"
THINKING_SETTINGS = {"alwaysThinkingEnabled": True, "showThinkingSummaries": True}


def now():
    return datetime.now(timezone.utc).isoformat()


def write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2) + "\n")
    temporary.replace(path)


def tmux(*args, check=True):
    return subprocess.run(["tmux", "-L", SOCKET, *args], cwd=ROOT, check=check,
                          capture_output=True, text=True)


def queue():
    if not STATE.is_file():
        raise ValueError("Prepare the pilot before starting workers")
    return TaskManager(STATE, task_timeout_hours=None)


def manifest_paths():
    return sorted(RUN.glob("workers/*/worker.json"))


def live_panes():
    result = tmux("list-panes", "-s", "-t", SESSION,
                  "-F", "#{@pilot_worker} #{pane_dead}", check=False)
    return {line.split()[0] for line in result.stdout.splitlines() if line.strip() != "0" and line.endswith(" 0")}


def prepare():
    cache = ROOT / ".benchmark_cache" / f"tmux-pilot-{REVISION[:12]}"
    tasks = pull_tasks(cache, SEEDS)
    for name in SEEDS:
        import_seed_tasks(tasks / name, STATE)
    print(json.dumps(queue().get_status_summary(), indent=2))


def check_stage(stage):
    manager = queue()
    tasks = manager._load_state()["tasks"].values()
    task_type = STAGES[stage][0]
    earlier = [item[0] for item in STAGES.values()]
    earlier = earlier[:earlier.index(task_type)]
    if any(t["type"] in earlier and t["status"] in ("pending", "in_progress") for t in tasks):
        raise ValueError("An earlier stage still has pending or claimed work")
    if not any(t["type"] == task_type and t["status"] == "pending" for t in tasks):
        raise ValueError(f"No pending {task_type} tasks")


def worker_command(stage):
    cli = shutil.which("claude")
    settings = claude_environment()
    model = settings.get("ANTHROPIC_MODEL")
    endpoint = settings.get("ANTHROPIC_BASE_URL")
    if not cli or not model or not endpoint or not urlsplit(endpoint).hostname:
        raise ValueError("Install Claude Code and configure the gateway with scripts/configure_gateway.py")
    if stage != "idea":
        docker = shutil.which("docker")
        if not docker or subprocess.run([docker, "info"], capture_output=True).returncode:
            raise ValueError("Docker must be running for this stage")
    if not shutil.which("python"):
        raise ValueError("Start the launcher with uv run or activate the project virtual environment")

    task_type, folder, helpers = STAGES[stage]
    allowed = ["Bash(python data_pipeline.py *)"]
    allowed += [f"Bash(python agents/{folder}/{helper}.py *)" for helper in helpers]
    if stage != "idea":
        allowed += [f"Bash(python shared_tools/{helper}.py *)" for helper in
                    ("patch_dp", "patch_additional_files", "validate_datapoint")]
    prompt = (
        f"Read and follow agents/{folder}/workflow_instructions.md. This is a local "
        f"evaluation-only pilot. Claim one pending {task_type} at a time using the pipeline CLI. "
        "Process each claimed task, then claim the next until the CLI returns no_tasks. "
        "Never modify tracked source, configuration, or workflow files. Never export to training "
        "data or external services. Use the repository's standard state CSV paths and the "
        "default local review output path. Use Write/Edit for generated files. "
        "If a required tool fails or is denied, report it and stop rather than bypassing it."
    )
    command = [
        cli, "--print", "--model", model, "--verbose",
        "--settings", json.dumps(THINKING_SETTINGS),
        "--output-format", "stream-json", "--include-partial-messages",
        "--permission-mode", "acceptEdits", "--allowedTools", *allowed, "--", prompt,
    ]
    url = urlsplit(endpoint)
    host = url.hostname
    if ":" in host:
        host = f"[{host}]"
    port = f":{url.port}" if url.port else ""
    return command, model, f"{url.scheme}://{host}{port}"


def start(stage, count, *, command_factory=worker_command):
    check_stage(stage)
    if live_panes():
        raise ValueError("Workers are still running in the current stage")
    manager = queue()
    task_type = STAGES[stage][0]
    if any(t["type"] == task_type and t["status"] == "in_progress"
           for t in manager._load_state()["tasks"].values()):
        raise ValueError("Recover interrupted claims before restarting this stage")
    command, model, endpoint = command_factory(stage)
    window_args = ("-n", stage, "-c", str(ROOT), "-P", "-F", "#{pane_id}", "sleep", "infinity")
    if tmux("has-session", "-t", SESSION, check=False).returncode == 0:
        base_pane = tmux("new-window", "-t", SESSION, *window_args).stdout.strip()
    else:
        # The private server inherits credentials from this shell, not from argv.
        base_pane = tmux("new-session", "-d", "-x", "160", "-y", "48",
                         "-s", SESSION, *window_args).stdout.strip()
    tmux("set-option", "-t", SESSION, "remain-on-exit", "on")
    tmux("set-option", "-t", SESSION, "history-limit", "10000")
    window = tmux("display-message", "-p", "-t", base_pane, "#{window_id}").stdout.strip()
    manifests = []
    try:
        for index in range(count):
            worker_id = f"{stage}-{uuid4().hex[:10]}-{index + 1}"
            directory = RUN / "workers" / worker_id
            directory.mkdir(parents=True, mode=0o700)
            manifest = directory / "worker.json"
            launch = [sys.executable, str(Path(__file__).resolve()), "_worker", str(manifest)]
            pane = tmux("split-window", "-d", "-t", window, "-c", str(ROOT),
                        "-P", "-F", "#{pane_id}", *launch).stdout.strip()
            tmux("set-option", "-p", "-t", pane, "@pilot_worker", worker_id)
            tmux("select-layout", "-t", window, "tiled")
            logfile = directory / "pane.log"
            tmux("pipe-pane", "-t", pane, "cat >> " + shlex.quote(str(logfile)))
            manifests.append((manifest, dict(worker=worker_id, stage=stage, pane=pane,
                                            argv=command, model=model, endpoint=endpoint,
                                            created_at=now())))
        tmux("kill-pane", "-t", base_pane)
        tmux("select-layout", "-t", window, "tiled")
        for manifest, metadata in manifests:
            write_json(manifest, metadata)
    except (OSError, subprocess.CalledProcessError):
        tmux("kill-window", "-t", window, check=False)
        raise
    print(f"Started {count} {stage} worker(s). Attach with tmux -L {SOCKET} attach -t {SESSION}")


def run_worker(manifest):
    # Wait until the launcher has installed pane logging.
    deadline = time.monotonic() + 30
    while not manifest.exists():
        if time.monotonic() >= deadline:
            raise ValueError("Worker startup timed out before log setup")
        time.sleep(0.05)
    meta = json.loads(manifest.read_text())
    meta["started_at"] = now()
    write_json(manifest, meta)
    exit_code = 1
    try:
        env = dict(claude_environment(), PIPELINE_STATE_FILE=str(STATE),
                   PIPELINE_ARTIFACTS_DIR=str(ROOT / "artifacts" / "tmux-pilot"),
                   PIPELINE_WORKER_ID=meta["worker"], PIPELINE_CSV_LOCK=str(RUN / "csv.lock"))
        env.pop("CLAUDECODE", None)
        env["PATH"] = os.pathsep.join((str(Path(sys.executable).parent), env["PATH"]))
        exit_code = subprocess.run(meta["argv"], env=env, cwd=ROOT,
                                   stdin=subprocess.DEVNULL).returncode
    finally:
        meta.update(exit_code=exit_code, finished_at=now())
        write_json(manifest, meta)
    return exit_code if exit_code >= 0 else 128 - exit_code


def status():
    manager = queue()
    counts = {}
    for task in manager._load_state()["tasks"].values():
        counts.setdefault(task["type"], Counter())[task["status"]] += 1
    live = live_panes()
    workers = []
    for path in manifest_paths():
        meta = json.loads(path.read_text())
        workers.append({key: meta.get(key) for key in
                        ("worker", "stage", "model", "started_at", "finished_at", "exit_code")}
                       | {"transcript": str(path.with_name("pane.log")),
                          "live": meta["worker"] in live and "exit_code" not in meta})
    print(json.dumps({"queue": counts, "workers": workers}, indent=2))


def recover():
    manager = queue()
    live = live_panes()
    dead_workers = set()
    for path in manifest_paths():
        meta = json.loads(path.read_text())
        if meta["worker"] not in live or "exit_code" in meta:
            dead_workers.add(meta["worker"])
    for task_id, task in manager._load_state()["tasks"].items():
        owner = task["locked_by"]
        if task["status"] == "in_progress" and owner in dead_workers:
            if manager.release_task(task_id, owner):
                print(f"Released {task_id} from {owner}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("prepare", "status", "recover"):
        sub.add_parser(name)
    launch = sub.add_parser("start")
    launch.add_argument("stage", choices=STAGES)
    launch.add_argument("--workers", type=int, default=2)
    sub.add_parser("_worker").add_argument("manifest", type=Path)
    args = parser.parse_args()
    if args.action == "start" and args.workers < 1:
        parser.error("--workers must be positive")
    os.umask(0o077)
    try:
        if args.action == "_worker":
            return run_worker(args.manifest)
        if args.action == "status":
            status()
            return 0
        RUN.mkdir(parents=True, mode=0o700, exist_ok=True)
        with exclusive_lock(RUN / "launcher.lock"):
            if args.action == "start":
                start(args.stage, args.workers)
            elif args.action == "prepare":
                prepare()
            else:
                recover()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        detail = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else str(exc)
        parser.exit(1, f"{detail}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
