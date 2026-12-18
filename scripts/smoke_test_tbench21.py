#!/usr/bin/env python3
"""Pull one pinned Terminal-Bench 2.1 task and smoke-test the seed pipeline.

The upstream task and its state stay local. No solution is checked out, no
agent is invoked, and no benchmark data is exported to a training dataset.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from init_seed_tasks import extract_task_data, import_seed_tasks

UPSTREAM = "https://github.com/harbor-framework/terminal-bench-2-1.git"
REVISION = "12b7565679ce5006230b820666353673a133db93"
TASK = "multi-source-data-merger"
TASK_REL = f"tasks/{TASK}"
CACHE = ROOT / ".benchmark_cache" / f"terminal-bench-2-1-{REVISION[:12]}"


def git(cache, *args):
    return subprocess.check_output(["git", "-C", str(cache), *args], text=True).strip()


def pull_tasks(cache, names):
    """Sparse checkout at a pinned commit; omit the oracle solution."""
    cache = Path(cache)
    cache.mkdir(parents=True, exist_ok=True)
    if not (cache / ".git").exists():
        if any(cache.iterdir()):
            raise ValueError(f"Cache must be empty or a checkout: {cache}")
        git(cache, "init")
        git(cache, "remote", "add", "origin", UPSTREAM)
    if git(cache, "remote", "get-url", "origin") != UPSTREAM:
        raise ValueError(f"Unexpected remote in {cache}")
    # Older Git versions require an explicit partial-clone extension before
    # accepting fetch --filter in a repo created with git init. Configure it
    # on every run so an interrupted/failed initial pull can be retried.
    git(cache, "config", "--local", "core.repositoryformatversion", "1")
    git(cache, "config", "--local", "extensions.partialClone", "origin")
    git(cache, "config", "--local", "remote.origin.promisor", "true")
    git(cache, "config", "--local", "remote.origin.partialclonefilter", "blob:none")
    git(cache, "sparse-checkout", "init", "--no-cone")
    paths = [f"/tasks/{name}/{item}" for name in names
             for item in ("instruction.md", "task.toml", "environment/", "tests/")]
    git(cache, "sparse-checkout", "set", "--no-cone", *paths)
    # Avoid re-fetching on subsequent runs when the pinned commit is cached.
    if subprocess.run(["git", "-C", str(cache), "cat-file", "-e", REVISION + "^{commit}"],
                      env=dict(os.environ, GIT_NO_LAZY_FETCH="1"),
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode:
        git(cache, "fetch", "--depth=1", "--filter=blob:none", "origin", REVISION)
    git(cache, "checkout", "--detach", REVISION)
    if git(cache, "rev-parse", "HEAD") != REVISION:
        raise ValueError("Incorrect benchmark revision")
    return cache / "tasks"


def pull_task(cache=CACHE):
    return pull_tasks(cache, (TASK,)) / TASK


def require(condition, message):
    if not condition:
        raise ValueError(message)


def run_smoke(task_dir):
    task_dir = Path(task_dir).resolve()
    data = extract_task_data(task_dir)
    require(data["task_name"] == TASK and data["task_format"] == "harbor",
            "Expected the Harbor multi-source-data-merger task")
    require(data["instruction"] and data["task_toml"] and data["dockerfile"],
            "Missing Harbor instruction, config, or Dockerfile")
    require("test.sh" in data["test_files"] and "test_outputs.py" in data["test_files"],
            "Missing shell or Python verifier")
    fixtures = {"data/source_a/users.json", "data/source_b/users.csv",
                "data/source_c/users.parquet"}
    require(fixtures.issubset(data["environment_files"]), "Missing source fixtures")
    parquet = task_dir / "environment/data/source_c/users.parquet"
    with parquet.open("rb") as handle:
        require(handle.read(4) == b"PAR1", "Parquet fixture is not binary Parquet")
    with tempfile.TemporaryDirectory(prefix="tbench-smoke-") as temp:
        state = Path(temp) / "generation_state.json"
        artifacts = Path(temp) / "artifacts"
        env = dict(os.environ, PIPELINE_STATE_FILE=str(state),
                   PIPELINE_ARTIFACTS_DIR=str(artifacts))
        def cli(*args):
            return json.loads(subprocess.check_output(
                [sys.executable, str(ROOT / "data_pipeline.py"), *args],
                cwd=ROOT, env=env, text=True
            ))
        created, skipped, _ = import_seed_tasks(task_dir, state)
        require(len(created) == 1 and not skipped, "Expected exactly one imported seed")
        created_again, skipped_again, _ = import_seed_tasks(task_dir, state)
        require(not created_again and skipped_again == [TASK], "Import not idempotent")
        seed_id = created[0][0]
        claim = cli("next", "--task-type", "seed_dp")
        require(claim["status"] == "success" and claim["task"]["id"] == seed_id,
                "CLI could not claim imported seed")
        require(claim["task"]["data"] == data, "CLI returned unexpected seed contents")
        require(cli("next", "--task-type", "seed_dp")["status"] == "no_tasks",
                "Duplicate claim allowed")
        child = cli("create-task", "--type", "draft_dp", "--parent", seed_id,
                    "--data", '{"smoke_test": true}')
        require(child["status"] == "success", "Draft task creation failed")
        require(cli("info", seed_id)["children_ids"] == [child["task_id"]],
                "Parent-child link missing")
        require(cli("complete", seed_id, "--status", "completed")["status"] == "success",
                "Seed completion failed")
        draft = cli("next", "--task-type", "draft_dp")
        require(draft["task"]["id"] == child["task_id"], "Draft handoff failed")
        require(cli("release", draft["task"]["id"])["status"] == "success",
                "Draft release failed")
    print("PASS: Harbor metadata, Dockerfile, Python/shell verifier, JSON/CSV/Parquet fixtures")
    print("PASS: idempotent seed import, exclusive claim, parent/child handoff, completion, release")
    print("Smoke state was temporary; no model calls or Docker benchmark execution performed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-dir", type=Path, help="Use an already downloaded task instead")
    parser.add_argument("--prepare", action="store_true",
                        help="Also import the seed into state/tbench21-smoke.json for manual runs")
    args = parser.parse_args()
    try:
        task_dir = args.task_dir or pull_task()
        run_smoke(task_dir)
        if args.prepare:
            state = ROOT / "state/tbench21-smoke.json"
            created, skipped, _ = import_seed_tasks(task_dir, state)
            print(f"Prepared {state}: {len(created)} created, {len(skipped)} already present")
            print("Run: export PIPELINE_STATE_FILE=state/tbench21-smoke.json")
            print("Then: python data_pipeline.py status")
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Smoke test failed: {exc}\n")


if __name__ == "__main__":
    main()

